#!/usr/bin/env python3
"""ProxyCommand fuer ssh: verbindet zu HOST PORT und drosselt beide Richtungen.

  ssh -o ProxyCommand="ssh_drossel.py %h %p [DOWN_BYTES_S] [UP_BYTES_S]"

Die Leitung ist langsam und geteilt; auch Git-Klone duerfen sie nicht fuellen.
"""
import os
import socket
import sys
import threading
import time


class Bucket:
    def __init__(self, rate):
        self.rate = rate
        self.allow = time.monotonic()

    def take(self, n):
        """Wartet so lange, dass im Mittel hoechstens rate Bytes/s durchgehen."""
        now = time.monotonic()
        self.allow = max(self.allow, now) + n / self.rate
        wait = self.allow - now - 0.25  # bis 0,25 s Vorlauf erlaubt
        if wait > 0:
            time.sleep(wait)


def pump(read, write, bucket, done):
    try:
        while True:
            data = read(16384)
            if not data:
                break
            bucket.take(len(data))
            write(data)
    except OSError:
        pass
    finally:
        done.set()


def main(argv):
    host, port = argv[1], int(argv[2])
    down = int(argv[3]) if len(argv) > 3 else 250_000
    up = int(argv[4]) if len(argv) > 4 else 100_000
    sock = socket.create_connection((host, port), timeout=30)
    sock.settimeout(None)
    done = threading.Event()
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer

    def to_stdout(data):
        stdout.write(data)
        stdout.flush()

    def from_stdin(n):
        return os.read(stdin.fileno(), n)

    threading.Thread(target=pump, args=(sock.recv, to_stdout, Bucket(down), done), daemon=True).start()
    threading.Thread(target=pump, args=(from_stdin, sock.sendall, Bucket(up), done), daemon=True).start()
    done.wait()
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
