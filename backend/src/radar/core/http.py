"""Bounded HTTPS client; redirects and unregistered hosts are prohibited."""

import asyncio
import json
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary

import httpx

from radar.adapters.errors import RecordNotFound, SourceProtocolError, SourceUnavailable
from radar.adapters.rate_limiter import RateLimiter
from radar.core.exceptions.tasks import RateLimitError
from radar.queue.retry import parse_retry_after, retry_delay

_DEFAULT_RATES = {
    "clinicaltrials.gov": 2,
    "eutils.ncbi.nlm.nih.gov": 2,
    "api.fda.gov": 1,
    "dailymed.nlm.nih.gov": 1,
    "pubchem.ncbi.nlm.nih.gov": 2,
}
_SHARED = WeakKeyDictionary()


class SourceHTTP:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        rates=None,
        attempts=3,
        max_bytes=16_000_000,
        request_budget=250,
    ):
        self.client = client
        if attempts < 1 or max_bytes < 1 or request_budget < 1:
            raise ValueError("Invalid HTTP limits")
        self.attempts = attempts
        self.max_bytes = max_bytes
        self.remaining_requests = request_budget
        self.rates = rates or _DEFAULT_RATES
        self.shared = rates is None
        self.limiters = {host: RateLimiter(rate) for host, rate in self.rates.items()}
        self.semaphores = {host: asyncio.Semaphore(2) for host in self.rates}

    def _resources(self, host):
        if self.shared:
            # Share default pacing/concurrency across runs on the same worker loop.
            loop = asyncio.get_running_loop()
            by_host = _SHARED.setdefault(loop, {})
            if host not in by_host:
                by_host[host] = (RateLimiter(self.rates[host]), asyncio.Semaphore(2))
            return by_host[host]
        return self.limiters[host], self.semaphores[host]

    async def get(self, url, *, params=None):
        parsed = urlsplit(url)
        host = parsed.hostname
        if (
            parsed.scheme != "https"
            or host not in self.limiters
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
        ):
            raise SourceProtocolError("Source URL not allowlisted")
        limiter, semaphore = self._resources(host)
        for attempt in range(1, self.attempts + 1):
            try:
                async with semaphore:
                    await limiter.wait()
                    if self.remaining_requests <= 0:
                        raise SourceProtocolError("HTTP request budget exhausted")
                    self.remaining_requests -= 1
                    async with self.client.stream(
                        "GET", url, params=params, follow_redirects=False
                    ) as response:
                        code = response.status_code
                        if code == 429:
                            delay = parse_retry_after(
                                response.headers.get("Retry-After")
                            )
                            if delay is not None:
                                limiter.defer(delay)
                            raise RateLimitError(delay)
                        if code in {408, 425, 500, 502, 503, 504}:
                            raise SourceUnavailable("Temporary HTTP failure")
                        if code != 404 and not 200 <= code < 300:
                            raise SourceProtocolError("Unexpected HTTP status")
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > self.max_bytes:
                                raise SourceProtocolError(
                                    "Response size limit exceeded"
                                )
                        if code == 404:
                            confirmed = False
                            try:
                                error_body = json.loads(body)
                                if host == "api.fda.gov":
                                    error = error_body.get("error", {})
                                    confirmed = (
                                        error.get("code") == "NOT_FOUND"
                                        and "no matches"
                                        in error.get("message", "").lower()
                                    )
                                elif host == "pubchem.ncbi.nlm.nih.gov":
                                    confirmed = (
                                        error_body.get("Fault", {}).get("Code")
                                        == "PUGREST.NotFound"
                                    )
                            except (ValueError, TypeError, AttributeError):
                                pass
                            raise RecordNotFound(
                                "Record not found", confirmed_empty=confirmed
                            )
                        return bytes(body)
            except httpx.TransportError:
                error = SourceUnavailable("Transport failure")
            except (SourceUnavailable, RateLimitError) as exc:
                error = exc
            after = getattr(error, "retry_after", None)
            if attempt == self.attempts or (after is not None and after > 30):
                raise error from None
            await asyncio.sleep(retry_delay(attempt, 1, 30, after))
        raise AssertionError("unreachable")

    async def json(self, url, *, params=None):
        try:
            data = json.loads(await self.get(url, params=params))
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, UnicodeError):
            raise SourceProtocolError("Invalid JSON response") from None
