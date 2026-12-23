import socket
import threading

from app.commands import dispatch_command
from app.resp import parse_command
from app.store import Store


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

                response = dispatch_command(parts, store)
                client_socket.sendall(response)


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
