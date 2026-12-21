"""Tests fuer ansible/roles/ollama_filter/files/ollama_filter.py."""
import http.client
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ansible" / "roles" / "ollama_filter" / "files"))

import ollama_filter as f  # noqa: E402


def test_erlaubte_pfade():
    assert f.allowed("GET", "/v1/models")
    assert f.allowed("POST", "/v1/chat/completions")
    assert f.allowed("POST", "/v1/chat/completions/")
    assert f.allowed("GET", "/v1/models?x=1")


def test_verwaltung_gesperrt():
    for method, path in [("POST", "/api/pull"), ("DELETE", "/api/delete"), ("POST", "/api/create"),
                         ("POST", "/api/copy"), ("GET", "/api/tags"), ("POST", "/api/generate"),
                         ("GET", "/v1/chat/completions"), ("POST", "/v1/models"), ("GET", "/")]:
        assert not f.allowed(method, path), (method, path)


def test_tricks_gesperrt():
    for path in ["/v1/chat/completions/../../api/pull", "/v1/%2e%2e/api/pull", "/v1/models/..",
                 "/V1/models", "//v1/models"]:
        assert not f.allowed("POST" if "chat" in path else "GET", path), path


class Upstream(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Upstream.seen.append(("GET", self.path))
        body = json.dumps({"data": [{"id": "beispiel"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers["Content-Length"])
        Upstream.seen.append(("POST", self.path, self.rfile.read(n)))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for part in (b"data: a\n\n", b"data: b\n\n"):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
        self.wfile.write(b"0\r\n\r\n")


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_weiterleitung_und_sperre():
    up = serve(Upstream)
    f.UPSTREAM_HOST, f.UPSTREAM_PORT = "127.0.0.1", up.server_address[1]
    proxy = serve(f.Handler)
    port = proxy.server_address[1]
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("GET", "/v1/models")
        r = c.getresponse()
        assert r.status == 200 and json.loads(r.read())["data"][0]["id"] == "beispiel"

        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/v1/chat/completions", body=b'{"stream":true}', headers={"Content-Type": "application/json"})
        r = c.getresponse()
        assert r.status == 200 and r.read() == b"data: a\n\ndata: b\n\n"

        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/api/pull", body=b'{"name":"x"}')
        assert c.getresponse().status == 404

        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("DELETE", "/api/delete", body=b'{"name":"x"}')
        assert c.getresponse().status == 404
        assert all(s[1] in ("/v1/models", "/v1/chat/completions") for s in Upstream.seen)
    finally:
        proxy.shutdown()
        up.shutdown()


def test_zu_grosser_body():
    proxy = serve(f.Handler)
    try:
        c = http.client.HTTPConnection("127.0.0.1", proxy.server_address[1], timeout=5)
        c.putrequest("POST", "/v1/chat/completions")
        c.putheader("Content-Length", str(f.MAX_BODY + 1))
        c.endheaders()
        assert c.getresponse().status == 413
    finally:
        proxy.shutdown()
