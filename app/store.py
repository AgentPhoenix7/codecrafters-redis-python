import threading
import time
from typing import overload

# Cap relative expiries at 100 years in milliseconds to prevent float overflow
# when computing monotonic deadlines.
MAX_TTL_MS = 100 * 365 * 24 * 60 * 60 * 1000


class WrongTypeError(Exception):
    """Raised when an operation targets a key holding an incompatible value type."""

    def __init__(self) -> None:
        super().__init__("WRONGTYPE Operation against a key holding the wrong kind of value")


class Store:
    """Thread-safe in-memory key-value store with optional monotonic expiries."""

    def __init__(self) -> None:
        # Maps each key to (value, expires_at), where value is bytes (string)
        # or list[bytes] (list), and expires_at is a monotonic timestamp in
        # seconds or None if the key has no expiry.
        self._data: dict[bytes, tuple[bytes | list[bytes], float | None]] = {}
        self._lock = threading.Lock()

    def _get_live_entry(self, key: bytes) -> tuple[bytes | list[bytes], float | None] | None:
        """Return the entry for `key`, deleting it first if it has expired."""
        entry = self._data.get(key)
        if entry is None:
            return None

        _, expires_at = entry
        if expires_at is not None and time.monotonic() >= expires_at:
            del self._data[key]
            return None

        return entry

    def _get_live_list(self, key: bytes) -> list[bytes] | None:
        """
        Return the live list stored at `key`, or None if missing or expired.

        Caller must hold `self._lock`.

        Raises:
            WrongTypeError: If `key` exists and does not hold a list.
        """
        entry = self._get_live_entry(key)
        if entry is None:
            return None

        existing, _ = entry
        if not isinstance(existing, list):
            raise WrongTypeError()

        return existing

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
        Return the string value for `key`, or None if it is missing or expired.

        Raises:
            WrongTypeError: If `key` holds a non-string value (e.g., a list).
        """
        with self._lock:
            entry = self._get_live_entry(key)
            if entry is None:
                return None

            value, _ = entry
            if not isinstance(value, bytes):
                raise WrongTypeError()

            return value

    def rpush(self, key: bytes, value: bytes, *values: bytes) -> int:
        """
        Append one or more elements to the list at `key`, creating it if absent.

        Returns:
            The length of the list after the push operation.

        Raises:
            WrongTypeError: If `key` exists and does not hold a list.
        """
        with self._lock:
            existing = self._get_live_list(key)
            if existing is None:
                items = [value, *values]
                self._data[key] = (items, None)
                return len(items)

            existing.append(value)
            existing.extend(values)
            return len(existing)

    def lpush(self, key: bytes, value: bytes, *values: bytes) -> int:
        """
        Prepend one or more elements to the list at `key`, creating it if absent.

        Elements are pushed left-to-right, so `lpush(key, a, b, c)` places `c` at
        the front before `b`, then `a`, ahead of any existing elements.

        Returns:
            The length of the list after the push operation.

        Raises:
            WrongTypeError: If `key` exists and does not hold a list.
        """
        prepended = [value, *values]
        prepended.reverse()

        with self._lock:
            existing = self._get_live_list(key)
            if existing is None:
                self._data[key] = (prepended, None)
                return len(prepended)

            existing[:0] = prepended
            return len(existing)

    @overload
    def lpop(self, key: bytes, count: None = None) -> bytes | None: ...

    @overload
    def lpop(self, key: bytes, count: int) -> list[bytes] | None: ...

    def lpop(self, key: bytes, count: int | None = None) -> bytes | list[bytes] | None:
        """
        Remove and return one or more leading elements from the list at `key`.

        Returns None if `key` is missing, expired, or holds an empty list. When
        `count` is None, removes and returns the first element. When `count` is
        an integer, removes and returns up to `count` elements as a list (an
        empty list if `count == 0` on a non-empty list). Deletes `key` if
        removing elements leaves the list empty.

        Raises:
            ValueError: If `count` is negative.
            WrongTypeError: If `key` exists and does not hold a list.
        """
        if count is not None and count < 0:
            raise ValueError("Count must be non-negative")

        with self._lock:
            existing = self._get_live_list(key)
            if not existing:
                return None

            if count is None:
                item = existing.pop(0)
                if not existing:
                    del self._data[key]
                return item

            if count == 0:
                return []

            removed = existing[:count]
            del existing[:count]
            if not existing:
                del self._data[key]
            return removed

    def llen(self, key: bytes) -> int:
        """
        Return the length of the list at `key`, or 0 if it is missing or expired.

        Raises:
            WrongTypeError: If `key` exists and does not hold a list.
        """
        with self._lock:
            existing = self._get_live_list(key)
            if existing is None:
                return 0

            return len(existing)

    def lrange(self, key: bytes, start: int, stop: int) -> list[bytes]:
        """
        Return elements from the list at `key` between inclusive indexes.

        Negative indexes count backward from the end of the list (`-1` is the
        last element). Normalized indexes below 0 are clamped to 0. Returns an
        empty list if `key` is missing, expired, `start > stop`, or `start` is
        past the end of the list. `stop` values past the end are clipped to the
        last element.

        Raises:
            WrongTypeError: If `key` exists and does not hold a list.
        """
        with self._lock:
            existing = self._get_live_list(key)
            if existing is None:
                return []

            length = len(existing)
            if start < 0:
                start = max(0, length + start)
            if stop < 0:
                stop = max(0, length + stop)

            if start > stop:
                return []

            return existing[start : stop + 1]
