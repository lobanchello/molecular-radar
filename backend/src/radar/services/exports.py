"""Export selected immutable versions. No network or AI calls."""

import json
from dataclasses import dataclass
from io import BytesIO
from uuid import UUID

from radar.core.exceptions.exports import UnsupportedExportError
from radar.core.security.principal import CurrentUser
from radar.normalization.ru_restrictions import annotate
from radar.schemas.exports import ComparisonExportRequest, ExportRequest
from radar.schemas.runs import RunDetail

from ._common import frozen_run, operation
from .access import AccessService
from .dossiers import DossierService
from .export_report import (
    comparison_report,
    decision_report,
    decision_source_ids,
    dossier_report,
    report_sheet,
)
from .market import MarketService
from .runs import RunService
from .snapshots import SnapshotService


@dataclass(frozen=True)
class ExportFile:
    filename: str
    media_type: str
    content: bytes


def _cell(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    # XML disallows some control characters in scraped documents. JSON exports
    # retain the exact original data; XLSX replaces only these invalid characters.
    if isinstance(value, str):
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        value = ILLEGAL_CHARACTERS_RE.sub("\ufffd", value)
    # Excel limits and formula-injection protection; long values split by caller.
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        value = "'" + value
    return value


def _flatten(value, path=""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _flatten(v, f"{path}.{k}" if path else k)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _flatten(v, f"{path}[{i}]")
    else:
        yield path, value


def economic_source_ids(value):
    """Collect only explicit source references, not arbitrary IDs embedded in prose."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"source_record_id", "population_source_record_id"} and item:
                try:
                    yield str(UUID(str(item)))
                except (ValueError, TypeError):
                    pass
            elif isinstance(item, (dict, list)):
                yield from economic_source_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from economic_source_ids(item)


class ExportService:
    def __init__(self, session):
        self.session = session

    async def _source_records(self, snapshot_id, ids):
        if not ids:
            return []
        from sqlalchemy import select

        from radar.db.models import SnapshotRecord, SourceRecord
        from radar.schemas.sources import SourceRecordSummary

        records = (
            await self.session.scalars(
                select(SourceRecord).join(SnapshotRecord, SnapshotRecord.source_record_id == SourceRecord.id)
                .where(SnapshotRecord.snapshot_id == snapshot_id, SourceRecord.id.in_(ids))
                .order_by(SourceRecord.id)
            )
        ).all()
        return [SourceRecordSummary.model_validate(record).model_dump(mode="json") for record in records]

    async def _collect_export_data(self, payload, *, current_user: CurrentUser):
        if payload.resource_type == "run":
            run, result = await frozen_run(self.session, payload.resource_id)
            sources = await RunService(self.session).get_sources(
                run.id, current_user=current_user
            )
            from sqlalchemy import select

            from radar.db.models import Dossier

            dossiers = (
                await self.session.scalars(
                    select(Dossier)
                    .where(Dossier.run_id == run.id)
                    .order_by(Dossier.candidate_id, Dossier.version.desc())
                )
            ).all()
            latest = {}
            for dossier in dossiers:
                latest.setdefault(dossier.candidate_id, dossier)
            analytics = [
                await DossierService(self.session).get_by_id(
                    d.id, current_user=current_user
                )
                for d in latest.values()
            ]
            dossier_data = [d.model_dump(mode="json") for d in analytics]
            if payload.format == "xlsx":
                for d, data in zip(analytics, dossier_data, strict=True):
                    data["evidence_records"] = await self._source_records(
                        d.snapshot_id, decision_source_ids(data["recommendations"]),
                    )
            return {
                "dossiers": dossier_data,
                "run": RunDetail.model_validate(run).model_dump(mode="json"),
                "sources": [x.model_dump(mode="json") for x in sources],
                "result": result,
            }
        if payload.resource_type == "dossier":
            dto = await DossierService(self.session).get_by_id(
                payload.resource_id, current_user=current_user
            )
            data = dto.model_dump(mode="json")
            run, result = await frozen_run(self.session, dto.content.run_id)
            data["run_metadata"] = {
                "id": str(run.id),
                "as_of": run.as_of.isoformat(),
                "versions": run.versions,
                "limitations": result.get("limitations", []),
            }
            if payload.format == "xlsx":
                params = run.parameters or {}
                disease = params.get("disease_dictionary") or {}
                data["run_metadata"].update(
                    period_start=run.period_start.isoformat(),
                    period_end=run.period_end.isoformat(),
                    disease_name=disease.get("name"),
                )
                data["events"] = [
                    e
                    for e in result.get("events", [])
                    if str(e.get("candidate_id")) == str(dto.candidate_id)
                ]
                evidence_ids = {
                    str(c.source_record_id) for c in dto.claims if c.source_record_id
                }
                evidence_ids.update(
                    str(e["id"])
                    for row in data["events"]
                    for e in row.get("evidence", [])
                    if e.get("id")
                )
                data["market_scenarios"] = []
                market = MarketService(self.session)
                for kind in ("low", "base", "high"):
                    page = await market.list(
                        dto.id, kind, limit=1, current_user=current_user
                    )
                    data["market_scenarios"].extend(
                        scenario.model_dump(mode="json") for scenario in page.items
                    )
                evidence_ids.update(economic_source_ids(data.get("content", {})))
                evidence_ids.update(economic_source_ids(data["market_scenarios"]))
                evidence_ids.update(economic_source_ids(data["claims"]))
                evidence_ids.update(
                    str(r["id"]) for r in (data["content"].get("passport") or {}).get("evidence", [])
                    if r.get("id")
                )
                evidence_ids.update(decision_source_ids(data["recommendations"]))
                data["evidence_records"] = await self._source_records(dto.snapshot_id, evidence_ids)
            return data
        if payload.resource_type == "market_scenario":
            dto = await MarketService(self.session).get_by_id(
                payload.resource_id, current_user=current_user
            )
            data = dto.model_dump(mode="json")
            if payload.format == "xlsx":
                dossier = await DossierService(self.session).get_by_id(dto.dossier_id, current_user=current_user)
                data["recommendations"] = [
                    rec.model_dump(mode="json") for rec in dossier.recommendations
                    if rec.market_scenario_id == dto.id
                ]
                data["content"] = {"passport": dossier.content.passport}
                data["evidence_records"] = await self._source_records(
                    dossier.snapshot_id, set(economic_source_ids(data["inputs"]))
                    | decision_source_ids(data["recommendations"]),
                )
            return data
        raise UnsupportedExportError()

    def _build_metadata(self, payload):
        return {
            "resource_type": payload.resource_type,
            "resource_id": str(payload.resource_id),
            "export_schema": "1",
        }

    @operation
    async def export(self, payload: ExportRequest, *, current_user: CurrentUser):
        await AccessService(self.session).require_export(payload, current_user)
        # The collected payload is already a copy of the frozen result; notices are refreshed on it.
        data = annotate(await self._collect_export_data(payload, current_user=current_user))
        meta = self._build_metadata(payload)
        return self._make_file(
            f"{payload.resource_type}-{payload.resource_id}", payload.format, meta, data
        )

    @operation
    async def export_comparison(
        self, payload: ComparisonExportRequest, *, current_user: CurrentUser
    ):
        # The comparison service checks read access to both runs before fetching data.
        comparison = await SnapshotService(self.session).compare(
            payload.from_run_id, payload.to_run_id, current_user=current_user
        )
        data = comparison.model_dump(mode="json")
        return self._make_file(
            "snapshot-comparison",
            payload.format,
            {"resource_type": "comparison", "export_schema": "1"},
            data,
        )

    def _make_file(self, filename, format, metadata, data):
        if format == "json":
            return ExportFile(
                filename + ".json", "application/json", self.export_json(metadata, data)
            )
        if format == "xlsx":
            return ExportFile(
                filename + ".xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                self.export_xlsx(metadata, data),
            )
        raise UnsupportedExportError()

    def export_json(self, metadata, data):
        return json.dumps(
            {"metadata": metadata, "data": data},
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ).encode("utf-8")

    def export_xlsx(self, metadata, data):
        try:
            from openpyxl import Workbook
        except ImportError as exc:
            raise UnsupportedExportError("Install openpyxl for XLSX export.") from exc
        wb = Workbook()
        ws = wb.active
        ws.title = "Сохранённые данные"
        ws.sheet_state = "hidden"
        ws.append(["Field", "Part", "Value"])
        for path, value in _flatten({"metadata": metadata, "data": data}):
            if isinstance(value, str) and len(value) > 30000:
                for i in range(0, len(value), 30000):
                    ws.append(
                        [_cell(path), i // 30000 + 1, _cell(value[i : i + 30000])]
                    )
            else:
                ws.append([_cell(path), 1, _cell(value)])
        ws.freeze_panes = "A2"
        ws.column_dimensions["A"].width = 55
        ws.column_dimensions["B"].width = 10
        ws.column_dimensions["C"].width = 80
        if metadata["resource_type"] == "comparison":
            comparison_report(wb, data)
            wb.active = wb.sheetnames.index("Резюме")
        if metadata["resource_type"] == "run":
            self._run_sheets(wb, data)
            decision_report(wb, data.get("dossiers", []))
            wb.active = wb.sheetnames.index("Резюме")
        if metadata["resource_type"] == "dossier":
            dossier_report(wb, data)
            decision_report(wb, [data])
            scenarios = data.get("market_scenarios", [])
            scenario = next((item for item in scenarios if item["kind"] == "base"), None)
            self._market_sheet(wb, scenario, "Экономическая модель")
            for kind, title in (("low", "Модель — пессимистичная"), ("high", "Модель — оптимистичная")):
                item = next((s for s in scenarios if s["kind"] == kind), None)
                if item:
                    self._market_sheet(wb, item, title)
            self._market_evidence_sheet(wb, scenarios, data.get("evidence_records", []))
            wb.active = wb.sheetnames.index("Резюме")
        if metadata["resource_type"] == "market_scenario":
            self._market_sheet(wb, data)
            if data.get("recommendations"):
                decision_report(wb, [data])
            self._market_evidence_sheet(wb, [data], data.get("evidence_records", []))
            wb.active = wb.sheetnames.index("Экономическая модель")
        out = BytesIO()
        wb.save(out)
        return out.getvalue()

    def _market_evidence_sheet(self, wb, scenarios, records):
        from .export_report import KINDS, MARKET_FIELDS, ORIGINS

        sources = {str(item["id"]): item for item in records}
        rows = []
        for scenario in scenarios:
            inputs = scenario.get("inputs") or {}
            for key, evidence in (inputs.get("parameter_evidence") or {}).items():
                source_id = evidence.get("source_record_id")
                record = sources.get(str(source_id), {})
                bounds = evidence.get("range")
                if isinstance(bounds, dict) and {"min", "max"} <= bounds.keys():
                    bounds = f'{bounds["min"]} – {bounds["max"]}'
                rows.append((
                    KINDS.get(scenario.get("kind")), scenario.get("version"), MARKET_FIELDS.get(key, key), inputs.get(key),
                    evidence.get("unit"), evidence.get("denominator"), bounds,
                    record.get("title") or record.get("external_id") or source_id,
                    evidence.get("assumption"), evidence.get("date"), evidence.get("responsible"),
                    ORIGINS.get(evidence.get("origin"), "Сохранённое обоснование"),
                    "Проверено пользователем" if evidence.get("confirmed") else "Требуется проверка",
                    evidence.get("geography"), evidence.get("source_date"), evidence.get("context"),
                    evidence.get("range_basis"), record.get("url"),
                ))
        report_sheet(
            wb, "Обоснование параметров",
            ["Сценарий", "Версия", "Параметр", "Значение", "Единица", "Знаменатель",
             "Диапазон", "Документ", "Допущение", "Дата", "Ответственный", "Происхождение",
             "Проверка", "География", "Дата источника", "Контекст", "Обоснование диапазона", "URL"],
            rows, [18, 12, 27, 24, 18, 30, 30, 38, 48, 16, 25, 28, 24, 16, 17, 44, 44, 65],
            url_column=18,
        )

    def _market_sheet(self, wb, data, name="Экономическая модель"):
        from openpyxl.styles import Font, PatternFill

        from radar.market.calculator import FORMULA_VERSION

        ws = wb.create_sheet(name)
        draft = data is None
        version = FORMULA_VERSION if draft else data["formula_version"]
        ws.append(["Параметр", "Значение", "Версия формулы", version])
        if version != FORMULA_VERSION:
            ws.append(
                [
                    "Версия формулы",
                    "Для этой версии доступны сохранённые серверные результаты.",
                ]
            )
            for key, value in (data.get("results") or {}).items():
                if key != "months":
                    ws.append([_cell(key), _cell(value)])
            ws.column_dimensions["A"].width = 28
            ws.column_dimensions["B"].width = 80
            return
        p = {} if draft else data["inputs"]
        monthly_basis = p.get("parameter_evidence", {}).get("monthly_new_patients", {})
        auto_plan = monthly_basis.get("origin") == "derived"
        parameters = {
            "population": "Исходная популяция",
            "eligibility_share": "Доля подходящих",
            "access_share": "Доля доступных",
            "uptake_share": "Годовой охват",
            "monthly_dropout_share": "Выбытие в месяц",
            "launch_year": "Год запуска",
            "launch_month": "Месяц запуска",
            "daily_dose": "Суточная доза",
            "package_amount": "Единиц в упаковке",
            "net_price": "Цена упаковки, руб.",
        }
        for key, label in parameters.items():
            value = p.get(key)
            ws.append([label, None if value is None else float(value)])
        ws.append(["Подходящие", "=ROUNDDOWN(B2*B3,0)"])
        ws.append(["Доступные", "=ROUNDDOWN(B12*B4,0)"])
        ws.append(["Годовой потолок", "=ROUNDDOWN(B13*B5,0)"])
        ws.append(
            [
                "Месяц",
                "План новых",
                "На начало",
                "Новые",
                "Выбыли",
                "На конец",
                "Пациентодни",
                "Упаковки",
                "Выручка, руб.",
                "Уникальные",
                "Дней",
            ]
        )
        for month, plan in enumerate(p.get("monthly_new_patients", [None] * 12), 1):
            r = 15 + month
            prev = r - 1
            opening = "0" if month == 1 else f"F{prev}"
            unique = "0" if month == 1 else f"J{prev}"
            ws.append(
                [
                    month,
                    (f'=IF($B$14="","",IF(A{r}<$B$8,0,QUOTIENT($B$14,13-$B$8)+'
                     f'IF(A{r}-$B$8<MOD($B$14,13-$B$8),1,0)))') if auto_plan else plan,
                    "=" + opening,
                    f"=IF(A{r}<$B$8,0,MIN(B{r},MAX(0,$B$14-{unique})))",
                    f"=ROUNDDOWN((C{r}+D{r})*$B$6,0)",
                    f"=C{r}+D{r}-E{r}",
                    f"=(C{r}+D{r})*K{r}",
                    f"=G{r}*$B$9/$B$10",
                    f"=ROUND(H{r}*$B$11,2)",
                    f"={unique}+D{r}",
                    f"=CHOOSE(A{r},31,28+IF(OR(MOD($B$7,400)=0,AND(MOD($B$7,4)=0,MOD($B$7,100)<>0)),1,0),31,30,31,30,31,31,30,31,30,31)",
                ]
            )
        ws.append(
            [
                "Итого",
                None,
                None,
                "=SUM(D16:D27)",
                None,
                None,
                "=SUM(G16:G27)",
                "=SUM(H16:H27)",
                "=SUM(I16:I27)",
                "=J27",
            ]
        )
        ws.freeze_panes = "C16"
        editable = PatternFill("solid", fgColor="D8F0E6")
        for row in range(2, 12):
            ws.cell(row, 2).fill = editable
        for row in range(3, 7):
            ws.cell(row, 2).number_format = "0.0%"
        if not auto_plan:
            for row in range(16, 28):
                ws.cell(row, 2).fill = editable
        for row in (1, 15, 28):
            for cell in ws[row]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="182B3A")
        ws.auto_filter.ref = "A15:K27"
        for col in "ABCDEFGHIJK":
            ws.column_dimensions[col].width = 18
        ws.column_dimensions["A"].width = 28
        for row in ws.iter_rows(min_row=16, max_row=28, min_col=9, max_col=9):
            row[0].number_format = "0.00"
        # Keep Excel results blank when a required input is missing or invalid.
        core_checks = (
            'COUNT($B$2:$B$11)=10,MIN($B$2:$B$11)>=0,MAX($B$3:$B$6)<=1,'
            '$B$2=INT($B$2),$B$7=INT($B$7),$B$7>=1,$B$7<=9999,'
            '$B$8=INT($B$8),$B$8>=1,$B$8<=12,$B$9>0,$B$10>0'
        )
        plan_checks = '' if auto_plan else (
            ',COUNT($B$16:$B$27)=12,MIN($B$16:$B$27)>=0,'
            'SUMPRODUCT(--(MOD($B$16:$B$27,1)<>0))=0'
        )
        valid = f'AND({core_checks}{plan_checks},LEN(TRIM($B$30))>0)'
        for row in ws.iter_rows(min_row=12, max_row=28):
            for cell in row:
                if cell.data_type == "f" and not (auto_plan and cell.column == 2 and cell.row >= 16):
                    cell.value = f'=IFERROR(IF({valid},{cell.value[1:]},""),"")'
        mode = "Доказательный" if p.get("mode") == "evidence" else "Прогнозный"
        ws.append(["Режим", "ЧЕРНОВИК: заполните зелёные ячейки." if draft else mode])
        ws.append(["Единица дозы", _cell(p.get("dose_unit"))])
        ws["B30"].fill = editable
        ws.append(["Ограничение", "Доли от 0 до 1. Доза и количество в упаковке в одной единице. Упаковки — эквиваленты потребления."])
        if auto_plan:
            ws.append(["План", "Подключения пересчитываются равномерно по месяцам после запуска."])
        if not draft:
            ws.append(["Сохранённые результаты сервера", "Значение"])
            results = data.get("results") or {}
            for key, label in (("eligible", "Подходящие"), ("accessible", "Доступные"),
                               ("unique_patients", "Уникальные пациенты"),
                               ("annual_packs", "Упаковки за год"), ("annual_revenue", "Выручка за год, руб.")):
                if results.get(key) is not None:
                    ws.append([label, float(results[key])])
            ws.append(["Примечание", "Значения сервера — сохранённый сценарий; формулы выше пересчитывают черновик."])
        ws.column_dimensions["B"].width = 24

    def _run_sheets(self, wb, data):
        from .export_report import (
            EVENT_KINDS,
            PRODUCT_TYPES,
            RU_RESTRICTION,
            STATUS,
            ru_notice,
        )

        def sheet(name, headers, rows, widths, **options):
            return report_sheet(wb, name, headers, rows, widths, **options)

        run = data["run"]
        result = data["result"]
        candidates = result.get("candidates", [])
        names = {str(c["id"]): c["name"] for c in candidates}
        dossiers = data.get("dossiers", [])
        sheet(
            "Резюме",
            ["Показатель", "Значение"],
            [
                ("Период", f"{run.get('period_start')} — {run.get('period_end')}"),
                ("Дата среза", run.get("as_of")),
                ("Статус", STATUS.get(run.get("status"), run.get("status"))),
                ("Кандидаты", len(candidates)),
                ("События", len(result.get("events", []))),
                ("Досье", len(dossiers)),
                (
                    "Рекомендации",
                    sum(len(d.get("recommendations", [])) for d in dossiers),
                ),
                (
                    "Примечание",
                    "Черновые аналитические материалы; требуется экспертная проверка.",
                ),
            ],
            [32, 90],
        )
        sheet(
            "Кандидаты",
            ["Название", "Тип", "Фазы", "События"],
            [
                (
                    c["name"],
                    PRODUCT_TYPES.get(c.get("product_type"), "Тип не установлен"),
                    ", ".join(c.get("phases") or []),
                    c.get("event_count"),
                )
                for c in candidates
            ],
            [38, 24, 25, 16],
        )
        sheet(
            "События",
            ["Молекула", "Дата", "Страна", "Тип", "Описание", "Источник", RU_RESTRICTION],
            [
                (
                    names.get(str(e.get("candidate_id")), "Неизвестно"),
                    e.get("event_date"),
                    e.get("country"),
                    EVENT_KINDS.get(e.get("kind"), "Событие"),
                    e.get("summary"),
                    url,
                    ru_notice(url),
                )
                for e in result.get("events", [])
                for url in [next((x["url"] for x in e.get("evidence", []) if x.get("url")), None)]
            ],
            [32, 16, 12, 27, 85, 75, 34], url_column=6,
        )
        sheet(
            "Рекомендации",
            [
                "Молекула",
                "Действие",
                "Условная",
                "Клиника",
                "Спрос",
                "Право",
                "Технология",
                "Риск",
                "Условия пересмотра",
            ],
            [
                (
                    names.get(str(d["candidate_id"]), "Неизвестно"),
                    {
                        "monitor": "Мониторинг",
                        "develop": "Разработка",
                        "license": "Лицензирование",
                        "manufacture": "Производство",
                        "deprioritize": "Снижение приоритета",
                    }.get(r["action"], r["action"]),
                    "Да" if r.get("conditional") else "Нет",
                    r["rationale"].get("clinical"),
                    r["rationale"].get("russian_demand"),
                    r["rationale"].get("legal"),
                    r["rationale"].get("technology"),
                    r.get("main_risk"),
                    r.get("reconsider_if"),
                )
                for d in dossiers
                for r in d.get("recommendations", [])
            ],
            [32, 24, 14, 65, 45, 45, 45, 60, 65],
        )
        sheet(
            "Ограничения",
            ["Ограничение"],
            [(x,) for x in result.get("limitations", [])],
            [120],
        )
        report_sheet(
            wb,
            "Источники",
            ["Документ", "Издатель", "URL", RU_RESTRICTION],
            [
                (
                    item.get("title") or item.get("external_id"),
                    item.get("publisher"),
                    url,
                    ru_notice(url),
                )
                for url, item in {
                    e["url"]: e
                    for row in result.get("events", [])
                    for e in row.get("evidence", [])
                    if e.get("url")
                }.items()
            ],
            [46, 30, 80, 34],
            url_column=3,
        )
