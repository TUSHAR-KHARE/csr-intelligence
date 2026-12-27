"""Bounded private stream accounting; no uploaded object deserialization."""
import threading


class ByteBudget:
    def __init__(self, limit):
        self.limit = limit
        self.used = 0
        self.peak = 0
        self.lock = threading.Lock()

    def reserve(self, size):
        with self.lock:
            if self.used + size > self.limit:
                raise RuntimeError('intake_busy')
            self.used += size
            self.peak = max(self.peak, self.used)

    def release(self, size):
        with self.lock:
            self.used -= size


class LimitedStream:
    def __init__(self, raw, limit, budget=None, overflow=ValueError):
        self.raw, self.limit, self.budget, self.overflow = raw, limit, budget, overflow
        self.size = 0
        self.closed = False

    def write(self, data):
        size = max(self.size, self.raw.tell() + len(data))
        if size > self.limit:
            raise self.overflow('stream_size')
        delta = size - self.size
        if self.budget:
            self.budget.reserve(delta)
        # Account conservatively even if a partial filesystem write fails.
        self.size = size
        written = self.raw.write(data)
        if written != len(data):
            raise OSError('incomplete_write')
        return written

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.raw.close()
            finally:
                if self.budget:
                    self.budget.release(self.size)

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
