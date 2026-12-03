"""Deterministic primary discovery; known molecules are enrichment only."""

from radar.adapters.schemas import SearchQuery


def _quoted(term):
    return '"' + term.replace("\\", "\\\\").replace('"', '\\"') + '"'


def plan_queries(run, source_key, *, molecule_terms=(), limit=500):
    dictionary = run.parameters["disease_dictionary"]
    terms = tuple(
        dict.fromkeys(
            [
                dictionary["name_en"],
                *[
                    a["name"]
                    for a in dictionary.get("aliases", [])
                    if a.get("language") == "en"
                ],
            ]
        )
    )
    common = dict(
        source_key=source_key,
        disease_id=run.disease_id,
        disease_terms=terms,
        countries=tuple(run.parameters.get("countries", ())),
        period_start=run.period_start,
        period_end=run.period_end,
        as_of=run.as_of,
        limit=limit,
    )
    if source_key in {"fda", "pubchem", "dailymed"}:
        names = tuple(dict.fromkeys(x.strip() for x in molecule_terms if x.strip()))
        # One molecule per search, bounded by the calling pipeline's enrichment budget.
        return tuple(
            SearchQuery(
                **common, expression=name, molecule_terms=(name,), purpose="enrichment"
            )
            for name in names[:30]
        )
    if source_key not in {"clinicaltrials", "pubmed"}:
        return ()
    expressions = dictionary.get("search_queries", {}).get(source_key, [])
    if not expressions:
        expressions = [
            " OR ".join(
                _quoted(t) + ("[Title/Abstract]" if source_key == "pubmed" else "")
                for t in terms
            )
        ]
    # Do not constrain to study start or publication window here; old protocols can have new results.
    return tuple(
        SearchQuery(**common, expression=expr) for expr in dict.fromkeys(expressions)
    )


def publication_gap_query(dictionary, job):
    ids = tuple(dict.fromkeys(job.get("study_identifiers", [])))[:3]
    drugs = tuple(dict.fromkeys((job["name"], *job.get("aliases", [])[:3])))
    name_part = " OR ".join(_quoted(x) + "[Title/Abstract]" for x in drugs)
    disease = _quoted(dictionary["name_en"]) + "[Title/Abstract]"
    clauses = [f"(({name_part}) AND {disease})", *(_quoted(x) + "[Secondary Source ID]" for x in ids)]
    return " OR ".join(clauses)
