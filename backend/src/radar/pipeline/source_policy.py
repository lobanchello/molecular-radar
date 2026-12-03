"""Controlled source policy, versioned alongside pipeline rules."""
SOURCE_POLICY_VERSION = "regional-v2"
REGIONAL_DOMAINS = {
    "US": ("clinicaltrials.gov", "fda.gov", "dailymed.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "pubchem.ncbi.nlm.nih.gov", "sec.gov"),
    "JP": ("jrct.mhlw.go.jp", "jrct.niph.go.jp", "rctportal.niph.go.jp", "pmda.go.jp", "mhlw.go.jp", "umin.ac.jp", "jstage.jst.go.jp", "j-platpat.inpit.go.jp"),
    "CN": ("cde.org.cn", "chinadrugtrials.org.cn", "nmpa.gov.cn", "chictr.org.cn", "cnki.net", "cnipa.gov.cn"),
    "RU": ("grls.rosminzdrav.ru", "cr.minzdrav.gov.ru", "rosstat.gov.ru", "zakupki.gov.ru", "fips.ru", "rospatent.gov.ru", "eapo.org"),
}
DISCOVERY_DOMAINS = {
    "US": ("clinicaltrials.gov", "fda.gov", "pubmed.ncbi.nlm.nih.gov"),
    "JP": REGIONAL_DOMAINS["JP"][:6],
    "CN": REGIONAL_DOMAINS["CN"][:4],
}
LANGUAGES = {"US": "en", "JP": "ja", "CN": "zh", "RU": "ru"}
TASKS = {
    "US": "FDA approval prescribing information dosage package label clinical trial results",
    "JP": "治験 臨床試験 新薬 承認 PMDA",
    "CN": "临床试验 新药 注册 审批 CDE NMPA",
    "RU": "регистрация клинические рекомендации пациенты закупки цена патенты производство",
}


def regional_terms(dictionary, region):
    lang = LANGUAGES[region]
    values = [a["name"] for a in dictionary.get("aliases", []) if a.get("language") == lang and a.get("name")]
    if region == "RU":
        values.insert(0, dictionary.get("name", ""))
    if region == "US" or not values:
        values.insert(0, dictionary.get("name_en", ""))
    return " ".join(dict.fromkeys(v for v in values if v))[:150]


def regional_task(dictionary, region, candidate=None):
    task = TASKS[region]
    if candidate and region == "RU":
        task = "регистрация инструкция дозировка упаковка цена закупки лекарственные препараты"
    return " ".join(v for v in (str(candidate or "")[:100], regional_terms(dictionary, region), task) if v)[:350]


GAP_TASKS = {
    "global_clinical": "published outcome measures, comparative results and adverse events by arm",
    "global_regulatory": "official regulator decision, approved indications, product label and marketed strengths",
    "russia_access": "ГРЛС решение о регистрации инструкция и показания для конкретного препарата",
    "russia_market": "цена упаковки, контракт ЕИС, объём закупки и дозировка конкретного препарата",
    "global_legal": "patent application publication number legal status and manufacturing disclosures",
    "russia_legal": "ФИПС Роспатент номер публикации и правовой статус патента конкретного вещества",
}


def gap_task(dictionary, job, label, region=None):
    terms = [job["name"], *job.get("aliases", [])[:2]]
    if label == "global_clinical":
        terms.extend(job.get("study_identifiers", [])[:2])
    disease = regional_terms(dictionary, region or ("RU" if label.startswith("russia_") else "US"))
    return " ".join([*terms, disease, GAP_TASKS[label]])[:480]


def gap_domains(countries, russian=False):
    if russian:
        return list(dict.fromkeys((*REGIONAL_DOMAINS["RU"], "minzdrav.gov.ru", "endocrincentr.ru", "endojournals.ru")))
    # International scientific databases are not equivalent to US jurisdiction.
    international = ("clinicaltrials.gov", "pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov")
    return list(dict.fromkeys((*international, *(d for c in countries for d in REGIONAL_DOMAINS.get(c, ())))))[:20]


def domain_matches(host, domain):
    return host == domain or host.endswith("." + domain)
