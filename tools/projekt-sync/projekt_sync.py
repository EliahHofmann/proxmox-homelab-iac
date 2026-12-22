#!/usr/bin/env python3
"""Projekt-Sync fuer PC und Laptop (laeuft per Zeitplan alle 2 Minuten).

Nur im Sync-Ordner (PC: Documents/Projekte/T3, Laptop: ~/Projekte/T3), nichts ausserhalb.

- Neuer Ordner ohne Git oder Git ohne Remote: privates GitHub-Repo anlegen und den
  ersten Stand pushen. Vorher wird geprueft: nichts Geheimes (.env, Schluessel ...),
  keine Datei ueber 50 MB, insgesamt unter 200 MB, seit 2 Minuten nichts geaendert.
  Faellt eine Pruefung durch, passiert nichts und der Grund steht im Log.
- Repo des Kontos (nicht archiviert), das hier fehlt: in den Sync-Ordner klonen.
  Ein hier geloeschter Ordner wird nicht wieder geklont.
- Bestehende Projekte werden nie angefasst: kein Pull, kein Push, kein Loeschen.

Braucht die GitHub-CLI (gh), angemeldet. Log und Zustand: <Sync-Ordner>/.projekt-sync/.
"""
import json
import os
import re
import select
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

MAX_FILE = 50 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
SETTLE_SECONDS = 120
MAX_CLONE_PER_RUN = 2
# Gegen den Dateinamen (ohne Ordner) geprueft
SECRET_NAMES = [
    r"^\.env(\..*)?$", r"\.(pem|key|p12|pfx|kdbx|ppk)$", r"^id_(rsa|ed25519|ecdsa|dsa)$",
    r"\.tfstate(\.backup)?$", r"^\.netrc$", r"^\.npmrc$",
    r"(?i)(passw|kennwort|credential|secret|token|api[-_]?key)[^/]*\.(txt|json|ya?ml|ini|cfg|conf|env|csv)$",
    r"(?i)^(passw|kennwort|credential|secret|token|api[-_]?key)[^.]*$",
]
DEFAULT_GITIGNORE = """# Vom Projekt-Sync angelegt
.env
.env.*
*.pem
*.key
node_modules/
.venv/
venv/
__pycache__/
*.pyc
dist/
build/
.DS_Store
Thumbs.db
"""
DOWN_RATE = 250_000   # Bytes/s, die Leitung ist langsam und geteilt
UP_RATE = 100_000
ALLOWED_HOSTS = re.compile(r"^([a-z0-9-]+\.)*(github\.com|githubusercontent\.com)$")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class Bucket:
    def __init__(self, rate):
        self.rate, self.allow, self.lock = rate, time.monotonic(), threading.Lock()

    def take(self, n):
        with self.lock:
            now = time.monotonic()
            self.allow = max(self.allow, now) + n / self.rate
            wait = self.allow - now - 0.25
        if wait > 0:
            time.sleep(wait)


class Drossel:
    """Lokaler CONNECT-Proxy nur zu GitHub, gedrosselt (alle Verbindungen zusammen)."""

    def __init__(self):
        down, up = Bucket(DOWN_RATE), Bucket(UP_RATE)

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                c = self.request
                c.settimeout(30)
                head = b""
                while b"\r\n\r\n" not in head and len(head) < 8192:
                    chunk = c.recv(1024)
                    if not chunk:
                        return
                    head += chunk
                parts = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
                if len(parts) != 3 or parts[0] != "CONNECT":
                    return c.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                host, _, port = parts[1].rpartition(":")
                if port != "443" or not ALLOWED_HOSTS.match(host.lower()):
                    return c.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                try:
                    u = socket.create_connection((host, 443), timeout=30)
                except OSError:
                    return c.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                c.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                c.settimeout(None)
                u.settimeout(None)
                with u:
                    socks = [c, u]
                    while True:
                        ready, _, _ = select.select(socks, [], [], 300)
                        if not ready:
                            return
                        for sock in ready:
                            data = sock.recv(16384)
                            if not data:
                                return
                            if sock is u:
                                down.take(len(data))
                                c.sendall(data)
                            else:
                                up.take(len(data))
                                u.sendall(data)

        class Server(socketserver.ThreadingTCPServer):
            daemon_threads = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


DROSSEL = None


def run(args, cwd=None, check=True, timeout=1800, stdin=None):
    env = dict(os.environ)
    if DROSSEL is not None:
        # git und gh gehen nur ueber die Drossel; alles andere scheitert lieber
        for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
            env[k] = DROSSEL.url
        env["GIT_SSH_COMMAND"] = "ssh -o ProxyCommand=none -o ConnectTimeout=1 -p 1 localhost"
        for k in ("NO_PROXY", "no_proxy"):
            env.pop(k, None)
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True,
                          timeout=timeout, creationflags=NO_WINDOW, env=env, input=stdin)


def repo_name(folder):
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(folder).name).strip("-.")
    return name[:100]


def remote_repo(url):
    m = re.match(r"^(?:git@[^:]+:|ssh://git@[^/]+/|https://github\.com/)([^/]+/[^/]+?)(?:\.git)?/?$",
                 url.strip())
    return m.group(1).lower() if m else None


def is_secret(relpath):
    name = relpath.replace("\\", "/").rsplit("/", 1)[-1]
    if name.endswith((".example", ".sample", ".template")) or name == ".env.example":
        return False
    return any(re.search(pat, name) for pat in SECRET_NAMES)


def check_files(files, now):
    """files: Liste (relpath, size, mtime). Rueckgabe: Grund zum Abbrechen oder None."""
    if not files:
        return "noch leer"
    secrets = [f for f, _, _ in files if is_secret(f)]
    if secrets:
        return "sieht geheim aus: " + ", ".join(sorted(secrets)[:5])
    big = [f for f, size, _ in files if size > MAX_FILE]
    if big:
        return "Datei ueber 50 MB: " + ", ".join(sorted(big)[:5])
    if sum(size for _, size, _ in files) > MAX_TOTAL:
        return "zusammen ueber 200 MB"
    if now - max(m for _, _, m in files) < SETTLE_SECONDS:
        return "wird gerade bearbeitet"
    return None


def plan_clone(account, local, gone):
    """Repos des Kontos, die hier fehlen. gone = hier bewusst geloeschte."""
    out = []
    for r in account:
        full = r["nameWithOwner"].lower()
        if r.get("isArchived") or full in local or full in gone or not repo_name(r["name"]):
            continue
        out.append(r)
    return sorted(out, key=lambda r: r["nameWithOwner"].lower())


class Sync:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.meta = self.root / ".projekt-sync"
        self.meta.mkdir(parents=True, exist_ok=True)
        self.state_file = self.meta / "state.json"

    def log(self, msg):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
        with open(self.meta / "log.txt", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def load(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"seen": [], "gone": [], "skipped": {}}

    def save(self, state):
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.state_file)

    def folders(self):
        return [d for d in sorted(self.root.iterdir())
                if d.is_dir() and not d.name.startswith(".")]

    def origin(self, d):
        res = run(["git", "-C", str(d), "remote", "get-url", "origin"], check=False)
        return remote_repo(res.stdout) if res.returncode == 0 else None

    def candidate_files(self, d):
        """Dateien, die git hinzufuegen wuerde (beachtet .gitignore)."""
        res = run(["git", "-C", str(d), "ls-files", "-z", "--others", "--cached", "--exclude-standard"])
        out = []
        for rel in filter(None, res.stdout.split("\0")):
            p = d / rel
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((rel, st.st_size, st.st_mtime))
        return out

    def check_history(self, d):
        """Bestehende Commits werden mit hochgeladen: auch jede alte Datei pruefen."""
        if run(["git", "-C", str(d), "rev-parse", "--verify", "--quiet", "HEAD"], check=False).returncode != 0:
            return None
        objs = run(["git", "-C", str(d), "rev-list", "--objects", "--all"]).stdout
        names, ids = {}, []
        for line in objs.splitlines():
            oid, _, path = line.partition(" ")
            if path:
                names[oid] = path
                ids.append(oid)
        if not ids:
            return None
        res = run(["git", "-C", str(d), "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)"],
                  check=False, stdin="\n".join(ids) + "\n")
        files = []
        for line in res.stdout.splitlines():
            oid, kind, size = line.split(" ")
            if kind == "blob":
                files.append((names[oid], int(size), 0))
        reason = check_files(files, time.time()) if files else None
        return f"alte Commits: {reason}" if reason else None

    def publish(self, d, state):
        fresh = not (d / ".git").exists()
        if fresh:
            run(["git", "init", "-q", "-b", "main", str(d)])
            if not (d / ".gitignore").exists():
                (d / ".gitignore").write_text(DEFAULT_GITIGNORE, encoding="utf-8")
                # Zaehlt nicht als "gerade bearbeitet"
                old = time.time() - SETTLE_SECONDS - 1
                os.utime(d / ".gitignore", (old, old))
        reason = check_files(self.candidate_files(d), time.time())
        if reason is None and not fresh:
            reason = self.check_history(d)
        if reason:
            if state["skipped"].get(d.name) != reason:
                self.log(f"{d.name}: nicht hochgeladen ({reason})")
            state["skipped"][d.name] = reason
            return
        state["skipped"].pop(d.name, None)
        name = repo_name(d)
        if run(["gh", "repo", "view", name, "--json", "name"], check=False).returncode == 0:
            self.log(f"{d.name}: auf GitHub gibt es {name} schon - nichts verbunden, bitte von Hand pruefen")
            state["skipped"][d.name] = "Name auf GitHub schon vergeben"
            return
        run(["git", "-C", str(d), "add", "-A"])
        if run(["git", "-C", str(d), "rev-parse", "--verify", "--quiet", "HEAD"], check=False).returncode != 0:
            run(["git", "-C", str(d), "commit", "-q", "-m", "Erster Stand"])
        res = run(["gh", "repo", "create", name, "--private", "--source", str(d),
                   "--remote", "origin", "--push"], check=False)
        if res.returncode != 0:
            self.log(f"{d.name}: Repo anlegen fehlgeschlagen: {res.stderr.strip()[-300:]}")
            return
        self.log(f"{d.name}: privates Repo {name} angelegt und gepusht")

    def run_once(self):
        if run(["gh", "auth", "status"], check=False).returncode != 0:
            self.log("gh ist nicht angemeldet - nichts getan")
            return 1
        state = self.load()
        local = {}
        for d in self.folders():
            full = self.origin(d) if (d / ".git").exists() else None
            if full:
                local[full] = d
            else:
                self.publish(d, state)
                full = self.origin(d) if (d / ".git").exists() else None
                if full:
                    local[full] = d
        seen = set(state["seen"])
        gone = set(state["gone"]) | (seen - set(local))
        state["gone"] = sorted(gone - set(local))
        state["seen"] = sorted(set(local))
        res = run(["gh", "repo", "list", "--limit", "500", "--json",
                   "name,nameWithOwner,isArchived,url"], check=False)
        if res.returncode == 0:
            todo = plan_clone(json.loads(res.stdout), set(local), set(state["gone"]))
            for r in todo[:MAX_CLONE_PER_RUN]:
                dest = self.root / repo_name(r["name"])
                if dest.exists():
                    continue
                c = run(["gh", "repo", "clone", r["nameWithOwner"], str(dest), "--", "--quiet"], check=False)
                if c.returncode == 0:
                    self.log(f"{r['nameWithOwner']}: nach {dest.name} geklont")
                    state["seen"] = sorted(set(state["seen"]) | {r["nameWithOwner"].lower()})
                else:
                    self.log(f"{r['nameWithOwner']}: Klonen fehlgeschlagen: {c.stderr.strip()[-300:]}")
        self.save(state)
        return 0


def main(argv):
    global DROSSEL
    if len(argv) != 2:
        print("usage: projekt_sync.py SYNC_FOLDER", file=sys.stderr)
        return 2
    sync = Sync(argv[1])
    lock = sync.meta / "lock"
    try:
        if time.time() - lock.stat().st_mtime > 3 * 3600:
            lock.unlink()  # liegengeblieben nach Absturz
    except OSError:
        pass
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return 0  # ein anderer Lauf ist noch dran
    os.close(fd)
    try:
        DROSSEL = Drossel()
        return sync.run_once()
    finally:
        lock.unlink()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
