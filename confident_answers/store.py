"""Bounded, process-local retry state owned by one client."""
from collections import OrderedDict
from copy import deepcopy
from secrets import token_urlsafe
from threading import Lock
from time import monotonic


class ContinuationStore:
    def __init__(self, *, capacity: int = 32, ttl_seconds: float = 900):
        if capacity < 1 or ttl_seconds <= 0:
            raise ValueError("Continuation capacity and TTL must be positive")
        self.capacity = capacity
        self.ttl_seconds = ttl_seconds
        self._items = OrderedDict()
        self._lock = Lock()

    def _prune(self):
        cutoff = monotonic() - self.ttl_seconds
        while self._items and next(iter(self._items.values()))[0] <= cutoff:
            self._items.popitem(last=False)

    def save(self, state):
        with self._lock:
            self._prune()
            while len(self._items) >= self.capacity:
                self._items.popitem(last=False)
            token = token_urlsafe(32)
            self._items[token] = (monotonic(), deepcopy(state))
            return token

    def load(self, token, mode, *, consume):
        from .run import ContinuationError
        with self._lock:
            self._prune()
            saved = self._items.get(token)
            if saved is None or saved[1].mode != mode:
                raise ContinuationError("This run continuation expired or is no longer available. Start a new run.")
            return self._items.pop(token)[1] if consume else saved[1]

    def clear(self):
        with self._lock:
            self._items.clear()
