"""Conservative preliminary decisions from a frozen release, not editable dossier text."""

from uuid import UUID

from radar.schemas.recommendations import ResearchDecision


def preliminary_research(dossier, result, allowed_refs):
    allowed = {str(ref) for ref in allowed_refs}
    candidate_id, disease_id = str(dossier.candidate_id), str(dossier.disease_id)

    def scoped_study(study):
        return disease_id in map(str, study.get("disease_ids", [])) and any(
            str(c.get("candidate_id")) == candidate_id
            and c.get("role") == "investigational"
            for c in study.get("candidates", [])
        )

    studies = {
        str(s["id"]): s for s in result.get("studies", []) if scoped_study(s)
    }
    rows = [
        r for r in result.get("study_results", [])
        if str(r.get("study_id")) in studies
        and str(r.get("source_record_id")) in allowed
        and r.get("value") is not None
        and r.get("endpoint_type") in {"primary", "secondary"}
    ]
    events = [
        (e, {str(r["id"]) for r in e.get("evidence", [])
             if str(r.get("id")) in allowed})
        for e in result.get("events", [])
        if str(e.get("candidate_id")) == candidate_id
        and str(e.get("disease_id")) == disease_id
        and (not e.get("study_id") or str(e["study_id"]) in studies)
    ]
    events = [(e, refs) for e, refs in events if refs]
    negative = [(e, refs) for e, refs in events
                if e.get("kind") in {"final_results", "interim_results"}
                and e.get("signal") == "negative"]
    stopped = [(e, refs) for e, refs in events
               if e.get("kind") in {"terminated", "suspended"}]
    approved = [(e, refs) for e, refs in events if e.get("kind") == "approved"]
    positive = [(e, refs) for e, refs in events
                if e.get("kind") in {"final_results", "interim_results"}
                and e.get("signal") == "positive"]
    publications = [(e, refs) for e, refs in events
                    if e.get("kind") in {"final_results", "interim_results"}]
    active = set()
    for study in studies.values():
        design = study.get("design") or {}
        if design.get("status_conflict"):
            continue
        for obs in design.get("status_observations") or []:
            if (obs.get("scope") == "study"
                and obs.get("normalized_status") in {
                    "recruiting", "active_not_recruiting", "enrolling_by_invitation"
                }
                and str(obs.get("source_record_id")) in allowed):
                active.add(str(obs["source_record_id"]))

    refs = {str(r["source_record_id"]) for r in rows} | active
    for _, evidence in negative + stopped + approved + positive + publications:
        refs.update(evidence)
    if not refs:
        return None

    factors = []
    if rows:
        factors.append(f"Числовые записи клинических конечных точек: {len(rows)} (не число исследований).")
    if publications:
        factors.append(f"События публикации результатов: {len(publications)}.")
    if active:
        factors.append(f"Источники сведений об активных исследованиях: {len(active)}.")
    for label, group in (
        ("События одобрения по показанию", approved),
        ("Положительные сигналы", positive),
        ("Отрицательные сигналы", negative),
        ("Остановка или приостановка исследования", stopped),
    ):
        if group:
            factors.append(f"{label}: {len(group)}.")
            for event, _ in group[:3]:
                if event.get("summary"):
                    factors.append(str(event["summary"])[:500])

    if (negative or stopped) and (approved or positive or active):
        action = "monitor"
        rationale = "Зафиксированы как неблагоприятные события, так и основания для дальнейшего наблюдения."
    elif negative:
        action = "deprioritize"
        rationale = "Отрицательный сигнал по выбранному показанию требует предварительного снижения приоритета."
    elif stopped:
        action = "monitor"
        rationale = "Зафиксирована остановка или приостановка исследования; необходимо выяснить причину."
    elif approved or positive or rows:
        action = "continue_research"
        rationale = "В срезе есть клинические результаты или регуляторные события по показанию. Целесообразен следующий этап изучения доказательств."
    elif publications:
        action = "monitor"
        rationale = "Результаты опубликованы, но из среза нельзя надёжно оценить эффект. Требуется изучение первичных документов."
    else:
        action = "monitor"
        rationale = "Есть сведения об активном исследовании; требуется наблюдение за результатами."

    return ResearchDecision(
        action=action,
        rationale=rationale,
        factors=factors,
        limitations=[
            "Предварительная автоматическая оценка, не подтверждение эффективности или безопасности.",
            "Наличие результатов не означает положительного эффекта. Остановка исследования не означает остановку всей программы.",
            "Необходимо сопоставить показание, дизайн, конечные точки, контроль и безопасность.",
        ],
        evidence_refs=sorted((UUID(ref) for ref in refs), key=str),
        next_step="Сверьте первичные документы, конечные точки и причины неблагоприятных событий.",
        main_risk="Несопоставимость исследований и неполное покрытие источников.",
        reconsider_if="Появятся новые клинические или регуляторные сведения либо эксперт уточнит интерпретацию.",
    )


def preliminary_commercial(commercial, research):
    """Distinguish next steps; never promote an option without verified commercial basis."""
    if commercial.action not in {"insufficient_data", "defer"}:
        return commercial
    if research.action == "deprioritize":
        rationale = "Отложить коммерческую оценку: есть неблагоприятный научный сигнал."
        step = "Уточните причину отрицательного результата до затрат на коммерческую оценку."
    elif research.action == "continue_research":
        rationale = "Есть основания изучить коммерческий потенциал, но выбор разработки, лицензирования или производства пока не обоснован."
        step = "Проверьте российскую регистрацию, права, потребность и технологию; рассчитайте сценарии для российской когорты."
    elif research.action == "monitor":
        rationale = "Наблюдать за разработкой; коммерческое решение отложить до уточнения клинических данных и российского рынка."
        step = "Следите за результатами и проверьте российские источники."
    else:
        return commercial
    return commercial.model_copy(update={
        "action": "defer" if research.action in {"deprioritize", "monitor"} else commercial.action,
        "rationale": rationale,
        "next_step": step,
        "evidence_refs": sorted(set(commercial.evidence_refs + research.evidence_refs), key=str),
        "factors": [*commercial.factors, "Научная оценка: " + research.rationale],
    })
