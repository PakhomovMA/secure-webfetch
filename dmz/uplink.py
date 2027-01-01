"""One operator-attached stdio lane inside the networkless gateway namespace."""
import os
from pathlib import Path
import select
import socket
import sys
import threading


def send_input(connection):
    try:
        while data := os.read(0, 32768):
            connection.sendall(data)
    except OSError:
        pass
    finally:
        try:
            connection.shutdown(socket.SHUT_WR)
        except OSError:
            pass


CONTROL = "/tmp/dmz-listener.sock"


def publish_listener():
    """Keep one accept queue across lane replacement and concurrent requests."""
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 18443))
    listener.listen(8)
    control = socket.socket(socket.AF_UNIX)
    Path(CONTROL).unlink(missing_ok=True)
    control.bind(CONTROL)
    os.chmod(CONTROL, 0o600)
    control.listen(8)

    def publish():
        with listener, control:
            while True:
                client, _ = control.accept()
                with client:
                    try:
                        socket.send_fds(client, [b"L"], [listener.fileno()])
                    except OSError:
                        pass

    threading.Thread(target=publish, daemon=True).start()


def main():
    with socket.socket(socket.AF_UNIX) as control:
        control.connect(CONTROL)
        _, fds, _, _ = socket.recv_fds(control, 1, 1)
    with socket.socket(fileno=fds[0]) as listener:
        readable, _, _ = select.select([listener, 0], [], [], 45)
        if listener not in readable or 0 in readable:
            return
        peer, _ = listener.accept()
    with peer:
        sys.stdout.buffer.write(b"DMZ/1\n")
        sys.stdout.buffer.flush()
        threading.Thread(target=send_input, args=(peer,), daemon=True).start()
        while data := peer.recv(32768):
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
