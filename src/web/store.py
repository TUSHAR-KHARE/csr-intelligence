"""Disposable bounded cache. Reclamation never defines a user session lifetime."""
from collections import OrderedDict
from dataclasses import dataclass
import secrets
import threading
import time


@dataclass(frozen=True)
class Entry:
    owner: str
    engine: object
    size: int
    created: float


class AnalysisCache:
    def __init__(self, max_entries=4, max_bytes=32*1024*1024, residency=300, clock=time.monotonic):
        self.entries = OrderedDict()
        self.max_entries, self.max_bytes, self.residency = max_entries, max_bytes, residency
        self.clock = clock
        self.lock = threading.RLock()

    def sweep(self):
        with self.lock:
            for key, entry in list(self.entries.items()):
                if self.clock() - entry.created >= self.residency:
                    del self.entries[key]

    def put(self, owner, engine, size, *, handle=None):
        with self.lock:
            self.sweep()
            if size > self.max_bytes:
                raise ValueError('result_size')
            key = secrets.token_urlsafe(32) if handle is None else handle
            if (not isinstance(key, str) or len(key) != 43
                    or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_' for c in key)
                    or key in self.entries):
                raise ValueError('invalid_handle')
            # One current slot per tab, no versions or report history.
            for k, e in list(self.entries.items()):
                if e.owner == owner:
                    del self.entries[k]
            while self.entries and (len(self.entries) >= self.max_entries or
                                    sum(e.size for e in self.entries.values()) + size > self.max_bytes):
                self.entries.popitem(last=False)
            self.entries[key] = Entry(owner, engine, size, self.clock())
            return key

    def get(self, owner, key):
        with self.lock:
            self.sweep()
            entry = self.entries.get(key)
            if entry is None or not secrets.compare_digest(entry.owner, owner):
                return None
            self.entries.move_to_end(key)
            return entry  # Strong request reference pins it even if cache residency ends.

    def remove(self, owner, key):
        with self.lock:
            entry = self.entries.get(key)
            if entry is not None and secrets.compare_digest(entry.owner, owner):
                del self.entries[key]
