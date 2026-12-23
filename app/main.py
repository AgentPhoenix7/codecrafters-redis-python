import socket
import threading


def handle_client(client_socket):
    with client_socket:
        while client_socket.recv(4096):
            client_socket.sendall(b"+PONG\r\n")


def run_server():
    with socket.create_server(("localhost", 6379), reuse_port=True) as server_socket:
        while True:
            client_socket, _ = server_socket.accept()
            threading.Thread(target=handle_client, args=(client_socket,)).start()


def main():
    run_server()


if __name__ == "__main__":
    main()
