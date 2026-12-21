#!/usr/bin/env python3
"""Pfadfilter vor Ollama (Ollama selbst hat keinen Login).

Laesst nur Text erzeugen und die Modellliste durch. Alles andere, vor allem
/api/pull, /api/delete, /api/create und /api/copy, bekommt 404. So koennen
Agenten auf t3code die Modelle nutzen, aber nicht loeschen oder nachladen.
"""
import http.client
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN = os.environ.get("OF_LISTEN", "0.0.0.0")
PORT = int(os.environ.get("OF_PORT", "11435"))
UPSTREAM_HOST = os.environ.get("OF_UPSTREAM_HOST", "127.0.0.1")
UPSTREAM_PORT = int(os.environ.get("OF_UPSTREAM_PORT", "11434"))
MAX_BODY = int(os.environ.get("OF_MAX_BODY", str(2 * 1024 * 1024)))
TIMEOUT = int(os.environ.get("OF_TIMEOUT", "600"))

ALLOWED = {("GET", "/v1/models"), ("POST", "/v1/chat/completions")}
PASS_HEADERS = ("content-type", "accept", "authorization")


def allowed(method, raw_path):
    """Nur exakt die freigegebenen Pfade, ohne Tricks mit .. oder Kodierung."""
    path = raw_path.split("?", 1)[0]
    if "%" in path or "/../" in path or path.endswith("/.."):
        return False
    return (method, path.rstrip("/") or "/") in ALLOWED


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "ollama-filter"
    sys_version = ""

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.client_address[0], fmt % args))

    def deny(self, code=404):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def forward(self):
        if not allowed(self.command, self.path):
            return self.deny()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.deny(400)
        if length < 0 or length > MAX_BODY:
            return self.deny(413)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() in PASS_HEADERS}
        conn = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=TIMEOUT)
        try:
            conn.request(self.command, self.path.split("?", 1)[0], body=body, headers=headers)
            resp = conn.getresponse()
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                    self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            # Stueckweise weiterreichen, damit Streaming (SSE) durchgeht
            while True:
                chunk = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (OSError, http.client.HTTPException):
            try:
                self.deny(502)
            except OSError:
                pass
        finally:
            conn.close()

    do_GET = do_POST = forward

    def do_other(self):
        self.deny()

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_other


def main():
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer((LISTEN, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
