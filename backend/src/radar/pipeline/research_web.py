"""Browser search provides leads only. Fetch and store actual public documents."""
import asyncio
import hashlib
import sys
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import httpx

from radar.adapters.schemas import RawSourceRecord
from radar.pipeline.collection_stage import _store

HOSTS = {
    "jrct": ("jrct.mhlw.go.jp", "jrct.niph.go.jp"),
    "pmda": ("www.pmda.go.jp", "pmda.go.jp"),
    "mhlw": ("www.mhlw.go.jp", "mhlw.go.jp"),
    "cde": ("www.chinadrugtrials.org.cn", "chinadrugtrials.org.cn", "www.cde.org.cn"),
    "nmpa": ("www.nmpa.gov.cn", "nmpa.gov.cn"),
    "chictr": ("www.chictr.org.cn", "chictr.org.cn"),
    "grls": ("grls.rosminzdrav.ru",),
    "patents": ("patentscope.wipo.int", "worldwide.espacenet.com", "patents.google.com"),
    "fda_labels": ("www.accessdata.fda.gov", "www.fda.gov"),
    "pmc": ("pmc.ncbi.nlm.nih.gov",),
    "company_visen": ("www.visenpharma.com", "visenpharma.com"),
    "company_astrazeneca": ("www.astrazeneca.com", "astrazeneca.com"),
}


def domains_for(pairs):
    return [hosts[0] for key, hosts in HOSTS.items() if key in pairs and pairs[key][2]]


def approved_url(url, pairs):
    if not isinstance(url, str) or len(url) > 2048:
        return None
    try:
        p = urlsplit(url)
        if p.scheme != "https" or p.username or p.password or p.port not in (None, 443):
            return None
        for key, hosts in HOSTS.items():
            if key in pairs and pairs[key][2] and p.hostname in hosts:
                return key, urlunsplit((p.scheme, p.netloc, p.path or "/", p.query, ""))
    except (ValueError, TypeError):
        pass
    return None


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []
        self.skip = {"script", "style", "noscript", "svg", "template"}

    def handle_starttag(self, tag, attrs):
        if tag in self.skip:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in self.skip and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

    def text(self):
        return "\n".join(self.parts)


async def pdf_text(data):
    # Isolate parsing of untrusted PDFs; bounded pages, address space, output and runtime.
    script = """
import io, sys, resource
resource.setrlimit(resource.RLIMIT_AS, (512*1024*1024, 512*1024*1024))
resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
from pypdf import PdfReader
reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()))
parts = []
for i in range(min(len(reader.pages), 12)):
    parts.append(reader.pages[i].extract_text() or '')
sys.stdout.buffer.write(('\\n'.join(parts))[:120000].encode('utf-8'))
"""
    proc = await asyncio.create_subprocess_exec(sys.executable, "-c", script,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(bytes(data)), timeout=12)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        raise ValueError("PDF extraction failed")
    return out.decode("utf-8")


async def retrieve(attempt, pairs, collected, urls):
    """No redirects, private addresses, arbitrary hosts, or model-authored evidence."""
    records = []
    notes = []
    if attempt.run.as_of != datetime.now(UTC).date() or attempt.run.snapshot_id:
        return records, ["Live browser evidence denied for historical/replayed snapshot"]
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5),
                                 trust_env=False, follow_redirects=False) as http:
        for url in list(dict.fromkeys(u for u in urls if isinstance(u, str)))[:6]:
            approved = approved_url(url, pairs)
            if not approved:
                continue
            key, url = approved
            srid, sid, _, method = pairs[key]
            try:
                async with http.stream("GET", url, headers={"User-Agent": "MolecularRadar/1.0"}) as response:
                    if response.status_code != 200:
                        notes.append(f"{key}: browser document HTTP {response.status_code}")
                        continue
                    content_type = response.headers.get("content-type", "").lower()
                    if not any(t in content_type for t in ("text/html", "text/plain", "application/xhtml+xml", "application/pdf")):
                        notes.append(f"{key}: browser document format unsupported")
                        continue
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > 2_000_000:
                            break
                    if len(data) > 2_000_000:
                        notes.append(f"{key}: browser document size limit reached")
                        continue
                    text = await pdf_text(data) if "application/pdf" in content_type else data.decode(response.encoding or "utf-8", errors="replace")
                if "html" in content_type:
                    parser = PageText()
                    parser.feed(text)
                    text = parser.text()
                if len(text.strip()) < 100:
                    notes.append(f"{key}: no readable primary text")
                    continue
                raw = RawSourceRecord(source_key=key,
                    external_id="web:" + hashlib.sha256(url.encode()).hexdigest(),
                    url=url, content=text, publisher=key,
                    raw_payload={"collection_mode": "browser_verified_fetch",
                                 "publication_date": "unknown"},
                    date_precision={"published_at": "unknown"})
                page = await _store(attempt, sid, (raw,))
            except (httpx.HTTPError, ValueError, UnicodeError, LookupError, TimeoutError, OSError):
                notes.append(f"{key}: browser document retrieval failed")
                continue
            collected.all_record_ids.update(page.record_ids)
            collected.eligible_record_ids.update(page.eligible_ids)
            records.extend(str(r) for r in page.eligible_ids)
            if not page.eligible_ids:
                continue
            coverage = next((x for x in collected.coverage if x["source_id"] == str(sid)), None)
            if coverage is None:
                coverage = {"source_id": str(sid), "adapter_key": key, "method": method}
                collected.coverage.append(coverage)
            ids = set(coverage.get("browser_record_ids", []))
            ids.update(map(str, page.eligible_ids))
            coverage.update(status="partial", browser_record_ids=sorted(ids),
                            collection_mode="browser_verified_fetch")
            warnings = ["Targeted browser search; coverage not exhaustive; document publication date not established"]
            coverage["warnings"] = warnings
            collected.limitations = [x for x in collected.limitations if not x.startswith(key + ":")]
            collected.limitations.append(key + ": targeted browser evidence only; coverage incomplete")
            collected.errors = [x for x in collected.errors if x.get("source_id") != str(sid)]
            collected.errors.append({"source_id": str(sid), "code": "SOURCE_COVERAGE_INCOMPLETE",
                                     "message": warnings[0]})
            await attempt.update_progress({"stage": "researching"}, srid,
                {"status": "partial", "finished_at": datetime.now(UTC),
                 "records_count": max(len(ids), coverage.get("raw_record_count", 0)),
                 "error": "SOURCE_COVERAGE_INCOMPLETE",
                 "details": {k:v for k,v in coverage.items() if k not in {"source_id", "status"}}})
    return list(dict.fromkeys(records)), notes
