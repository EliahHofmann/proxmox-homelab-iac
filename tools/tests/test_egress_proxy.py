"""Tests fuer ansible/roles/t3code/files/egress_proxy.py."""
import socket
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ansible" / "roles" / "t3code" / "files"))

import egress_proxy as p  # noqa: E402

ALLOW = p.parse_allow("192.0.2.10:8081")


def test_oeffentlich_erlaubt():
    assert p.allowed("93.184.215.14", 443, set())
    assert p.allowed("2606:4700::1111", 80, set())


def test_lokal_und_heimnetz_gesperrt():
    for ip in ["127.0.0.1", "127.0.0.2", "0.0.0.0", "::1", "::ffff:127.0.0.1", "10.1.2.3",
               "172.16.0.1", "192.168.178.34", "169.254.1.1", "100.64.0.1", "fe80::1", "fc00::1",
               "224.0.0.1"]:
        assert not p.allowed(ip, 443, set()), ip


def test_nur_web_ports():
    assert not p.allowed("93.184.215.14", 25, set())
    assert not p.allowed("93.184.215.14", 22, set())


def test_ausnahme_nur_genau_host_und_port():
    assert p.allowed("192.0.2.10", 8081, ALLOW)
    assert not p.allowed("192.0.2.10", 8080, ALLOW)
    assert not p.allowed("192.0.2.11", 8081, ALLOW)


def test_hostport():
    assert p.split_hostport("example.com:8443", 443) == ("example.com", 8443)
    assert p.split_hostport("example.com", 80) == ("example.com", 80)
    assert p.split_hostport("[::1]:443", 80) == ("::1", 443)


def _ask(port, raw):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(raw)
    data = s.recv(200)
    s.close()
    return data


def test_server_lehnt_lokale_ziele_ab():
    srv = p.Server(("127.0.0.1", 0), p.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for raw in [b"CONNECT 127.0.0.1:443 HTTP/1.1\r\n\r\n",
                    b"CONNECT localhost:443 HTTP/1.1\r\n\r\n",
                    b"CONNECT 2130706433:443 HTTP/1.1\r\n\r\n",
                    b"GET http://127.0.0.2/ HTTP/1.1\r\nHost: 127.0.0.2\r\n\r\n",
                    b"GET http://[::1]:80/ HTTP/1.1\r\n\r\n"]:
            assert _ask(port, raw).startswith(b"HTTP/1.1 403"), raw
        assert _ask(port, b"GET /relative HTTP/1.1\r\n\r\n").startswith(b"HTTP/1.1 400")
    finally:
        srv.shutdown()
        srv.server_close()


def test_koerperlaenge():
    assert p.request_body_length(["Host: x"]) == 0
    assert p.request_body_length(["Content-Length: 12"]) == 12
    assert p.request_body_length(["Transfer-Encoding: chunked"]) is None
    assert p.request_body_length(["Content-Length: -1"]) is None


def test_nur_eine_anfrage_pro_verbindung():
    class Fake:
        def __init__(self, chunks):
            self.chunks = list(chunks)
            self.sent = b""

        def recv(self, n):
            return self.chunks.pop(0) if self.chunks else b""

        def sendall(self, data):
            self.sent += data

    client = Fake([b"GET http://other.example/ HTTP/1.1\r\nCookie: secret\r\n\r\n"])
    up = Fake([])
    p.forward_exact(client, up, b"body", 4)
    assert up.sent == b"body"
    assert client.chunks, "the second request must stay unread"
