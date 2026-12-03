"""Versioned rules for dossier decisions supported by evidence in the frozen slice."""

from collections import defaultdict
from uuid import UUID

from radar.schemas.recommendations import CommercialDecision, ResearchDecision

RULES_VERSION = "3.6.0"
RESEARCH_OUTCOME = "clinical_evidence.expert_outcome"
RESEARCH_CONTEXT = "clinical_evidence.decision_context"
RESEARCH_DIMENSIONS = {
    "design": "Дизайн исследования",
    "cohort": "Когорта и показание",
    "endpoints": "Конечные точки",
    "control": "Контрольная группа",
    "safety": "Безопасность",
    "limitations": "Ограничения сопоставимости",
}
COMMERCIAL_FACTORS = {
    "russian_alternatives.demand_assessment": "Российская потребность и альтернативы",
    "russian_alternatives.registration_assessment": "Регистрация в России",
    "patent_assessment.summary": "Патенты и права",
    "technology.summary": "Технологическая реализуемость",
}
COMMERCIAL_BASIS = "technology.commercial_option"


def verified_claims(claims):
    return {
        claim.field_path: claim
        for claim in claims
        if claim.status == "verified" and claim.source_record_id and claim.excerpt
    }


def evidence_refs(*claims):
    return sorted({claim.source_record_id for claim in claims if claim}, key=str)


def active_evidence(dossier):
    clinical = dossier.content.get("clinical_evidence") or {}
    if clinical.get("results"):
        return []
    matches = set()
    for study in clinical.get("studies") or []:
        if str(dossier.disease_id) not in map(str, study.get("disease_ids", [])):
            continue
        if not any(
            str(candidate.get("candidate_id")) == str(dossier.candidate_id)
            and candidate.get("role") == "investigational"
            for candidate in study.get("candidates") or []
        ):
            continue
        design = study.get("design") or {}
        if design.get("status_conflict"):
            continue
        for observation in design.get("status_observations") or []:
            if (
                observation.get("scope") == "study"
                and observation.get("normalized_status")
                in {"recruiting", "active_not_recruiting", "enrolling_by_invitation"}
                and observation.get("result_status") == "not_published"
            ):
                try:
                    matches.add(UUID(str(observation.get("source_record_id"))))
                except ValueError:
                    continue
    return sorted(matches, key=str)


def research_decision(claims, active_refs, prioritize=False, preliminary=None):
    by_path = defaultdict(list)
    for claim in claims:
        by_path[claim.field_path].append(claim)
    verified = verified_claims(claims)
    outcome = verified.get(RESEARCH_OUTCOME)
    context = verified.get(RESEARCH_CONTEXT)
    refs = evidence_refs(outcome, context)
    result = outcome.value if outcome else None
    conflicts = any(
        claim.status == "conflicting"
        for path in (RESEARCH_OUTCOME, RESEARCH_CONTEXT)
        for claim in by_path[path]
    )
    limitations = [
        "Оценка относится к показанию в досье. Сопоставьте дизайн, когорту, контроль, конечные точки и безопасность."
    ]
    values = context.value if context and isinstance(context.value, dict) else {}
    factors = [
        f"{label}. {value}"
        for key, label in RESEARCH_DIMENSIONS.items()
        if isinstance(value := values.get(key), str) and value.strip()
    ]
    assessed = len(factors) == len(RESEARCH_DIMENSIONS)
    if not conflicts and result == "supportive" and assessed:
        return ResearchDecision(
            action="prioritize_research" if prioritize else "continue_research",
            rationale="Проверенные результаты по показанию обосновывают следующий исследовательский этап.",
            factors=factors,
            limitations=limitations,
            evidence_refs=refs,
            next_step="Составьте протокол проверки эффекта и безопасности в сопоставимой когорте с контролем.",
            main_risk="Переносимость результатов между когортами и неопределённость долгосрочной безопасности.",
            reconsider_if="Поступят результаты по заранее выбранной конечной точке или новые данные о безопасности.",
        )
    if not conflicts and result == "negative" and assessed:
        return ResearchDecision(
            action="deprioritize",
            rationale="Проверенный отрицательный результат или остановка программы по показанию.",
            factors=factors,
            limitations=[
                *limitations,
                "Остановка одного исследования не подтверждает остановку всей программы.",
            ],
            evidence_refs=refs,
            next_step="Сверьте причину остановки или отрицательного результата с протоколом и исследуемой когортой.",
            main_risk="Результат одной когорты может не распространяться на другие группы.",
            reconsider_if="Появятся подтверждённые данные для другого дизайна или релевантной подгруппы.",
        )
    if not conflicts and outcome is None and context is None and preliminary is not None:
        return preliminary
    if (
        not conflicts
        and result not in ("negative", "conflicting", "insufficient", "supportive")
        and (active_refs or result == "active")
    ):
        return ResearchDecision(
            action="monitor",
            rationale="Есть сведения об активном исследовании. Убедительные результаты ещё ожидаются.",
            factors=factors,
            limitations=limitations,
            evidence_refs=sorted(set(refs + active_refs), key=str),
            next_step="Проверьте публикацию первичной конечной точки, выборку и результаты по безопасности.",
            main_risk="Сроки и полнота публикации результатов неизвестны.",
            reconsider_if="Станут доступны результаты исследования или уточнится причина остановки.",
        )
    return ResearchDecision(
        action="insufficient_evidence",
        rationale="Клинические данные противоречивы."
        if conflicts or result == "conflicting"
        else "Для вывода по показанию недостаточно проверенных клинических сведений.",
        factors=factors,
        evidence_refs=refs,
        limitations=limitations,
        next_step="В экспертной проверке заполните оценку результатов и контекст: дизайн, когорту, конечные точки, контроль, безопасность и сопоставимость.",
        main_risk="Неопределённость результатов и их применимости к целевой группе.",
        reconsider_if="Появятся проверенные результаты с контекстом или будет разрешено противоречие.",
    )


def commercial_decision(claims, research, scenario, option=None):
    verified = verified_claims(claims)
    commercial_basis = verified.get(COMMERCIAL_BASIS)
    factors = []
    missing = []
    used = []
    conflicted = {claim.field_path for claim in claims if claim.status == "conflicting"}
    for path, label in COMMERCIAL_FACTORS.items():
        claim = verified.get(path)
        if (
            claim
            and isinstance(claim.value, str)
            and claim.value.strip()
            and path not in conflicted
        ):
            used.append(claim)
            factors.append(f"{label}. {claim.value}")
        else:
            missing.append(label)
    if scenario is None:
        missing.append("Актуальный сохранённый сценарий для текущей когорты")
    scientific = research.action in ("continue_research", "prioritize_research")
    supported = bool(
        option
        and scientific
        and not missing
        and COMMERCIAL_BASIS not in conflicted
        and commercial_basis
        and commercial_basis.value == option
    )
    if supported:
        used.append(commercial_basis)
    return CommercialDecision(
        action=option if supported else "insufficient_data" if missing else "defer",
        rationale="Вариант допустим к условному рассмотрению по проверенным основаниям."
        if supported
        else "Решение отложено до проверки применимости и заполнения недостающих оснований."
        if missing
        else "Сохранённые основания требуют отдельного экспертного решения по конкретному варианту.",
        factors=factors,
        limitations=[
            "Прогноз выручки не оценивает прибыль и окупаемость. Патентная свобода требует отдельной проверки.",
            *(
                ["Недостающие основания: " + "; ".join(missing) + "."]
                if missing
                else []
            ),
            *(
                ["Сценарий рассчитан на прогнозных допущениях."]
                if scenario and scenario.inputs.get("mode") == "forecast"
                else []
            ),
        ],
        evidence_refs=evidence_refs(*used),
        next_step="Проверьте права, регистрацию и применимость технологии до инвестрешения."
        if supported
        else "Уточните допущения сценария и дополните недостающие оценки в экспертной проверке.",
        main_risk="Неопределённость доступа, прав и реализуемости в России.",
        reconsider_if="Изменятся когорта, версия сценария, регистрационные или патентные сведения.",
    )


def commercial_stale(assessment, scenario_id, cohort_id, latest_by_kind):
    if assessment is None:
        return False
    if assessment.cohort_id != cohort_id:
        return True
    if scenario_id:
        return latest_by_kind.get(assessment.scenario_kind) != scenario_id
    return bool(cohort_id and latest_by_kind)
