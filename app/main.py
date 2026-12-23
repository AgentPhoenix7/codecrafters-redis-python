import socket
import threading


def encode_bulk_string(payload: bytes) -> bytes:
    """Encode a bytes payload as a RESP bulk string."""
    return f"${len(payload)}\r\n".encode("ascii") + payload + b"\r\n"


def _parse_non_negative_int(raw: bytes) -> int:
    """Validate that raw contains one or more ASCII digits (0-9) and convert to int."""
    if not raw or not raw.isascii() or not raw.isdigit():
        raise ValueError(f"Invalid length/count: {raw!r}")
    return int(raw)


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
        raise ValueError(f"Expected array header starting with '*', got {header!r}")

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
        raise ValueError(f"Expected bulk string header starting with '$', got {header!r}")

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


def handle_client(client_socket):
    buffer = b""
    with client_socket:
        while True:
            chunk = client_socket.recv(4096)
            if not chunk:
                break
            buffer += chunk

            while True:
                try:
                    parsed = parse_command(buffer)
                except ValueError as err:
                    client_socket.sendall(f"-ERR protocol error: {err}\r\n".encode("ascii"))
                    return

                if parsed is None:
                    break

                parts, consumed = parsed
                buffer = buffer[consumed:]

                if not parts:
                    client_socket.sendall(b"-ERR empty command\r\n")
                    continue

                cmd = parts[0].upper()
                if cmd == b"PING":
                    if len(parts) == 1:
                        client_socket.sendall(b"+PONG\r\n")
                    elif len(parts) == 2:
                        client_socket.sendall(encode_bulk_string(parts[1]))
                    else:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'ping' command\r\n")
                elif cmd == b"ECHO" and len(parts) == 2:
                    client_socket.sendall(encode_bulk_string(parts[1]))
                else:
                    client_socket.sendall(b"-ERR unknown or malformed command\r\n")


def run_server():
    with socket.create_server(("localhost", 6379), reuse_port=True) as server_socket:
        while True:
            client_socket, _ = server_socket.accept()
            threading.Thread(target=handle_client, args=(client_socket,)).start()


def main():
    run_server()


if __name__ == "__main__":
    main()
