from collections.abc import Sequence


def encode_integer(value: int) -> bytes:
    """Encode an integer as a RESP integer (e.g., b':1\\r\\n')."""
    return f":{value}\r\n".encode("ascii")


def encode_simple_string(payload: bytes) -> bytes:
    """Encode a bytes payload as a RESP simple string (e.g., b'+OK\\r\\n')."""
    return b"+" + payload + b"\r\n"


def encode_bulk_string(payload: bytes | None) -> bytes:
    """
    Encode a bytes payload as a RESP bulk string.

    Returns the RESP null bulk string (b'$-1\\r\\n') when `payload` is None.
    """
    if payload is None:
        return b"$-1\r\n"
    return f"${len(payload)}\r\n".encode("ascii") + payload + b"\r\n"


def encode_array(items: Sequence[bytes | None] | None) -> bytes:
    """
    Encode a sequence of bulk strings as a RESP array.

    Returns the RESP null array (b'*-1\\r\\n') when `items` is None.
    """
    if items is None:
        return b"*-1\r\n"
    header = f"*{len(items)}\r\n".encode("ascii")
    return header + b"".join(encode_bulk_string(item) for item in items)


def _parse_non_negative_int(raw: bytes) -> int:
    """
    Validate that raw contains one or more ASCII digits (0-9) and convert to int.

    Raises:
        ValueError: If `raw` is not a valid ASCII non-negative integer or
            exceeds Python's integer string-length limit.
    """
    if not raw or not raw.isascii() or not raw.isdigit():
        raise ValueError("Invalid length/count")
    try:
        return int(raw)
    except ValueError as err:
        raise ValueError("Length/count out of range") from err


def parse_array_header(buffer: bytes) -> tuple[int, int] | None:
    """
    Parse the leading RESP array header (e.g., b'*2\\r\\n').

    Returns:
        (item_count, offset) where offset is the byte index where the first
        item begins, or None if the header is incomplete.
    """
    line_end = buffer.find(b"\r\n")
    if line_end == -1:
        return None

    header = buffer[:line_end]
    if not header.startswith(b"*"):
        raise ValueError("Expected array header starting with '*'")

    item_count = _parse_non_negative_int(header[1:])
    first_item_offset = line_end + 2
    return item_count, first_item_offset


def parse_bulk_string(buffer: bytes, offset: int = 0) -> tuple[bytes, int] | None:
    """
    Parse a single RESP bulk string starting at `offset` (e.g., b'$4\\r\\nECHO\\r\\n').

    Returns:
        (payload, next_offset) where next_offset is the byte index immediately
        after the trailing \\r\\n, or None if the buffer is incomplete.
    """
    line_end = buffer.find(b"\r\n", offset)
    if line_end == -1:
        return None

    header = buffer[offset:line_end]
    if not header.startswith(b"$"):
        raise ValueError("Expected bulk string header starting with '$'")

    length = _parse_non_negative_int(header[1:])
    payload_start = line_end + 2
    payload_end = payload_start + length
    frame_end = payload_end + 2  # trailing \r\n

    if len(buffer) < frame_end:
        return None

    if buffer[payload_end:frame_end] != b"\r\n":
        raise ValueError("Bulk string payload not terminated with '\\r\\n'")

    return buffer[payload_start:payload_end], frame_end


def parse_command(buffer: bytes) -> tuple[list[bytes], int] | None:
    """
    Parse one complete RESP array command from the start of `buffer`.

    Returns:
        (parts, consumed_bytes), or None if the buffer does not yet contain
        a full command.
    """
    header = parse_array_header(buffer)
    if header is None:
        return None

    item_count, offset = header
    parts: list[bytes] = []
    for _ in range(item_count):
        item = parse_bulk_string(buffer, offset)
        if item is None:
            return None
        payload, offset = item
        parts.append(payload)

    return parts, offset
