"""Per-worker pacing, shared by every adapter of this worker instance."""

import asyncio
import time


class RateLimiter:
    def __init__(self, requests_per_second: float):
        if requests_per_second <= 0:
            raise ValueError("Positive request rate required")
        self.interval = 1 / requests_per_second
        self.lock = asyncio.Lock()
        self.next_at = 0.0

    async def wait(self):
        async with self.lock:
            while (delay := self.next_at - time.monotonic()) > 0:
                await asyncio.sleep(delay)
            self.next_at = time.monotonic() + self.interval

    def defer(self, seconds: float):
        self.next_at = max(self.next_at, time.monotonic() + seconds)
