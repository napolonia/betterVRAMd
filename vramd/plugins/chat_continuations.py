"""Short-lived, single-use server-side chat continuation state."""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from typing import Any


MAX_CONTINUATIONS = 128
MAX_CONTINUATION_BYTES = 1024 * 1024
CONTINUATION_TTL_SECONDS = 300.0


class ChatContinuationError(RuntimeError):
    """A chat continuation is unavailable, expired, or already claimed."""

    def __init__(self, message: str = "Chat continuation is unavailable.", *, code: str = "continuation_unavailable") -> None:
        super().__init__(message)
        self.code = code


class ChatContinuationStore:
    """Bounded in-memory store for trusted, non-persistent continuation snapshots.

    Handles are opaque bearer secrets. Only their SHA-256 digests are retained
    as lookup keys. A successful claim atomically consumes the entry.
    """

    def __init__(
        self,
        *,
        clock: Any = time.monotonic,
        max_entries: int = MAX_CONTINUATIONS,
        ttl_seconds: float = CONTINUATION_TTL_SECONDS,
        max_snapshot_bytes: int = MAX_CONTINUATION_BYTES,
    ) -> None:
        if not callable(clock):
            raise TypeError("clock must be callable.")
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError("max_entries must be a positive integer.")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")
        if isinstance(max_snapshot_bytes, bool) or not isinstance(max_snapshot_bytes, int) or max_snapshot_bytes < 1:
            raise ValueError("max_snapshot_bytes must be a positive integer.")
        self._clock = clock
        self._max_entries = max_entries
        self._ttl_seconds = float(ttl_seconds)
        self._max_snapshot_bytes = max_snapshot_bytes
        self._lock = threading.RLock()
        self._entries: dict[str, tuple[float, str, dict[str, Any]]] = {}

    @staticmethod
    def _digest(handle: str) -> str:
        return hashlib.sha256(handle.encode("ascii")).hexdigest()

    def _expire(self, now: float) -> None:
        expired = [
            key for key, (expires_at, _scope, _snapshot) in self._entries.items()
            if expires_at <= now
        ]
        for key in expired:
            self._entries.pop(key, None)

    def create(self, scope_id: str, snapshot: dict[str, Any]) -> str:
        if not isinstance(scope_id, str) or not scope_id or len(scope_id) > 128:
            raise ValueError("A valid continuation scope is required.")
        if not isinstance(snapshot, dict):
            raise ValueError("Continuation snapshot must be an object.")
        try:
            encoded = json.dumps(
                snapshot, ensure_ascii=False, allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
            raise ValueError("Continuation snapshot must contain bounded JSON data.") from exc
        if len(encoded) > self._max_snapshot_bytes:
            raise ValueError("Continuation snapshot exceeds the size limit.")
        # Round-trip isolates the store from later mutation by the caller and
        # rejects custom objects that could execute code during continuation.
        isolated = json.loads(encoded.decode("utf-8"))
        now = self._clock()
        with self._lock:
            self._expire(now)
            if len(self._entries) >= self._max_entries:
                raise ChatContinuationError(
                    "Too many pending chat continuations.", code="continuation_capacity"
                )
            handle = secrets.token_urlsafe(32)
            digest = self._digest(handle)
            while digest in self._entries:
                handle = secrets.token_urlsafe(32)
                digest = self._digest(handle)
            self._entries[digest] = (
                now + self._ttl_seconds, scope_id, isolated
            )
        return handle

    def claim(self, handle: str, scope_id: str) -> dict[str, Any]:
        if (
            not isinstance(handle, str) or not handle or len(handle) > 128
            or not isinstance(scope_id, str) or not scope_id
        ):
            raise ChatContinuationError()
        try:
            digest = self._digest(handle)
        except UnicodeEncodeError as exc:
            raise ChatContinuationError() from exc
        now = self._clock()
        with self._lock:
            self._expire(now)
            entry = self._entries.get(digest)
            if entry is None:
                raise ChatContinuationError()
            expires_at, stored_scope, snapshot = entry
            if stored_scope != scope_id:
                raise ChatContinuationError()
            # Consume while holding the lock: concurrent claims have one winner.
            self._entries.pop(digest, None)
        if expires_at <= now:
            raise ChatContinuationError()
        return snapshot

    def discard(self, handle: str) -> bool:
        if not isinstance(handle, str) or not handle:
            return False
        try:
            digest = self._digest(handle)
        except UnicodeEncodeError:
            return False
        with self._lock:
            return self._entries.pop(digest, None) is not None

    def expire(self) -> int:
        """Remove expired entries and return the number removed."""
        with self._lock:
            before = len(self._entries)
            self._expire(self._clock())
            return before - len(self._entries)

    def __len__(self) -> int:
        with self._lock:
            self._expire(self._clock())
            return len(self._entries)
