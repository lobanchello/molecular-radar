"""Browser search provides leads only. Fetch and store actual public documents."""

import asyncio
import hashlib
import ipaddress
import logging
import re
import socket
import sys
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from radar.db.models import Source, SourceRecord, SourceRun
from radar.core.exceptions.tasks import PermanentError, TemporaryError

from radar.adapters.schemas import RawSourceRecord
from radar.pipeline.collection_stage import _store

RUSSIA_SOURCE_KEYS = frozenset({"grls"})
BROWSER_DOMAIN_LIMIT = 6
BROWSER_ROUND_LIMIT = 18
log = logging.getLogger(__name__)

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
        "fips.ru",
        "rospatent.gov.ru",
        "eapo.org",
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


def regional_key(key):
    return key in RUSSIA_SOURCE_KEYS or (
        key.startswith("web:") and key.endswith((".ru", ".su", ".xn--p1ai", ":eapo.org", ".eapo.org"))
    )


def dynamic_url(url):
    """Untrusted search leads. Restrict URL syntax before resolving/pinning DNS."""
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) < 33 for c in url):
        return None
    try:
        p = urlsplit(url)
        host = (p.hostname or "").encode("idna").decode("ascii").lower()
        if (
            p.scheme != "https" or p.username or p.password or p.port not in (None, 443)
            or any(host == d or host.endswith("." + d) for d in ("patentscope.wipo.int", "espacenet.com", "trialsearch.who.int", "facebook.com", "scribd.com", "withpower.com", "trial.medpath.com"))
            or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
            or host.endswith((".local", ".internal", ".localhost", ".test", ".invalid", ".example", ".onion"))
            or len(host) > 253
            or any(len(part) > 63 or part.startswith("-") or part.endswith("-") for part in host.split("."))
            or any(name.casefold() in {"token", "access_token", "api_key", "key", "password", "signature", "sig", "auth", "session"} for name, _ in parse_qsl(p.query))
        ):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        return host, urlunsplit(("https", host, p.path or "/", p.query, ""))
    except (ValueError, UnicodeError):
        return None


def catalog_domain(host):
    return host.lower().removeprefix("www.")


def disabled_host(pairs, host):
    normalized = catalog_domain(host)
    return any(not pair[2] and (
        normalized in {catalog_domain(h) for h in HOSTS.get(key, ())}
        or (key.startswith("web:") and catalog_domain(key[4:]) == normalized)
    ) for key, pair in pairs.items())


async def register_source(attempt, pairs, host):
    """Catalog attempted fetches, retaining unknown publishers as unclassified."""
    normalized = catalog_domain(host)
    known = next((key for key, hosts in HOSTS.items() if normalized in {catalog_domain(h) for h in hosts}), None)
    name = "web:" + normalized
    async with attempt.transaction() as session:
        candidates = [name, "web:www." + normalized] + ([known] if known else [])
        existing = (await session.scalars(select(Source).where(Source.name.in_(candidates)))).all()
        if any(not source.enabled for source in existing):
            return None
        source = next((item for item in existing if item.name == known), None)
        source = source or next((item for item in existing if item.name == name), None)
        source = source or next((item for item in existing if item.name == "web:www." + normalized), None)
        if source is None:
            country = "RU" if host.endswith((".ru", ".su", ".xn--p1ai")) else "JP" if host.endswith(".jp") else "CN" if host.endswith(".cn") else None
            await session.execute(insert(Source).values(
                name=name, base_url="https://" + host, country=country,
                kind="other", access_method="web", enabled=True,
            ).on_conflict_do_nothing(index_elements=[Source.name]))
            source = await session.scalar(select(Source).where(Source.name == name))
        if not source or not source.enabled:
            return None
        now = datetime.now(UTC)
        await session.execute(insert(SourceRun).values(
            run_id=attempt.run.id, source_id=source.id, method="web",
            status="partial", started_at=now, finished_at=now,
            records_count=0, error="SOURCE_COVERAGE_INCOMPLETE",
            details={"queries": [], "collection_mode": "dynamic_web"},
        ).on_conflict_do_nothing(index_elements=[SourceRun.run_id, SourceRun.source_id]))
        sr = await session.scalar(select(SourceRun).where(
            SourceRun.run_id == attempt.run.id, SourceRun.source_id == source.id
        ))
        key = source.name
        pairs[key] = (sr.id, source.id, True, source.access_method)
        return key


async def record_failed_fetch(attempt, pairs, collected, host, key, reason, *, method="web"):
    if disabled_host(pairs, host):
        return
    if key is None or key not in pairs:
        key = await register_source(attempt, pairs, host)
    if not key:
        return
    srid, sid, _, _ = pairs[key]
    coverage = next((x for x in collected.coverage if x["source_id"] == str(sid)), None)
    if coverage is None:
        coverage = {"source_id": str(sid), "adapter_key": key, "method": method,
                    "raw_record_count": 0, "eligible_record_count": 0, "queries": []}
        collected.coverage.append(coverage)
    failures = dict(coverage.get("retrieval_failures", {}))
    failures[reason] = failures.get(reason, 0) + 1
    count = coverage.get("raw_record_count", 0)
    coverage.update(
        status="partial" if count else "unavailable",
        retrieval_failures=failures,
        warnings=list(dict.fromkeys([*coverage.get("warnings", []), "Targeted document retrieval failed: " + reason])),
    )
    coverage["methods_used"] = sorted(set(coverage.get("methods_used", [])) | {method, coverage.get("method", method)})
    if not any(x.get("source_id") == str(sid) for x in collected.errors):
        collected.errors.append({"source_id": str(sid), "code": "SOURCE_COVERAGE_INCOMPLETE",
                                 "message": "Targeted document retrieval failed: " + reason})
    await attempt.update_progress({"stage": "researching"}, srid, {
        "status": coverage["status"], "method": coverage["method"],
        "finished_at": datetime.now(UTC), "records_count": count,
        "error": "SOURCE_COVERAGE_INCOMPLETE",
        "details": {k: v for k, v in coverage.items() if k not in {"source_id", "status"}},
    })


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
        for _ in range(3):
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
                if response.status_code in {301, 302, 303, 307, 308}:
                    next_url = dynamic_url(urljoin(url, response.headers.get("location", "")))
                    if not next_url or next_url[0].removeprefix("www.") != host.removeprefix("www.") or next_url[1] == url:
                        raise ValueError("Unsafe document redirect")
                    url = next_url[1]
                    continue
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
            break
        else:
            raise ValueError("Document redirect limit")
    if "html" in content_type:
        parser = PageText()
        parser.feed(text)
        text = parser.text()
    return text.replace("\x00", "")[:120000], hashlib.sha256(data).hexdigest()


def api_identity(host, url):
    path = urlsplit(url).path
    if host == "pubmed.ncbi.nlm.nih.gov":
        match = re.fullmatch(r"/(\d+)/?", path)
        return ("pubmed", match[1]) if match else None
    if host in {"clinicaltrials.gov", "www.clinicaltrials.gov"}:
        match = re.fullmatch(r"/(?:study|api/v2/studies)/(NCT\d{8})/?", path, re.I)
        return ("clinicaltrials", match[1].upper()) if match else None
    return None


async def retrieve(attempt, pairs, collected, urls, *, registry=None):
    """Fetch public search leads with pinned TLS, bounded same-host redirects and no model-authored evidence."""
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
        leads = list(dict.fromkeys(u for u in urls if isinstance(u, str)))[:10]
        semaphore = asyncio.Semaphore(4)
        host_locks = {}

        async def prefetch(host, url):
            async with host_locks.setdefault(host, asyncio.Lock()), semaphore:
                try:
                    return await read_document(http, url)
                except (httpx.HTTPError, ValueError, UnicodeError, LookupError, TimeoutError, OSError) as exc:
                    return exc

        pending = {}
        for lead in leads:
            parsed = dynamic_url(lead)
            if not parsed:
                continue
            host, url = parsed
            if api_identity(host, url) and registry is not None:
                continue
            if url in collected.browser_cache or any(url in c.get("browser_urls", {}) for c in collected.coverage):
                continue
            if disabled_host(pairs, host):
                continue
            pending[url] = host
        fetched = dict(zip(pending, await asyncio.gather(*(prefetch(host, url) for url, host in pending.items()))))
        for url in leads:
            parsed = dynamic_url(url)
            if not parsed:
                continue
            host, url = parsed
            identity = api_identity(host, url)
            cache_key = ":".join(identity) if identity else url
            if cache_key in collected.browser_cache:
                records.extend(collected.browser_cache[cache_key])
                continue
            # Reuse fetched versions within this run (never query unrelated/private records).
            cached = next((c.get("browser_urls", {}).get(url) for c in collected.coverage
                           if url in c.get("browser_urls", {})), None)
            if cached:
                records.extend(cached)
                continue
            approved = approved_url(url, pairs)
            key = approved[0] if approved else None
            # Do not bypass an explicitly disabled catalog entry.
            if disabled_host(pairs, host):
                continue
            try:
                if identity and registry is not None:
                    key, external_id = identity
                    if key not in pairs or not pairs[key][2]:
                        continue
                    async with attempt.transaction() as session:
                        existing = (await session.scalars(select(SourceRecord.id).where(
                            SourceRecord.id.in_(collected.eligible_record_ids),
                            SourceRecord.source_id == pairs[key][1],
                            SourceRecord.external_id == external_id,
                        ))).all()
                    if existing:
                        ids = sorted(map(str, existing))
                        collected.browser_cache[cache_key] = ids
                        records.extend(ids)
                        continue
                    raw = await registry.get(key).fetch(external_id)
                    text, original_hash = raw.content, None
                else:
                    item = fetched.get(url)
                    if isinstance(item, Exception):
                        raise item
                    text, original_hash = item if item is not None else await read_document(http, url)
                if len(text.strip()) < 100:
                    notes.append(f"{host}: no readable primary text")
                    await record_failed_fetch(attempt, pairs, collected, host, key, "NoReadableText", method="api" if identity else "web")
                    collected.browser_cache[cache_key] = []
                    continue
                if key is None:
                    key = await register_source(attempt, pairs, host)
                if key is None:
                    continue
                srid, sid, _, method = pairs[key]
                if original_hash is not None:
                    raw = RawSourceRecord(
                        source_key=key if len(key) <= 80 else "dynamic_web",
                        external_id="web:" + hashlib.sha256(url.encode()).hexdigest(),
                        url=url,
                        content=text,
                        publisher=host,
                        raw_payload={
                            "collection_mode": "browser_verified_fetch",
                            "publisher_unverified": key.startswith("web:"),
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
                PermanentError,
                TemporaryError,
            ) as exc:
                log.info("document_retrieval_failed host=%s reason=%s", host, type(exc).__name__)
                notes.append(f"{host}: document retrieval failed")
                await record_failed_fetch(attempt, pairs, collected, host, key, type(exc).__name__, method="api" if identity else "web")
                collected.browser_cache[cache_key] = []
                continue
            new_records = set(page.record_ids) - collected.all_record_ids
            new_eligible = set(page.eligible_ids) - collected.eligible_record_ids
            collected.all_record_ids.update(page.record_ids)
            collected.eligible_record_ids.update(page.eligible_ids)
            records.extend(str(r) for r in page.eligible_ids)
            collected.browser_cache[cache_key] = sorted(map(str, page.eligible_ids))
            if not page.eligible_ids:
                await record_failed_fetch(attempt, pairs, collected, host, key, "NoEligibleRecord", method="api" if identity else "web")
                continue
            coverage = next(
                (x for x in collected.coverage if x["source_id"] == str(sid)), None
            )
            actual_method = "api" if identity and registry is not None else "web"
            if coverage is None:
                coverage = {"source_id": str(sid), "adapter_key": key, "method": actual_method}
                collected.coverage.append(coverage)
            coverage["methods_used"] = sorted(set(coverage.get("methods_used", [])) | {actual_method, coverage.get("method", actual_method)})
            if not coverage.get("raw_record_count") or coverage.get("method") != "api":
                coverage["method"] = actual_method
            coverage["browser_urls"] = {**coverage.get("browser_urls", {}), url: sorted(map(str, page.eligible_ids))}
            ids = set(coverage.get("browser_record_ids", []))
            ids.update(map(str, page.eligible_ids))
            if "primary_collection" not in coverage:
                coverage["primary_collection"] = {
                    "status": coverage.get("status", "unavailable"),
                    "warnings": coverage.get("warnings", []),
                }
            warning = (
                "Targeted document retrieval; publication date and source authority require verification"
            )
            status = (
                "completed"
                if coverage["primary_collection"]["status"] == "completed" and not coverage.get("retrieval_failures")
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
                warnings=list(dict.fromkeys([*coverage.get("warnings", []), warning])),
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
                    key + ": targeted documents found; coverage incomplete"
                )
                collected.errors.append(
                    {"source_id": str(sid), "code": error, "message": warning}
                )
            await attempt.update_progress(
                {"stage": "researching"},
                srid,
                {
                    "status": status,
                    "method": coverage["method"],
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
