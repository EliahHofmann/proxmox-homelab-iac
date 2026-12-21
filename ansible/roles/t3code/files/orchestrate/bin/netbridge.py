#!/usr/bin/env python3
"""Byte pipe between TCP and a unix socket, so a sandbox without network can still
reach exactly one service.

  netbridge.py unix-to-tcp SOCK HOST PORT   outside: unix socket -> model API
  netbridge.py tcp-to-unix PORT SOCK        inside: 127.0.0.1:PORT -> unix socket
"""
import os
import socket
import sys
import threading


def pump(a, b):
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def serve(listener, connect):
    while True:
        client, _ = listener.accept()
        try:
            upstream = connect()
        except OSError:
            client.close()
            continue
        threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
        threading.Thread(target=pump, args=(upstream, client), daemon=True).start()


def main(argv):
    if argv[1] == "unix-to-tcp":
        sock, host, port = argv[2], argv[3], int(argv[4])
        if os.path.exists(sock):
            os.unlink(sock)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(sock)
        os.chmod(sock, 0o600)
        listener.listen(16)
        serve(listener, lambda: socket.create_connection((host, port), timeout=30))
    elif argv[1] == "tcp-to-unix":
        port, sock = int(argv[2]), argv[3]
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(16)

        def connect():
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(sock)
            return s
        serve(listener, connect)
    else:
        sys.exit("usage: netbridge.py unix-to-tcp SOCK HOST PORT | tcp-to-unix PORT SOCK")


if __name__ == "__main__":
    main(sys.argv)
