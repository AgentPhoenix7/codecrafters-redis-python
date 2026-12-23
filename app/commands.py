from app.resp import (
    encode_array,
    encode_bulk_string,
    encode_integer,
    encode_simple_string,
)
from app.store import MAX_TTL_MS, Store, WrongTypeError


def _parse_non_negative_int(raw: bytes) -> int | None:
    """
    Return a non-negative integer parsed from ASCII digits, or None if invalid.

    Returns None on conversion failures (such as Python's int string-length
    limit).
    """
    if not raw or not raw.isascii() or not raw.isdigit():
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _parse_int(raw: bytes) -> int | None:
    """
    Return a signed integer parsed from ASCII digits with an optional leading '-'.

    Returns None if `raw` is malformed or fails conversion (such as Python's
    int string-length limit).
    """
    if raw.startswith(b"-"):
        magnitude = _parse_non_negative_int(raw[1:])
        return None if magnitude is None else -magnitude
    return _parse_non_negative_int(raw)


def _parse_positive_int(raw: bytes) -> int | None:
    """
    Return a positive integer parsed from ASCII digits, or None if invalid.

    Returns None on conversion failures (such as Python's int string-length
    limit) or when the value exceeds MAX_TTL_MS.
    """
    value = _parse_non_negative_int(raw)
    if value is None or value <= 0 or value > MAX_TTL_MS:
        return None
    return value


def dispatch_command(parts: list[bytes], store: Store) -> bytes:
    """
    Validate and execute a parsed Redis command against `store`.

    Returns the encoded RESP reply bytes to send back to the client.
    """
    if not parts:
        return b"-ERR empty command\r\n"

    cmd = parts[0].upper()
    if cmd == b"PING":
        if len(parts) == 1:
            return encode_simple_string(b"PONG")
        if len(parts) == 2:
            return encode_bulk_string(parts[1])
        return b"-ERR wrong number of arguments for 'ping' command\r\n"

    if cmd == b"ECHO" and len(parts) == 2:
        return encode_bulk_string(parts[1])

    if cmd == b"SET":
        if len(parts) == 3:
            key, value = parts[1], parts[2]
            ttl_ms = None
        elif len(parts) == 5:
            key, value = parts[1], parts[2]
            option = parts[3].upper()
            ttl = _parse_positive_int(parts[4])
            if ttl is None:
                return b"-ERR value is not an integer or out of range\r\n"

            if option == b"PX":
                ttl_ms = ttl
            elif option == b"EX":
                ttl_ms = ttl * 1000
            else:
                return b"-ERR syntax error\r\n"
        else:
            return b"-ERR wrong number of arguments for 'set' command\r\n"

        try:
            store.set(key, value, ttl_ms=ttl_ms)
        except ValueError:
            return b"-ERR value is not an integer or out of range\r\n"
        return encode_simple_string(b"OK")

    if cmd == b"GET":
        if len(parts) != 2:
            return b"-ERR wrong number of arguments for 'get' command\r\n"
        try:
            value = store.get(parts[1])
        except WrongTypeError as err:
            return f"-{err}\r\n".encode("ascii")
        # Missing or expired keys return None, encoding as $-1\r\n.
        return encode_bulk_string(value)

    if cmd == b"RPUSH":
        if len(parts) < 3:
            return b"-ERR wrong number of arguments for 'rpush' command\r\n"
        try:
            length = store.rpush(parts[1], *parts[2:])
        except WrongTypeError as err:
            return f"-{err}\r\n".encode("ascii")
        return encode_integer(length)

    if cmd == b"LPUSH":
        if len(parts) < 3:
            return b"-ERR wrong number of arguments for 'lpush' command\r\n"
        try:
            length = store.lpush(parts[1], *parts[2:])
        except WrongTypeError as err:
            return f"-{err}\r\n".encode("ascii")
        return encode_integer(length)

    if cmd == b"LPOP":
        if len(parts) == 2:
            try:
                value = store.lpop(parts[1])
            except WrongTypeError as err:
                return f"-{err}\r\n".encode("ascii")
            # Missing, expired, or empty lists return None, encoding as $-1\r\n.
            return encode_bulk_string(value)
        if len(parts) == 3:
            count = _parse_non_negative_int(parts[2])
            if count is None:
                return b"-ERR value is not an integer or out of range\r\n"
            try:
                items = store.lpop(parts[1], count)
            except WrongTypeError as err:
                return f"-{err}\r\n".encode("ascii")
            # Missing, expired, or empty lists return None, encoding as *-1\r\n.
            return encode_array(items)
        return b"-ERR wrong number of arguments for 'lpop' command\r\n"

    if cmd == b"LLEN":
        if len(parts) != 2:
            return b"-ERR wrong number of arguments for 'llen' command\r\n"
        try:
            length = store.llen(parts[1])
        except WrongTypeError as err:
            return f"-{err}\r\n".encode("ascii")
        return encode_integer(length)

    if cmd == b"LRANGE":
        if len(parts) != 4:
            return b"-ERR wrong number of arguments for 'lrange' command\r\n"
        start = _parse_int(parts[2])
        stop = _parse_int(parts[3])
        if start is None or stop is None:
            return b"-ERR value is not an integer or out of range\r\n"
        try:
            items = store.lrange(parts[1], start, stop)
        except WrongTypeError as err:
            return f"-{err}\r\n".encode("ascii")
        return encode_array(items)

    return b"-ERR unknown or malformed command\r\n"
