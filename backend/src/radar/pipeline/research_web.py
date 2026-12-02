"""Browser search provides leads only. Fetch and store actual public documents."""

import asyncio
import hashlib
import ipaddress
import socket
import sys
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit

import httpx

from radar.adapters.schemas import RawSourceRecord
from radar.pipeline.collection_stage import _store

RUSSIA_SOURCE_KEYS = frozenset({"grls"})
BROWSER_DOMAIN_LIMIT = 6
BROWSER_ROUND_LIMIT = 2

HOSTS = {
    "clinicaltrials": ("clinicaltrials.gov",),
    "pubmed": ("pubmed.ncbi.nlm.nih.gov",),
    "jrct": ("jrct.mhlw.go.jp", "jrct.niph.go.jp"),
    "pmda": ("www.pmda.go.jp", "pmda.go.jp"),
    "mhlw": ("www.mhlw.go.jp", "mhlw.go.jp"),
    "cde": ("www.chinadrugtrials.org.cn", "chinadrugtrials.org.cn", "www.cde.org.cn"),
    "nmpa": ("www.nmpa.gov.cn", "nmpa.gov.cn"),
    "chictr": ("www.chictr.org.cn", "chictr.org.cn"),
    "grls": ("grls.rosminzdrav.ru",),
    "patents": (
        "patentscope.wipo.int",
        "worldwide.espacenet.com",
        "patents.google.com",
    ),
    "fda_labels": ("www.accessdata.fda.gov", "www.fda.gov"),
    "fda": ("www.accessdata.fda.gov", "www.fda.gov"),
    "pmc": ("pmc.ncbi.nlm.nih.gov",),
    "company_visen": ("www.visenpharma.com", "visenpharma.com"),
    "company_astrazeneca": ("www.astrazeneca.com", "astrazeneca.com"),
}


def domains_for(pairs):
    return list(
        dict.fromkeys(
            hosts[0] for key, hosts in HOSTS.items() if key in pairs and pairs[key][2]
        )
    )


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
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        script,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(bytes(data)), timeout=12)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        raise ValueError("PDF extraction failed")
    return out.decode("utf-8")


async def pinned_url(url):
    """Use the checked IP as the connect target and the approved name for TLS."""
    parsed = httpx.URL(url)
    addresses = await asyncio.get_running_loop().getaddrinfo(
        parsed.host, 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    ips = {ipaddress.ip_address(item[4][0]) for item in addresses}
    if not ips or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips
    ):
        raise ValueError("Non-public address resolved")
    ip = min(ips, key=lambda value: (value.version, int(value)))
    return parsed.copy_with(host=str(ip)), parsed.host


async def read_document(http, url):
    async with asyncio.timeout(20):
        target, host = await pinned_url(url)
        async with http.stream(
            "GET",
            target,
            headers={
                "Host": host,
                "User-Agent": "MolecularRadar/1.0",
                "Accept-Encoding": "identity",
            },
            extensions={"sni_hostname": host},
        ) as response:
            if response.status_code != 200:
                raise ValueError(f"Document HTTP {response.status_code}")
            encoding = response.headers.get("content-encoding", "identity").lower()
            if encoding != "identity":
                raise ValueError("Compressed document unsupported")
            content_type = (
                response.headers.get("content-type", "").split(";")[0].strip().lower()
            )
            if content_type not in {
                "text/html",
                "text/plain",
                "application/xhtml+xml",
                "application/pdf",
            }:
                raise ValueError("Document format unsupported")
            data = bytearray()
            async for chunk in response.aiter_raw():
                if len(data) + len(chunk) > 2_000_000:
                    raise ValueError("Document size limit reached")
                data.extend(chunk)
            text = (
                await pdf_text(data)
                if content_type == "application/pdf"
                else data.decode(response.encoding or "utf-8", errors="replace")
            )
    if "html" in content_type:
        parser = PageText()
        parser.feed(text)
        text = parser.text()
    return text, hashlib.sha256(data).hexdigest()


async def retrieve(attempt, pairs, collected, urls):
    """No redirects, private addresses, arbitrary hosts, or model-authored evidence."""
    records = []
    notes = []
    if attempt.run.as_of != datetime.now(UTC).date() or attempt.run.snapshot_id:
        return records, [
            "Live browser evidence denied for historical/replayed snapshot"
        ]
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(15, connect=5),
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as http:
        for url in list(dict.fromkeys(u for u in urls if isinstance(u, str)))[:6]:
            approved = approved_url(url, pairs)
            if not approved:
                continue
            key, url = approved
            srid, sid, _, method = pairs[key]
            try:
                text, original_hash = await read_document(http, url)
                if len(text.strip()) < 100:
                    notes.append(f"{key}: no readable primary text")
                    continue
                raw = RawSourceRecord(
                    source_key=key,
                    external_id="web:" + hashlib.sha256(url.encode()).hexdigest(),
                    url=url,
                    content=text,
                    publisher=key,
                    raw_payload={
                        "collection_mode": "browser_verified_fetch",
                        "publication_date": "unknown",
                        "original_sha256": original_hash,
                    },
                    date_precision={"published_at": "unknown"},
                )
                page = await _store(attempt, sid, (raw,))
            except (
                httpx.HTTPError,
                ValueError,
                UnicodeError,
                LookupError,
                TimeoutError,
                OSError,
            ):
                notes.append(f"{key}: browser document retrieval failed")
                continue
            new_records = set(page.record_ids) - collected.all_record_ids
            new_eligible = set(page.eligible_ids) - collected.eligible_record_ids
            collected.all_record_ids.update(page.record_ids)
            collected.eligible_record_ids.update(page.eligible_ids)
            records.extend(str(r) for r in page.eligible_ids)
            if not page.eligible_ids:
                continue
            coverage = next(
                (x for x in collected.coverage if x["source_id"] == str(sid)), None
            )
            if coverage is None:
                coverage = {"source_id": str(sid), "adapter_key": key, "method": method}
                collected.coverage.append(coverage)
            ids = set(coverage.get("browser_record_ids", []))
            ids.update(map(str, page.eligible_ids))
            if "primary_collection" not in coverage:
                coverage["primary_collection"] = {
                    "status": coverage.get("status", "unavailable"),
                    "warnings": coverage.get("warnings", []),
                }
            warning = (
                "Targeted official document retrieval; publication date not established"
            )
            status = (
                "completed"
                if coverage["primary_collection"]["status"] == "completed"
                else "partial"
            )
            queries = [
                q
                for q in coverage.get("queries", [])
                if q.get("query") != "official document retrieval"
            ]
            queries.append(
                {
                    "query": "official document retrieval",
                    "status": "found",
                    "records_count": len(ids),
                    "checked_at": datetime.now(UTC).isoformat(),
                }
            )
            coverage.update(
                status=status,
                browser_record_ids=sorted(ids),
                collection_mode="browser_verified_fetch",
                warnings=[warning],
                queries=queries,
                raw_record_count=coverage.get("raw_record_count", 0) + len(new_records),
                eligible_record_count=coverage.get("eligible_record_count", 0)
                + len(new_eligible),
            )
            collected.limitations = [
                x for x in collected.limitations if not x.startswith(key + ":")
            ]
            collected.errors = [
                x for x in collected.errors if x.get("source_id") != str(sid)
            ]
            error = None if status == "completed" else "SOURCE_COVERAGE_INCOMPLETE"
            if error:
                collected.limitations.append(
                    key + ": targeted official documents found; coverage incomplete"
                )
                collected.errors.append(
                    {"source_id": str(sid), "code": error, "message": warning}
                )
            await attempt.update_progress(
                {"stage": "researching"},
                srid,
                {
                    "status": status,
                    "finished_at": datetime.now(UTC),
                    "records_count": coverage["raw_record_count"],
                    "error": error,
                    "details": {
                        k: v
                        for k, v in coverage.items()
                        if k not in {"source_id", "status"}
                    },
                },
            )
    return list(dict.fromkeys(records)), notes
