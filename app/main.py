import socket
import threading

from app.resp import (
    encode_array,
    encode_bulk_string,
    encode_integer,
    encode_simple_string,
    parse_command,
)
from app.store import MAX_TTL_MS, Store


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


def handle_client(client_socket: socket.socket, store: Store) -> None:
    """
    Serve a single client connection, parsing and executing RESP commands.

    Reads incoming bytes into a per-connection buffer so pipelined or
    fragmented commands are handled cleanly. Closes the socket when the
    client disconnects or sends a malformed RESP frame.
    """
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
                        client_socket.sendall(encode_simple_string(b"PONG"))
                    elif len(parts) == 2:
                        client_socket.sendall(encode_bulk_string(parts[1]))
                    else:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'ping' command\r\n")
                elif cmd == b"ECHO" and len(parts) == 2:
                    client_socket.sendall(encode_bulk_string(parts[1]))
                elif cmd == b"SET":
                    if len(parts) == 3:
                        key, value = parts[1], parts[2]
                        ttl_ms = None
                    elif len(parts) == 5:
                        key, value = parts[1], parts[2]
                        option = parts[3].upper()
                        ttl = _parse_positive_int(parts[4])
                        if ttl is None:
                            client_socket.sendall(b"-ERR value is not an integer or out of range\r\n")
                            continue

                        if option == b"PX":
                            ttl_ms = ttl
                        elif option == b"EX":
                            ttl_ms = ttl * 1000
                        else:
                            client_socket.sendall(b"-ERR syntax error\r\n")
                            continue
                    else:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'set' command\r\n")
                        continue

                    try:
                        store.set(key, value, ttl_ms=ttl_ms)
                    except ValueError:
                        client_socket.sendall(b"-ERR value is not an integer or out of range\r\n")
                        continue
                    client_socket.sendall(encode_simple_string(b"OK"))
                elif cmd == b"GET":
                    if len(parts) != 2:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'get' command\r\n")
                        continue
                    try:
                        value = store.get(parts[1])
                    except TypeError as err:
                        client_socket.sendall(f"-{err}\r\n".encode("ascii"))
                        continue
                    # Missing or expired keys return None, encoding as $-1\r\n.
                    client_socket.sendall(encode_bulk_string(value))
                elif cmd == b"RPUSH":
                    if len(parts) < 3:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'rpush' command\r\n")
                        continue
                    try:
                        length = store.rpush(parts[1], *parts[2:])
                    except TypeError as err:
                        client_socket.sendall(f"-{err}\r\n".encode("ascii"))
                        continue
                    client_socket.sendall(encode_integer(length))
                elif cmd == b"LPUSH":
                    if len(parts) < 3:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'lpush' command\r\n")
                        continue
                    try:
                        length = store.lpush(parts[1], *parts[2:])
                    except TypeError as err:
                        client_socket.sendall(f"-{err}\r\n".encode("ascii"))
                        continue
                    client_socket.sendall(encode_integer(length))
                elif cmd == b"LLEN":
                    if len(parts) != 2:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'llen' command\r\n")
                        continue
                    try:
                        length = store.llen(parts[1])
                    except TypeError as err:
                        client_socket.sendall(f"-{err}\r\n".encode("ascii"))
                        continue
                    client_socket.sendall(encode_integer(length))
                elif cmd == b"LRANGE":
                    if len(parts) != 4:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'lrange' command\r\n")
                        continue
                    start = _parse_int(parts[2])
                    stop = _parse_int(parts[3])
                    if start is None or stop is None:
                        client_socket.sendall(b"-ERR value is not an integer or out of range\r\n")
                        continue
                    try:
                        items = store.lrange(parts[1], start, stop)
                    except TypeError as err:
                        client_socket.sendall(f"-{err}\r\n".encode("ascii"))
                        continue
                    client_socket.sendall(encode_array(items))
                else:
                    client_socket.sendall(b"-ERR unknown or malformed command\r\n")


def run_server(host: str = "localhost", port: int = 6379) -> None:
    """
    Start the TCP server and spawn a thread for each accepted client connection.

    Uses reuse_port so the server can restart quickly on the same address.
    Creates a fresh Store per server instance shared across its client threads.
    """
    store = Store()
    with socket.create_server((host, port), reuse_port=True) as server_socket:
        while True:
            client_socket, _ = server_socket.accept()
            threading.Thread(target=handle_client, args=(client_socket, store)).start()


def main() -> None:
    """Entry point for running the Redis server."""
    run_server()


if __name__ == "__main__":
    main()
