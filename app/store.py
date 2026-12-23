import threading
import time

# Cap relative expiries at 100 years in milliseconds to prevent float overflow
# when computing monotonic deadlines.
MAX_TTL_MS = 100 * 365 * 24 * 60 * 60 * 1000


class Store:
    """Thread-safe in-memory key-value store with optional monotonic expiries."""

    def __init__(self) -> None:
        # Maps each key to (value, expires_at), where expires_at is a monotonic
        # timestamp in seconds or None if the key has no expiry.
        self._data: dict[bytes, tuple[bytes, float | None]] = {}
        self._lock = threading.Lock()

    def set(self, key: bytes, value: bytes, ttl_ms: int | None = None) -> None:
        """
        Store `value` under `key`, replacing any existing value and expiry.

        Raises:
            ValueError: If `ttl_ms` is non-positive or exceeds MAX_TTL_MS.
        """
        if ttl_ms is None:
            expires_at = None
        else:
            if ttl_ms <= 0 or ttl_ms > MAX_TTL_MS:
                raise ValueError("TTL out of range")
            expires_at = time.monotonic() + ttl_ms / 1000.0

        with self._lock:
            self._data[key] = (value, expires_at)

    def get(self, key: bytes) -> bytes | None:
        """
        Return the value for `key`, or None if it is missing or expired.

        Expired keys are deleted lazily upon access.
        """
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None

            value, expires_at = entry
            if expires_at is not None and time.monotonic() >= expires_at:
                del self._data[key]
                return None

            return value
