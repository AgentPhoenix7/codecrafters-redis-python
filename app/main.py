import socket
import sys
import threading


def run_server():
    server_socket = socket.create_server(("localhost", 6379), reuse_port=True)
    sock, _ = server_socket.accept()
    with sock:
        while data := sock.recv(4096):
            _ = data
            sock.sendall(b"+PONG\r\n")

def main():
    server_thread = threading.Thread(target=run_server)
    server_thread.start()
    server_thread.join()

if __name__ == "__main__":
    main()
