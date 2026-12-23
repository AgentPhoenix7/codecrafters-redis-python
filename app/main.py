import socket
import threading

from app.resp import encode_bulk_string, encode_simple_string, parse_command

# Shared in-memory key-value store protected by a lock for thread safety.
store: dict[bytes, bytes] = {}
store_lock = threading.Lock()


def handle_client(client_socket: socket.socket) -> None:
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
                    if len(parts) != 3:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'set' command\r\n")
                        continue
                    key, value = parts[1], parts[2]
                    with store_lock:
                        store[key] = value
                    client_socket.sendall(encode_simple_string(b"OK"))
                elif cmd == b"GET":
                    if len(parts) != 2:
                        client_socket.sendall(b"-ERR wrong number of arguments for 'get' command\r\n")
                        continue
                    key = parts[1]
                    with store_lock:
                        value = store.get(key)
                    # Missing keys map to None, which encodes as a null bulk string ($-1\r\n).
                    client_socket.sendall(encode_bulk_string(value))
                else:
                    client_socket.sendall(b"-ERR unknown or malformed command\r\n")


def run_server(host: str = "localhost", port: int = 6379) -> None:
    """
    Start the TCP server and spawn a thread for each accepted client connection.

    Uses reuse_port so the server can restart quickly on the same address.
    """
    with socket.create_server((host, port), reuse_port=True) as server_socket:
        while True:
            client_socket, _ = server_socket.accept()
            threading.Thread(target=handle_client, args=(client_socket,)).start()


def main() -> None:
    """Entry point for running the Redis server."""
    run_server()


if __name__ == "__main__":
    main()
