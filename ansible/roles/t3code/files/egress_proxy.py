#!/usr/bin/env python3
"""HTTP proxy for the agent browsers on t3code: public internet only.

The browsers send every request here (also loopback, via --proxy-bypass-list=<-loopback>).
The proxy resolves the name itself, checks every address and connects to the checked
address, so no spelling of a local address (127.0.0.2, *.localhost, 2130706433,
::ffff:127.0.0.1) and no DNS rebinding gets through. Allowed: global addresses on ports
80/443, plus the exact host:port pairs in EP_ALLOW (the model API for Nanobrowser).
"""
import ipaddress
import os
import select
import socket
import socketserver
import sys

PORTS = {80, 443}
MAX_HEAD = 65536
TIMEOUT = 30
IDLE_TIMEOUT = 300


def parse_allow(text):
    pairs = set()
    for item in text.split(","):
        item = item.strip()
        if item:
            host, _, port = item.rpartition(":")
            pairs.add((str(ipaddress.ip_address(host)), int(port)))
    return pairs


ALLOW = parse_allow(os.environ.get("EP_ALLOW", ""))


def allowed(ip, port, allow=None):
    """May the browser connect to this address and port?"""
    allow = ALLOW if allow is None else allow
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if (str(addr), port) in allow:
        return True
    return port in PORTS and addr.is_global and not addr.is_multicast


def split_hostport(text, default_port):
    if text.startswith("["):
        host, _, rest = text[1:].partition("]")
        port = rest[1:] if rest.startswith(":") else ""
    elif text.count(":") == 1:
        host, port = text.split(":")
    else:
        host, port = text, ""
    if not host:
        raise ValueError("no host")
    return host, int(port) if port else default_port


def connect_checked(host, port):
    """Resolve once, connect only to an allowed address. None if nothing is allowed."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        return None
    for family, kind, proto, _, addr in infos:
        if not allowed(addr[0], port):
            return None  # one bad address and the name is refused (no mixed tricks)
    for family, kind, proto, _, addr in infos:
        try:
            return socket.create_connection(addr[:2], timeout=TIMEOUT)
        except OSError:
            continue
    return None


def pump(a, b):
    socks = [a, b]
    try:
        while True:
            ready, _, _ = select.select(socks, [], [], 300)
            if not ready:
                return
            for s in ready:
                data = s.recv(65536)
                if not data:
                    return
                (b if s is a else a).sendall(data)
    except OSError:
        return


def request_body_length(headers):
    """Content-Length of a plain HTTP request; None if the body is chunked or unclear."""
    length = 0
    for h in headers:
        name, _, value = h.partition(":")
        name = name.strip().lower()
        if name == "transfer-encoding":
            return None
        if name == "content-length":
            try:
                length = int(value.strip())
            except ValueError:
                return None
            if length < 0:
                return None
    return length


def forward_exact(c, up, first, length):
    """Send exactly length body bytes from the client (first ones already read)."""
    first = first[:length]
    up.sendall(first)
    left = length - len(first)
    try:
        while left > 0:
            data = c.recv(min(65536, left))
            if not data:
                return
            up.sendall(data)
            left -= len(data)
    except OSError:
        return


def copy_until_closed(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                return
            dst.sendall(data)
    except OSError:
        return


class Handler(socketserver.BaseRequestHandler):
    def deny(self, code=403, text="Forbidden"):
        self.request.sendall(f"HTTP/1.1 {code} {text}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())

    def handle(self):
        c = self.request
        c.settimeout(TIMEOUT)
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = c.recv(4096)
            if not chunk:
                return
            head += chunk
            if len(head) > MAX_HEAD:
                return self.deny(431, "Request Header Fields Too Large")
        head, _, rest = head.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ")
        except ValueError:
            return self.deny(400, "Bad Request")
        try:
            if method == "CONNECT":
                host, port = split_hostport(target, 443)
                up = connect_checked(host, port)
                if up is None:
                    return self.deny()
                c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                if rest:
                    up.sendall(rest)
            else:
                if not target.lower().startswith("http://"):
                    return self.deny(400, "Bad Request")
                hostport, slash, path = target[7:].partition("/")
                host, port = split_hostport(hostport, 80)
                up = connect_checked(host, port)
                if up is None:
                    return self.deny()
                body_len = request_body_length(lines[1:])
                if body_len is None:
                    up.close()
                    return self.deny(501, "Not Implemented")
                keep = [h for h in lines[1:]
                        if not h.lower().startswith(("proxy-", "connection:", "keep-alive:"))]
                req = "\r\n".join([f"{method} /{path} {version}", *keep, "Connection: close"])
                # Finite timeouts: a silent server or client never holds a thread forever
                up.settimeout(IDLE_TIMEOUT)
                with up:
                    up.sendall(req.encode("latin-1") + b"\r\n\r\n")
                    # Exactly one request per connection: forward only this body, then
                    # only the answer, and close. A reused connection can never carry a
                    # second request (or its cookies) to this upstream.
                    forward_exact(c, up, rest, body_len)
                    copy_until_closed(up, c)
                return
        except ValueError:
            return self.deny(400, "Bad Request")
        c.settimeout(None)
        up.settimeout(None)
        with up:
            pump(c, up)


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    port = int(os.environ.get("EP_PORT", "3128"))
    with Server(("127.0.0.1", port), Handler) as srv:
        srv.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
