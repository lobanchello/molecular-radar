"""Export selected immutable versions. No network or AI calls."""

import json
from calendar import monthrange
from dataclasses import dataclass
from io import BytesIO

from radar.core.exceptions.exports import UnsupportedExportError
from radar.core.security.principal import CurrentUser
from radar.schemas.exports import ExportRequest
from radar.schemas.runs import RunDetail

from ._common import frozen_run, operation
from .access import AccessService
from .dossiers import DossierService
from .market import MarketService
from .runs import RunService


@dataclass(frozen=True)
class ExportFile:
    filename: str
    media_type: str
    content: bytes


def _cell(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, str):
        # Excel limits and formula-injection protection; long values split by caller.
        if value.startswith(("=", "+", "-", "@", "\t", "\r")):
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


class ExportService:
    def __init__(self, session):
        self.session = session

    async def _collect_export_data(self, payload, *, current_user: CurrentUser):
        if payload.resource_type == "run":
            run, result = await frozen_run(self.session, payload.resource_id)
            sources = await RunService(self.session).get_sources(
                run.id, current_user=current_user
            )
            from sqlalchemy import select
            from radar.db.models import Dossier

            dossiers = (await self.session.scalars(select(Dossier).where(Dossier.run_id == run.id).order_by(Dossier.candidate_id, Dossier.version.desc()))).all()
            latest = {}
            for dossier in dossiers:
                latest.setdefault(dossier.candidate_id, dossier)
            analytics = [await DossierService(self.session).get_by_id(d.id, current_user=current_user) for d in latest.values()]
            return {
                "dossiers": [d.model_dump(mode="json") for d in analytics],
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
            return data
        if payload.resource_type == "market_scenario":
            dto = await MarketService(self.session).get_by_id(
                payload.resource_id, current_user=current_user
            )
            return dto.model_dump(mode="json")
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
        data = await self._collect_export_data(payload, current_user=current_user)
        meta = self._build_metadata(payload)
        filename = f"{payload.resource_type}-{payload.resource_id}"
        if payload.format == "json":
            return ExportFile(
                filename + ".json", "application/json", self.export_json(meta, data)
            )
        if payload.format == "xlsx":
            return ExportFile(
                filename + ".xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                self.export_xlsx(meta, data),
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
            from openpyxl.styles import Font
        except ImportError as exc:
            raise UnsupportedExportError("Install openpyxl for XLSX export.") from exc
        wb = Workbook()
        ws = wb.active
        ws.title = "Saved data"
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
        if metadata["resource_type"] == "run":
            self._run_sheets(wb, data)
            wb.active = wb.sheetnames.index("Резюме")
        if metadata["resource_type"] == "market_scenario":
            self._market_sheet(wb, data)
        for sheet in wb:
            for cell in sheet[1]:
                cell.font = Font(bold=True)
        out = BytesIO()
        wb.save(out)
        return out.getvalue()

    def _market_sheet(self, wb, data):
        from radar.market.calculator import FORMULA_VERSION

        ws = wb.create_sheet("Calculation")
        ws.append(["Parameter", "Value"])
        if data["formula_version"] != FORMULA_VERSION:
            ws.append(
                ["Formula version", "Historical formula unavailable; see saved data."]
            )
            return
        p = data["inputs"]
        for key in (
            "population",
            "eligibility_share",
            "access_share",
            "uptake_share",
            "monthly_dropout_share",
            "launch_year",
            "launch_month",
            "daily_dose",
            "package_amount",
            "net_price",
        ):
            ws.append([key, float(p[key])])
        ws.append(["eligible", "=ROUNDDOWN(B2*B3,0)"])
        ws.append(["accessible", "=ROUNDDOWN(B12*B4,0)"])
        ws.append(["annual cap", "=ROUNDDOWN(B13*B5,0)"])
        ws.append(
            [
                "Month",
                "Plan",
                "Opening",
                "New",
                "Discontinued",
                "Closing",
                "Patient-days",
                "Packs",
                "Revenue",
                "Unique",
                "Days",
            ]
        )
        for month, plan in enumerate(p["monthly_new_patients"], 1):
            r = 15 + month
            prev = r - 1
            opening = "0" if month == 1 else f"F{prev}"
            unique = "0" if month == 1 else f"J{prev}"
            ws.append(
                [
                    month,
                    plan,
                    "=" + opening,
                    f"=IF(A{r}<$B$8,0,MIN(B{r},MAX(0,$B$14-{unique})))",
                    f"=ROUNDDOWN((C{r}+D{r})*$B$6,0)",
                    f"=C{r}+D{r}-E{r}",
                    f"=(C{r}+D{r})*K{r}",
                    f"=G{r}*$B$9/$B$10",
                    f"=ROUND(H{r}*$B$11,2)",
                    f"={unique}+D{r}",
                    monthrange(int(p["launch_year"]), month)[1],
                ]
            )
        ws.append(
            [
                "Total",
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
        for col in "ABCDEFGHIJK":
            ws.column_dimensions[col].width = 18
        for row in ws.iter_rows(min_row=16, max_row=28, min_col=9, max_col=9):
            row[0].number_format = "0.00"

    def _run_sheets(self, wb, data):
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        def sheet(name, headers, rows, widths):
            ws = wb.create_sheet(name)
            ws.append(headers)
            for row in rows:
                ws.append([_cell(v) for v in row])
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for i, width in enumerate(widths, 1):
                ws.column_dimensions[get_column_letter(i)].width = width
            for row in ws:
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="182B3A")
            return ws

        run = data["run"]
        result = data["result"]
        candidates = result.get("candidates", [])
        names = {str(c["id"]): c["name"] for c in candidates}
        dossiers = data.get("dossiers", [])
        sheet("Резюме", ["Показатель", "Значение"], [
            ("Период", f'{run.get("period_start")} — {run.get("period_end")}'),
            ("Дата среза", run.get("as_of")),
            ("Статус", run.get("status")),
            ("Кандидаты", len(candidates)),
            ("События", len(result.get("events", []))),
            ("Досье", len(dossiers)),
            ("Рекомендации", sum(len(d.get("recommendations", [])) for d in dossiers)),
            ("Примечание", "Черновые аналитические материалы; требуется экспертная проверка."),
        ], [32, 90])
        sheet("Кандидаты", ["Название", "Тип", "Фазы", "События"], [
            (c["name"], c.get("product_type"), ", ".join(c.get("phases") or []), c.get("event_count"))
            for c in candidates
        ], [38, 24, 25, 16])
        sheet("События", ["Молекула", "Дата", "Страна", "Тип", "Описание", "Источник"], [
            (names.get(str(e.get("candidate_id")), "Неизвестно"), e.get("event_date"), e.get("country"),
             e.get("kind"), e.get("summary"), "; ".join(x.get("url") or "" for x in e.get("evidence", [])))
            for e in result.get("events", [])
        ], [32, 16, 12, 27, 85, 75])
        sheet("Рекомендации", ["Молекула", "Действие", "Условная", "Клиника", "Спрос", "Право", "Технология", "Риск", "Условия пересмотра"], [
            (names.get(str(d["candidate_id"]), "Неизвестно"),
             {"monitor": "Мониторинг", "develop": "Разработка", "license": "Лицензирование", "manufacture": "Производство", "deprioritize": "Снижение приоритета"}.get(r["action"], r["action"]),
             "Да" if r.get("conditional") else "Нет", r["rationale"].get("clinical"), r["rationale"].get("russian_demand"),
             r["rationale"].get("legal"), r["rationale"].get("technology"), r.get("main_risk"), r.get("reconsider_if"))
            for d in dossiers for r in d.get("recommendations", [])
        ], [32, 24, 14, 65, 45, 45, 45, 60, 65])
        sheet("Ограничения", ["Ограничение"], [(x,) for x in result.get("limitations", [])], [120])
