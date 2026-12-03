"""Follow only primary label/approval-letter links present in collected FDA API records."""
from datetime import date
from urllib.parse import urlsplit

from radar.pipeline.logic import canonical_text


def fda_document_urls(rows, names, as_of):
    terms = {canonical_text(n) for n in names if n}
    ranked = []
    for row in rows:
        host = urlsplit(getattr(row, "url", "") or "").hostname or ""
        raw = getattr(row, "raw_payload", None)
        if not (host == "fda.gov" or host.endswith(".fda.gov")) or not isinstance(raw, dict):
            continue
        products = raw.get("products") or []
        identities = {
            canonical_text(name)
            for product in products if isinstance(product, dict)
            for name in [product.get("brand_name"), *(
                a.get("name") for a in product.get("active_ingredients", []) if isinstance(a, dict)
            )] if isinstance(name, str)
        }
        if not identities & terms:
            continue
        for submission in raw.get("submissions") or []:
            if not isinstance(submission, dict) or submission.get("submission_status") != "AP":
                continue
            for doc in submission.get("application_docs") or []:
                if not isinstance(doc, dict):
                    continue
                kind = str(doc.get("type") or "").casefold()
                url = doc.get("url")
                if kind not in {"label", "letter", "approval letter"} or not isinstance(url, str):
                    continue
                try:
                    parsed = urlsplit(url)
                    day = date.fromisoformat(str(doc.get("date") or "")[:10])
                    if (parsed.scheme != "https" or parsed.hostname != "www.accessdata.fda.gov"
                            or parsed.username or parsed.password or parsed.port not in (None, 443)
                            or not parsed.path.lower().endswith(".pdf") or day > as_of):
                        continue
                except ValueError:
                    continue
                ranked.append((day, kind, url))
    # A recent label plus a recent approval letter, at most two bounded fetches.
    selected = []
    for kinds in ({"label"}, {"letter", "approval letter"}):
        for _, _, url in sorted(ranked, reverse=True):
            if any(item[2] == url and item[1] in kinds for item in ranked):
                if url not in selected:
                    selected.append(url)
                break
    return selected
