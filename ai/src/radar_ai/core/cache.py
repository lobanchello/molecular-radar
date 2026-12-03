import hashlib
import time
from collections import OrderedDict


class ResponseCache:
    """Process-local LRU with a time-to-live; holds validated outputs only."""

    def __init__(self, size, ttl, clock=time.monotonic):
        self.size, self.ttl, self.clock = size, ttl, clock
        self.items = OrderedDict()

    @staticmethod
    def key(*parts):
        digest = hashlib.sha256()
        for part in parts:
            data = part.encode()
            # Length prefix keeps ("ab", "c") and ("a", "bc") apart.
            digest.update(len(data).to_bytes(8, "big") + data)
        return digest.hexdigest()

    def __len__(self):
        return len(self.items)

    def get(self, key):
        entry = self.items.get(key)
        if entry is None:
            return None
        if self.clock() - entry[0] >= self.ttl:
            del self.items[key]
            return None
        self.items.move_to_end(key)
        return entry[1]

    def put(self, key, value):
        self.items[key] = (self.clock(), value)
        self.items.move_to_end(key)
        while len(self.items) > self.size:
            self.items.popitem(last=False)

    def discard(self, key):
        self.items.pop(key, None)
