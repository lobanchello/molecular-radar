"""Human-readable XLSX sheets for saved dossiers and evidence."""

from datetime import UTC, date, datetime
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID

from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

EMPTY = "Недостаточно данных"
STATUS = {
    "draft": "Черновик",
    "reviewed": "Проверено",
    "published": "Опубликовано",
    "verified": "Подтверждено",
    "unverified": "Не проверено",
    "not_found": "Сведения не найдены",
    "conflicting": "Противоречие",
    "assumption": "Допущение",
    "not_applicable": "Неприменимо",
}
ACTION = {
    "monitor": "Наблюдать",
    "develop": "Разработка",
    "license": "Лицензирование",
    "manufacture": "Производство",
    "deprioritize": "Снижение приоритета",
}
KINDS = {"low": "Низкий", "base": "Базовый", "high": "Высокий"}


_LABELS = {
    "clinical": "Клинические сведения",
    "russian_demand": "Спрос в РФ",
    "legal": "Правовые условия",
    "technology": "Технология",
    "name": "Название",
    "language": "Язык",
    "phase": "Фаза",
    "release_type": "Высвобождение",
    "route": "Путь введения",
    "dosage_form": "Форма препарата",
    "description": "Описание",
    "study_type": "Тип исследования",
    "randomization": "Рандомизация",
    "masking": "Ослепление",
    "role": "Роль",
    "arms": "Группы",
    "interventions": "Вмешательства",
    "endpoints": "Конечные точки",
    "system": "Система",
    "code": "Код",
    "jurisdiction": "Юрисдикция",
    "scope": "Область",
    "status": "Статус",
    "criteria": "Критерии",
    "verified": "Подтверждено",
}
_TECHNICAL = {
    "id",
    "content_hash",
    "source_record_id",
    "raw_payload",
    "extraction_meta",
}


def _readable(value):
    if isinstance(value, dict):
        return "\n".join(
            f"{_LABELS.get(key, key.replace('_', ' ').capitalize())}: {text}"
            for key, item in value.items()
            if key not in _TECHNICAL and not key.endswith("_id")
            if (text := _readable(item))
        )
    if isinstance(value, list):
        return "\n".join(text for item in value if (text := _readable(item)))
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if value is None:
        return ""
    if isinstance(value, (str, UUID)):
        return str(value)
    return str(value)


def _plain(cell, value):
    # Keep source text literal even when it starts with an Excel formula marker.
    if isinstance(value, (dict, list)):
        value = _readable(value)
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32767]
        cell.data_type = "s"
    else:
        cell.value = value


def _date_cell(cell, value):
    if not isinstance(value, str):
        return False
    try:
        parsed = (
            date.fromisoformat(value)
            if len(value) == 10
            else datetime.fromisoformat(value)
        )
    except ValueError:
        return False
    if isinstance(parsed, datetime) and parsed.tzinfo:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    cell.value = parsed
    cell.number_format = (
        "dd.mm.yyyy hh:mm" if isinstance(parsed, datetime) else "dd.mm.yyyy"
    )
    return True


def _rows(value):
    return value if isinstance(value, list) else []


def _items(value):
    return _rows(value.get("items")) if isinstance(value, dict) else _rows(value)


def _valid_link(value):
    if not isinstance(value, str) or any(c.isspace() for c in value):
        return False
    try:
        parsed = urlsplit(value)
        return (
            parsed.scheme in {"https", "http"}
            and bool(parsed.hostname)
            and not (parsed.username or parsed.password)
        )
    except ValueError:
        return False


def report_sheet(wb, name, headers, rows, widths, *, url_column=None):
    ws = wb.create_sheet(name)
    ws.append(headers)
    for values in rows:
        values = tuple(
            _readable(v) if isinstance(v, (dict, list)) else v for v in values
        )
        # Split long source text into continuation rows without losing the excerpt.
        parts = (
            max((len(v) + 29999) // 30000 for v in values if isinstance(v, str))
            if any(isinstance(v, str) for v in values)
            else 1
        )
        for part in range(max(1, parts)):
            row = ws.max_row + 1
            for index, value in enumerate(values, 1):
                cell = ws.cell(row, index)
                if isinstance(value, str) and len(value) > 30000:
                    value = value[part * 30000 : (part + 1) * 30000] or None
                elif part and index != 1:
                    value = None
                header = headers[index - 1]
                date_column = header in {"Дата", "Дата цены", "Публикация", "Загрузка"}
                summary_date = index == 2 and values[0] in {
                    "Дата среза",
                    "Начало периода",
                    "Конец периода",
                }
                if not ((date_column or summary_date) and _date_cell(cell, value)):
                    _plain(cell, value)
                if isinstance(value, Decimal) and header.endswith("руб."):
                    cell.number_format = '#,##0.00 "руб."'
                if index == url_column and _valid_link(value):
                    cell.hyperlink = value
                    cell.style = "Hyperlink"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
    if ws.max_row == 1:
        _plain(ws.cell(2, 1), EMPTY)
    for column, width in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(column)].width = width
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="182B3A")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def _source_rows(records, claims):
    sources = {str(row["id"]): row for row in records if row.get("id")}
    identifiers = {key: f"И-{i}" for i, key in enumerate(sources, 1)}
    seen = set()
    for claim in claims:
        source_id = str(claim.get("source_record_id") or "")
        rec = sources.get(source_id, {})
        seen.add(source_id)
        yield (
            identifiers.get(source_id),
            rec.get("publisher"),
            rec.get("title") or rec.get("external_id"),
            rec.get("url"),
            rec.get("published_at"),
            rec.get("fetched_at"),
            claim.get("excerpt"),
            claim.get("field_path"),
            STATUS.get(claim.get("status"), "Нет сведений"),
        )
    for key, rec in sources.items():
        if key not in seen:
            yield (
                identifiers[key],
                rec.get("publisher"),
                rec.get("title") or rec.get("external_id"),
                rec.get("url"),
                rec.get("published_at"),
                rec.get("fetched_at"),
                None,
                None,
                None,
            )


def dossier_report(wb, data):
    content = data.get("content") or {}
    passport = content.get("passport") or {}
    run = data.get("run_metadata") or {}
    cohort = content.get("target_cohort") or {}
    clinical = content.get("clinical_evidence") or {}
    recs = _rows(data.get("recommendations"))
    report_sheet(
        wb,
        "Резюме",
        ["Показатель", "Значение"],
        [
            ("Заболевание", run.get("disease_name") or EMPTY),
            ("Кандидат", passport.get("name") or EMPTY),
            ("Дата среза", run.get("as_of")),
            ("Начало периода", run.get("period_start")),
            ("Конец периода", run.get("period_end")),
            ("Версия", data.get("version")),
            ("Статус", STATUS.get(data.get("status"), "Нет сведений")),
            (
                "Ограничения",
                content.get("limitations") or run.get("limitations") or EMPTY,
            ),
            *[
                (ACTION.get(r.get("action"), "Рекомендация"), r.get("rationale"))
                for r in recs
            ],
            *[("Главный риск", r.get("main_risk")) for r in recs if r.get("main_risk")],
            *[
                ("Условие пересмотра", r.get("reconsider_if"))
                for r in recs
                if r.get("reconsider_if")
            ],
        ],
        [28, 105],
    )
    attrs = {
        "name": "Название",
        "aliases": "Алиасы",
        "product_type": "Тип продукта",
        "targets": "Мишени",
        "mechanism_of_action": "Механизм",
        "developers": "Разработчики",
        "phases": "Фазы",
        "products": "Формы препарата",
        "classification_codes": "Классификация",
    }
    report_sheet(
        wb,
        "Паспорт молекулы",
        ["Поле", "Сведения"],
        [
            (title, passport[key])
            for key, title in attrs.items()
            if passport.get(key) is not None
        ],
        [30, 100],
    )
    studies = _rows(clinical.get("studies"))
    study_labels = {
        s.get("id"): (
            ", ".join(
                x["external_id"]
                for x in s.get("identifiers", [])
                if x.get("external_id")
            )
            or s.get("protocol_number")
            or "Исследование"
        )
        for s in studies
    }
    study_rows = [
        (
            study_labels[s.get("id")],
            s.get("phase"),
            s.get("status"),
            s.get("enrollment"),
            s.get("design"),
            None,
            None,
            None,
        )
        for s in studies
    ]
    for result in _rows(clinical.get("results")):
        study_rows.append(
            (
                study_labels.get(result.get("study_id")),
                None,
                None,
                result.get("sample_size"),
                result.get("arm"),
                result.get("endpoint"),
                result.get("value"),
                result.get("unit"),
            )
        )
    report_sheet(
        wb,
        "Исследования",
        [
            "Исследование",
            "Фаза",
            "Статус",
            "Численность",
            "Дизайн / группа",
            "Конечная точка",
            "Результат",
            "Единица",
        ],
        study_rows,
        [28, 12, 18, 15, 45, 40, 15, 16],
    )
    report_sheet(
        wb,
        "События",
        ["Дата", "Точность", "Страна", "Тип", "Описание", "Сигнал", "Источник"],
        [
            (
                x.get("event_date"),
                x.get("date_precision"),
                x.get("country"),
                x.get("kind"),
                x.get("summary"),
                x.get("signal"),
                next(
                    (e.get("url") for e in x.get("evidence", []) if e.get("url")), None
                ),
            )
            for x in _rows(data.get("events"))
        ],
        [15, 15, 12, 25, 60, 16, 60],
        url_column=7,
    )
    report_sheet(
        wb, "Клинические результаты",
        ["Исследование", "Тип", "Конечная точка", "Группа", "Срок",
         "Численность", "Значение", "Единица", "Источник"],
        [(study_labels.get(x.get("study_id")), x.get("endpoint_type"),
          x.get("endpoint"), x.get("arm"), x.get("followup"),
          x.get("sample_size"), x.get("value"), x.get("unit"),
          x.get("source_record_id")) for x in _rows(clinical.get("results"))],
        [25, 16, 48, 40, 20, 15, 18, 18, 40],
    )
    market = content.get("russian_alternatives")
    market_data = market if isinstance(market, dict) else {}
    observations = []
    source_urls = {str(r.get("id")): r.get("url") for r in _rows(data.get("evidence_records"))}
    for item in _rows(market_data.get("market_observations")):
        evidence = _rows(item.get("evidence")) or [{}]
        for ref in evidence:
            observations.append((
                item.get("observation_scope") or "candidate", item.get("key"),
                item.get("value"), item.get("unit"), item.get("denominator"),
                item.get("scope"), item.get("country"), ref.get("source_record_id"),
                ref.get("quote"), "Требуется проверка", source_urls.get(str(ref.get("source_record_id"))),
            ))
    report_sheet(
        wb, "Экономические наблюдения",
        ["Уровень", "Параметр", "Значение", "Единица", "Знаменатель",
         "Контекст", "Страна", "Источник", "Цитата", "Статус", "URL"],
        observations, [18, 28, 16, 20, 25, 55, 14, 40, 75, 24, 65], url_column=11,
    )
    draft = market_data.get("target_cohort_draft")
    if isinstance(draft, dict):
        report_sheet(
            wb, "Черновик когорты", ["Поле", "Значение"],
            [("Статус", "Не утверждено"), ("Название", draft.get("name")),
             ("Исследование", draft.get("study_label")),
             ("Источник", draft.get("source_record_id")),
             ("Критерии исследования", draft.get("eligibility_text")),
             ("Возраст от", draft.get("age_min")), ("Возраст до", draft.get("age_max")),
             ("Ограничения", draft.get("limitations"))], [30, 100],
        )
    report_sheet(
        wb,
        "Российский рынок",
        [
            "Подход / когорта",
            "Регистрация",
            "Доступ",
            "Цена",
            "Валюта",
            "Дата цены",
            "Ограничения",
        ],
        (
            [(cohort.get("name"), None, None, None, None, None, cohort.get("criteria"))]
            if cohort
            else []
        )
        + [
            (
                a.get("name"),
                a.get("registration"),
                a.get("access"),
                a.get("price"),
                a.get("currency"),
                a.get("price_date"),
                a.get("regimen"),
            )
            for a in _items(market)
        ],
        [36, 36, 28, 16, 14, 17, 60],
    )
    patents = [
        (
            a.get("number"),
            a.get("territory"),
            a.get("holder"),
            a.get("status"),
            a.get("scope"),
        )
        for a in _items(content.get("patent_assessment"))
    ]
    if content.get("technology"):
        patents.append(("Технология", None, None, None, content["technology"]))
    report_sheet(
        wb,
        "Патенты и технология",
        ["Запись", "Территория", "Правообладатель", "Статус", "Сведения"],
        patents,
        [28, 18, 32, 24, 75],
    )
    report_sheet(
        wb, "Аналитические выводы",
        ["Регион", "Раздел", "Утверждение", "Статус проверки", "Цитата", "ID источника", "URL"],
        [
            ("Россия" if str(c.get("field_path", "")).startswith("russian_alternatives.") else "Международный",
             _LABELS.get(str(c["field_path"]).split(".")[2], str(c["field_path"]).split(".")[2]),
             c.get("value"), STATUS.get(c.get("status"), "Нет сведений"), c.get("excerpt"),
             c.get("source_record_id"), source_urls.get(str(c.get("source_record_id"))))
            for c in _rows(data.get("claims"))
            if str(c.get("field_path", "")).startswith(("world_context.ai_analysis.", "russian_alternatives.ai_analysis."))
            and len(str(c["field_path"]).split(".")) >= 4
        ], [18, 30, 75, 22, 75, 40, 65], url_column=7,
    )
    report_sheet(
        wb,
        "Источники",
        [
            "ID",
            "Издатель",
            "Документ",
            "URL",
            "Публикация",
            "Загрузка",
            "Цитата",
            "Утверждение",
            "Проверка",
        ],
        _source_rows(_rows(data.get("evidence_records")), _rows(data.get("claims"))),
        [10, 24, 40, 62, 22, 22, 65, 32, 22],
        url_column=4,
    )
    report_sheet(
        wb,
        "Сценарии",
        ["Сценарий", "Версия", "Пациенты", "Упаковки", "Выручка, руб.", "Формула"],
        [
            (
                KINDS.get(s.get("kind")),
                s.get("version"),
                s["results"].get("unique_patients"),
                Decimal(s["results"]["annual_packs"]),
                Decimal(s["results"]["annual_revenue"]),
                s.get("formula_version"),
            )
            for s in _rows(data.get("market_scenarios"))
        ],
        [20, 12, 16, 18, 22, 38],
    )


def comparison_report(wb, data):
    report_sheet(
        wb,
        "Резюме",
        ["Раздел", "Сведения"],
        [
            ("Новые кандидаты", len(data["added_candidates"])),
            ("Отсутствующие кандидаты", len(data["removed_candidates"])),
            ("Изменившиеся события", len(data["changed_events"])),
            ("Ограничения", data["limitations"] or "Не указаны"),
        ],
        [35, 85],
    )
    report_sheet(
        wb,
        "Кандидаты",
        ["Изменение", "Название", "Тип", "Фазы"],
        [
            (label, c["name"], c["product_type"], c["phases"])
            for label, key in (
                ("Добавлен", "added_candidates"),
                ("Отсутствует", "removed_candidates"),
            )
            for c in data[key]
        ],
        [22, 44, 23, 22],
    )
    events = [
        (label, event)
        for label, key in (("Новое", "added_events"), ("Отсутствует", "removed_events"))
        for event in data[key]
    ]
    for change in data["changed_events"]:
        events.extend((("Было", change["before"]), ("Стало", change["after"])))
    report_sheet(
        wb,
        "События",
        ["Изменение", "Дата", "Страна", "Тип", "Описание", "Источник"],
        [
            (
                label,
                e.get("event_date"),
                e.get("country"),
                e["kind"],
                e.get("summary"),
                next(
                    (item["url"] for item in e.get("evidence", []) if item.get("url")),
                    None,
                ),
            )
            for label, e in events
        ],
        [20, 16, 13, 25, 70, 75],
        url_column=6,
    )
    report_sheet(
        wb,
        "Покрытие источников",
        ["До", "После"],
        [(pair.get("before"), pair.get("after")) for pair in data["coverage_changes"]],
        [65, 65],
    )
