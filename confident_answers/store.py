"""Bounded, process-local retry state owned by one client."""
from collections import OrderedDict
from copy import deepcopy
from secrets import token_urlsafe
from threading import Lock
from time import monotonic


class ContinuationCapacityError(RuntimeError):
    pass


class ContinuationStore:
    def __init__(self, *, capacity: int = 32, ttl_seconds: float = 900, owner_capacity: int | None = None):
        if capacity < 1 or ttl_seconds <= 0 or (owner_capacity is not None and owner_capacity < 1):
            raise ValueError("Continuation capacity and TTL must be positive")
        self.capacity = capacity
        self.ttl_seconds = ttl_seconds
        self.owner_capacity = owner_capacity
        self._items = OrderedDict()
        self._lock = Lock()

    def _prune(self):
        cutoff = monotonic() - self.ttl_seconds
        while self._items and next(iter(self._items.values()))[0] <= cutoff:
            self._items.popitem(last=False)

    def save(self, state, *, owner=None):
        with self._lock:
            self._prune()
            if self.owner_capacity is None:
                while len(self._items) >= self.capacity:
                    self._items.popitem(last=False)
            else:
                if owner is None:
                    raise ValueError("An owner is required for this continuation store")
                owned = [token for token, (_, _, saved_owner) in self._items.items() if saved_owner == owner]
                if len(owned) >= self.owner_capacity:
                    del self._items[owned[0]]
                if len(self._items) >= self.capacity:
                    raise ContinuationCapacityError("The service cannot retain another pending run. Check provider usage before starting a new run.")
            token = token_urlsafe(32)
            self._items[token] = (monotonic(), deepcopy(state), owner)
            return token

    def load(self, token, mode, *, consume, owner=None):
        from .run import ContinuationError
        with self._lock:
            self._prune()
            saved = self._items.get(token)
            if saved is None or saved[1].mode != mode or saved[2] != owner:
                raise ContinuationError("This run continuation expired or is no longer available. Start a new run.")
            return self._items.pop(token)[1] if consume else saved[1]

    def discard_owner(self, owner):
        with self._lock:
            for token, (_, _, saved_owner) in list(self._items.items()):
                if saved_owner == owner:
                    del self._items[token]

    def prune(self):
        with self._lock:
            self._prune()

    def clear(self):
        with self._lock:
            self._items.clear()
