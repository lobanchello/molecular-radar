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
    "completed": "Завершено", "partial": "Частичный выпуск", "failed": "Ошибка",
}
ACTION = {
    "monitor": "Наблюдать",
    "develop": "Разработка",
    "license": "Лицензирование",
    "manufacture": "Производство",
    "deprioritize": "Снижение приоритета",
}
KINDS = {"low": "Пессимистичный", "base": "Базовый", "high": "Оптимистичный"}
PRODUCT_TYPES = {"small_molecule": "Малая молекула", "biologic": "Биопрепарат", "cell": "Клеточный препарат",
                 "gene": "Генная терапия", "other": "Другое", "unknown": "Тип не установлен"}
EVENT_KINDS = {
    "protocol_published": "Опубликован протокол", "recruitment_started": "Начат набор",
    "target_study_started": "Начато исследование", "first_human_data": "Первые данные у людей",
    "final_results": "Опубликованы результаты", "interim_results": "Промежуточные результаты",
    "terminated": "Прекращено", "suspended": "Приостановлено", "withdrawn": "Отозвано",
    "approved": "Одобрено", "indication_added": "Добавлено показание", "rejected": "Отказ",
    "application_submitted": "Подана заявка", "application_accepted": "Заявка принята",
    "administrative_update": "Обновление записи",
}
STUDY_STATUS = {
    "COMPLETED": "Завершено", "ACTIVE_NOT_RECRUITING": "Активно, набор завершён", "RECRUITING": "Набор участников",
    "TERMINATED": "Прекращено", "SUSPENDED": "Приостановлено", "WITHDRAWN": "Отозвано",
    "NOT_YET_RECRUITING": "Набор ещё не начат", "ENROLLING_BY_INVITATION": "Набор по приглашению",
}
ENDPOINT_TYPES = {"primary": "Первичная", "secondary": "Вторичная", "exploratory": "Поисковая", "other": "Другая"}
MARKET_FIELDS = {
    "population": "Исходная популяция", "eligibility_share": "Доля подходящих", "access_share": "Доля с доступом",
    "uptake_share": "Проникновение", "monthly_dropout_share": "Месячное выбытие", "annual_dropout_share": "Годовое выбытие",
    "launch_year": "Год запуска", "launch_month": "Месяц запуска", "daily_dose": "Суточная доза",
    "package_amount": "Количество вещества в упаковке", "dose_unit": "Единица дозировки",
    "net_price": "Чистая цена упаковки", "price_reference": "Ценовой ориентир", "monthly_new_patients": "План подключений",
    "prevalence": "Распространённость", "incidence": "Заболеваемость", "age_structure": "Возрастная структура",
    "treatment_duration": "Длительность терапии", "procurement_volume": "Объём закупок",
}
ORIGINS = {"source": "Источник", "user_verified": "Проверено пользователем", "user": "Пользовательское допущение",
           "expert": "Экспертное допущение", "ai": "Допущение ИИ", "derived": "Расчётное значение",
           "price_reference": "Ценовой ориентир"}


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


RU_RESTRICTION = "Ограничение в РФ"


def ru_notice(url):
    """Column text for a source link; computed from the host at export time."""
    from radar.normalization.ru_restrictions import restriction_for

    found = restriction_for(url) if url else None
    return found["label"] if found else None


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
                date_column = header in {"Дата", "Дата цены", "Дата источника", "Публикация", "Загрузка"}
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
            ru_notice(rec.get("url")),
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
                ru_notice(rec.get("url")),
            )



def present_number(value):
    from radar.pipeline.numeric_evidence import decimal_value

    if isinstance(value, str) and (number := decimal_value(value)) is not None:
        return number
    return value


def study_plan(study):
    outcomes = (study.get("design") or {}).get("registry_outcomes") or {}
    return [
        f'{label} · {item["measure"]}' + (f' ({item["timeFrame"]})' if item.get("timeFrame") else "")
        for key, label in (("primaryOutcomes", "Первичная"), ("secondaryOutcomes", "Вторичная"))
        for item in outcomes.get(key, [])
        if item.get("measure")
    ]

RESEARCH_ACTION = {
    "prioritize_research": "Приоритетное изучение", "continue_research": "Продолжить изучение",
    "monitor": "Наблюдать", "deprioritize": "Рассмотреть снижение приоритета",
    "insufficient_evidence": "Недостаточно доказательств",
}
COMMERCIAL_ACTION = {
    "consider_development": "Рассмотреть разработку", "consider_licensing": "Рассмотреть лицензирование",
    "consider_manufacturing": "Рассмотреть производство", "defer": "Отложить решение",
    "insufficient_data": "Недостаточно данных",
}


def decision_source_ids(recommendations):
    return {str(ref) for item in recommendations
            for ref in (item.get("rationale") or {}).get("evidence_refs", [])} | {
        str(ref) for item in recommendations for level in ("research", "commercial")
        for ref in ((item.get("assessment") or {}).get(level) or {}).get("evidence_refs", [])
    }


def decision_report(wb, dossiers):
    rows = []
    for dossier in dossiers:
        candidate = (dossier.get("content", {}).get("passport") or {}).get("name") or EMPTY
        records = {str(item["id"]): item for item in _rows(dossier.get("evidence_records"))}
        for item in _rows(dossier.get("recommendations")):
            assessment = item.get("assessment")
            if not assessment:
                rows.append((candidate, None, item.get("created_at"), item.get("author"), "Научная",
                             "Не оценено", "Запись прежней версии", None, None, None, None, None, None, None, None, None))
                rows.append((candidate, None, item.get("created_at"), item.get("author"), "Коммерческая",
                             ACTION.get(item.get("action"), EMPTY), "Запись прежней версии", None, item.get("rationale"),
                             None, item.get("main_risk"), item.get("reconsider_if"), item.get("market_scenario_id"),
                             None, None, None))
                continue
            scenario = KINDS.get(assessment.get("scenario_kind"))
            for key, label, labels in (("research", "Научная", RESEARCH_ACTION),
                                       ("commercial", "Коммерческая", COMMERCIAL_ACTION)):
                level = assessment[key]
                review = assessment.get(f"{key}_review_status") or assessment["review_status"]
                state = "Экспертно проверена" if review == "expert_reviewed" else "Предварительная"
                status = "Требует пересмотра" if key == "commercial" and item.get("commercial_stale") else None
                context = (candidate, assessment["version"], item.get("created_at"), item.get("author"), label,
                           labels.get(level["action"]), state, status, [level["rationale"], *level.get("factors", [])],
                           level["next_step"], level["main_risk"], level["reconsider_if"],
                           f"{scenario}, версия {assessment['scenario_version']}" if scenario else None,
                           level.get("limitations"))
                refs = [records.get(str(ref), {}) for ref in level.get("evidence_refs", [])] or [{}]
                for record in refs:
                    rows.append((*context, record.get("title") or record.get("publisher"), record.get("url"),
                                 assessment["rules_version"], assessment["reason"]))
    report_sheet(
        wb, "Оценки исследований и рынка",
        ["Молекула", "Версия", "Дата", "Автор", "Уровень", "Действие", "Экспертная проверка",
         "Актуальность", "Основания", "Следующий шаг", "Основной риск", "Условие пересмотра",
         "Связанный сценарий", "Ограничения", "Источник", "Ссылка", "Версия правил", "Причина версии"],
        rows, [28, 12, 16, 24, 19, 34, 24, 24, 60, 55, 55, 58, 34, 55, 36, 55, 16, 55],
        url_column=16,
    )


def dossier_report(wb, data):
    content = data.get("content") or {}
    passport = content.get("passport") or {}
    run = data.get("run_metadata") or {}
    cohort = content.get("target_cohort") or {}
    clinical = content.get("clinical_evidence") or {}
    recs = _rows(data.get("recommendations"))
    studies = _rows(clinical.get("studies"))
    results = _rows(clinical.get("results"))
    applications = _rows(passport.get("regulatory_applications"))
    labels = _rows(passport.get("label_products"))
    source_records = {str(r.get("id")): r for r in _rows(data.get("evidence_records"))}
    source_urls = {rid: record.get("url") for rid, record in source_records.items()}
    market = content.get("russian_alternatives")
    market_data = market if isinstance(market, dict) else {}
    local = _rows((market_data.get("disease_level_assessment") or {}).get("alternatives"))
    scenarios = _rows(data.get("market_scenarios"))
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
            ("Тип препарата", PRODUCT_TYPES.get(passport.get("product_type"), EMPTY)),
            ("Клиническая зрелость", ", ".join(passport.get("phases") or []) or EMPTY),
            ("Клинические исследования", len(studies)),
            ("Опубликованные показатели", f"{sum(x.get('value') is not None for x in results)} числовых значений" if results else EMPTY),
            ("Регуляторные сведения", ", ".join(a["application"] for a in applications) or EMPTY),
            ("Российские альтернативы", [item.get("statement") for item in local] or
             [item.get("name") for item in _items(market)] or EMPTY),
            ("Когорта", cohort.get("name") or "Требуется подтверждение целевой когорты"),
            ("Экономические сценарии", [KINDS.get(item.get("kind")) for item in scenarios] or "Сценарии ещё не сохранены"),
            ("Что проверить", "Применимость клинических результатов, регистрацию в России и основания рыночного расчёта."),
            (
                "Ограничения",
                content.get("limitations") or run.get("limitations") or EMPTY,
            ),
            *[
                (ACTION.get(r.get("action"), "Рекомендация"), r.get("rationale"))
                for r in recs if not r.get("assessment")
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
        "aliases": "Синонимы и коды разработки",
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
            (title, PRODUCT_TYPES.get(passport[key], EMPTY) if key == "product_type"
             else ", ".join(item["alias"] for item in passport[key] if item.get("alias")) if key == "aliases"
             else passport[key])
            for key, title in attrs.items() if passport.get(key)
        ] + [
            ("Спонсоры клинических исследований", ", ".join(dict.fromkeys(x["sponsor"] for x in studies if x.get("sponsor"))) or EMPTY),
            ("Заявители FDA", ", ".join(dict.fromkeys(x["applicant"] for x in applications if x.get("applicant"))) or EMPTY),
            *[("Механизм по инструкции", label.get("mechanism")) for label in labels if label.get("mechanism")],
            *[("Показания по инструкции США", label.get("indications")) for label in labels if label.get("indications")],
        ],
        [30, 100],
    )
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
    report_sheet(
        wb, "Исследования",
        ["Исследование", "Фаза", "Статус", "Участники", "Спонсор", "Запланированные конечные точки", "URL"],
        [(study_labels[s.get("id")], ", ".join(s.get("phase_tags") or []) or s.get("phase"),
          STUDY_STATUS.get(s.get("status"), EMPTY), s.get("enrollment"), s.get("sponsor"), study_plan(s),
          next((source_urls.get(str(i.get("source_record_id"))) for i in s.get("identifiers", [])
                if source_urls.get(str(i.get("source_record_id")))), None)) for s in studies],
        [28, 12, 24, 15, 34, 65, 65], url_column=7,
    )
    report_sheet(
        wb,
        "События",
        ["Дата", "Точность", "Страна", "Тип", "Описание", "Сигнал", "Источник", RU_RESTRICTION],
        [
            (
                x.get("event_date"),
                x.get("date_precision"),
                x.get("country"),
                EVENT_KINDS.get(x.get("kind"), "Событие"),
                x.get("summary"),
                {"positive": "Положительный", "negative": "Отрицательный"}.get(x.get("signal"), "Не классифицирован"),
                url,
                ru_notice(url),
            )
            for x in _rows(data.get("events"))
            for url in [next((e.get("url") for e in x.get("evidence", []) if e.get("url")), None)]
        ],
        [15, 15, 12, 25, 60, 16, 60, 34],
        url_column=7,
    )
    report_sheet(
        wb, "Клинические результаты",
        ["Исследование", "Тип", "Конечная точка", "Группа", "Срок",
         "Численность", "Значение", "Единица", "Сравнения по реестру", "URL"],
        [(study_labels.get(x.get("study_id")), ENDPOINT_TYPES.get(x.get("endpoint_type")),
          x.get("endpoint"), x.get("arm"), x.get("followup"), x.get("sample_size"),
          present_number(x.get("value")), x.get("unit"),
          ["p " + str(item.get("pValueModifier") or "=") + " " + str(item["pValue"])
           for item in (x.get("statistics") or {}).get("comparisons", []) if item.get("pValue")],
          source_urls.get(str(x.get("source_record_id")))) for x in results],
        [25, 16, 48, 40, 20, 15, 18, 18, 26, 65], url_column=10,
    )
    report_sheet(
        wb, "Безопасность",
        ["Исследование", "Конечная точка", "Группа", "События у пациентов", "Пациенты под наблюдением", "Срок", "URL"],
        [(study_labels.get(x.get("study_id")), x.get("measure"), x.get("arm"), x.get("affected"),
          x.get("at_risk"), x.get("time_frame"), x.get("url")) for x in _rows(clinical.get("safety"))],
        [26, 32, 38, 22, 24, 28, 65], url_column=7,
    )
    report_sheet(
        wb, "Регуляторные сведения",
        ["Страна", "Источник", "Заявка или инструкция", "Тип", "Статус", "Дата", "Форма, дозировка или упаковка", "URL"],
        [
            ("США", "FDA", app["application"],
             {"ORIG": "Первичная заявка", "SUPPL": "Дополнение"}.get(action.get("type"), "Действие"),
             {"AP": "Одобрено действие по заявке", "TA": "Предварительное одобрение"}.get(action.get("status"), "См. первоисточник"),
             action.get("date"), [" ".join(str(p.get(k) or "") for k in ("brand", "form", "strength")).strip()
                                  for p in app.get("products", [])], app.get("url"))
            for app in applications for action in app.get("actions", []) or [{}]
        ] + [
            ("США", "DailyMed", label.get("title"), "Инструкция", "Сведения инструкции США", label.get("date"),
             [f'{p["brand"]} · {p["form"]} · {p["strength"]} {p["unit"]}' +
              ("/мл" if p["basis"] == "mL" else " на единицу") +
              "".join(f' | Упаковка: {pack["count"]} {"мл" if pack["container_unit"] == "mL" else "шт."}, NDC {pack["ndc"]}'
                      for pack in p.get("packages", [])) for p in label.get("products", [])], label.get("url"))
            for label in labels
        ],
        [15, 16, 50, 25, 34, 16, 62, 65], url_column=8,
    )
    report_sheet(
        wb, "Ограничения", ["Ограничение"], [(x,) for x in _rows(content.get("limitations"))], [110],
    )
    observations = []
    for item in _rows(market_data.get("market_observations")):
        evidence = _rows(item.get("evidence")) or [{}]
        for ref in evidence:
            observations.append((
                "Заболевание" if item.get("observation_scope") == "disease" else "Молекула", MARKET_FIELDS.get(item.get("key")),
                present_number(item.get("value")), item.get("unit"), item.get("denominator"),
                item.get("scope"), item.get("country"), item.get("date"),
                ref.get("quote"), "Требуется проверка", source_urls.get(str(ref.get("source_record_id"))),
            ))
    report_sheet(
        wb, "Экономические наблюдения",
        ["Уровень", "Параметр", "Значение", "Единица", "Знаменатель",
         "Контекст", "Страна", "Дата источника", "Цитата", "Статус", "URL"],
        observations, [18, 28, 16, 20, 25, 55, 14, 40, 75, 24, 65], url_column=11,
    )
    draft = market_data.get("target_cohort_draft")
    if isinstance(draft, dict):
        report_sheet(
            wb, "Черновик когорты", ["Поле", "Значение"],
            [("Статус", "Не утверждено"), ("Название", draft.get("name")),
             ("Исследование", draft.get("study_label")),
             ("Первоисточник", source_urls.get(str(draft.get("source_record_id")))),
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
            [(cohort.get("name"), None, None, None, None, None, {
                "criteria": (cohort.get("criteria") or {}).get("inclusion"),
                "Численность": (cohort.get("criteria") or {}).get("population"),
                "Территория": (cohort.get("criteria") or {}).get("territory"),
            })]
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
    report_sheet(
        wb, "Стандарт терапии в РФ", ["Сведения по заболеванию", "Цитата", "URL"],
        [(item.get("statement"), ref.get("quote"), source_urls.get(str(ref.get("source_record_id"))))
         for item in local for ref in _rows(item.get("evidence"))],
        [65, 68, 65], url_column=3,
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
            RU_RESTRICTION,
        ],
        _source_rows(_rows(data.get("evidence_records")), _rows(data.get("claims"))),
        [10, 24, 40, 62, 22, 22, 65, 32, 22, 34],
        url_column=4,
    )
    ws = report_sheet(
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
    if len(scenarios) > 1:
        from openpyxl.chart import BarChart, Reference

        chart = BarChart()
        chart.title = "Годовая выручка по сценариям"
        chart.y_axis.title = "Рубли"
        chart.add_data(Reference(ws, min_col=5, min_row=1, max_row=ws.max_row), titles_from_data=True)
        chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=ws.max_row))
        ws.add_chart(chart, "A7")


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
