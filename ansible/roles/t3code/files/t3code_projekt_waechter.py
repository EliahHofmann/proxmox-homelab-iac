#!/usr/bin/env python3
"""Projekt-Waechter fuer t3code (laeuft als root, per Timer).

Neues T3-Projekt unter PROJEKTE ohne Git-Remote:
  privates GitHub-Repo anlegen, eigenen Deploy-Key nur fuer dieses Repo
  erzeugen und eintragen, Remote setzen.
Jeder Lauf: committete Branches der eigenen Repos zu GitHub pushen
  (nie --force; abgelehnte Pushes werden nur protokolliert).
Projekt in T3 entfernt oder Ordner geloescht:
  Repo auf GitHub ARCHIVIEREN (umkehrbar), Deploy-Key entfernen.
  Endgueltig geloescht wird nie.

Der GitHub-Token liegt nur fuer root lesbar; die Agenten (Benutzer t3)
kommen nicht an ihn heran.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

USER = "t3"
HOME = Path("/home/t3")
PROJEKTE = HOME / "projekte"
T3_DB = HOME / ".t3/userdata/statev2.sqlite"
SSH_DIR = HOME / ".ssh"
TOKEN_FILE = Path("/etc/t3code-waechter/github-token")
STATE_FILE = Path("/var/lib/t3code-waechter/state.json")
API = "https://api.github.com"
# Hoechstens so viele Archivierungen pro Lauf: schuetzt vor Massen-Archivierung,
# falls die T3-Datenbank einmal leer oder kaputt gelesen wird
MAX_ARCHIVE_PER_RUN = 2
# Ordner muss so lange fehlen, bevor archiviert wird (Umbenennen, Verschieben)
GRACE_SECONDS = 600


def log(msg):
    print(msg, flush=True)


def repo_name(path):
    """GitHub-tauglicher Name aus dem Ordnernamen."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(path).name).strip("-.")
    return name[:100]


def t3_projects(db_path=T3_DB):
    """Aktive T3-Projekte: {workspace_root: title}. None, wenn nicht lesbar."""
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        rows = con.execute(
            "select workspace_root, title from projection_projects where deleted_at is null"
        ).fetchall()
        con.close()
    except sqlite3.Error as exc:
        log(f"T3-Datenbank nicht lesbar: {exc}")
        return None
    return {r[0]: r[1] for r in rows}


def plan(projects, state, has_remote, exists, now, projekte=PROJEKTE):
    """Was ist zu tun? Reine Funktion, damit sie testbar ist.

    projects: {workspace_root: title} aus T3 (None = unbekannt)
    state: {"repos": {root: {...}}} bisheriger Stand
    has_remote(root) -> bool, exists(root) -> bool
    Rueckgabe: (create, push, archive, missing_since)
    """
    tracked = state.get("repos", {})
    create, push, archive = [], [], []
    missing = dict(state.get("missing_since", {}))
    if projects is None:
        # Ohne verlaessliche Projektliste nur pushen, nie anlegen oder archivieren
        return [], [r for r in tracked if exists(r)], [], missing
    base = str(projekte).rstrip("/") + "/"
    for root in sorted(projects):
        if not root.startswith(base) or "/" in root[len(base):].strip("/"):
            continue
        if root in tracked or not exists(root):
            continue
        if not has_remote(root):
            create.append(root)
    for root in sorted(tracked):
        gone = root not in projects or not exists(root)
        if not gone:
            missing.pop(root, None)
            push.append(root)
            continue
        first = missing.setdefault(root, now)
        if now - first >= GRACE_SECONDS:
            archive.append(root)
    return create, push, archive[:MAX_ARCHIVE_PER_RUN], missing


def as_t3(args, cwd=None, check=True):
    env = {"HOME": str(HOME), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
    return subprocess.run(
        ["/usr/sbin/runuser", "-u", USER, "--"] + args,
        cwd=cwd, env=env, check=check, capture_output=True, text=True, timeout=300,
    )


def git(root, *args, check=True):
    return as_t3(["git", "-C", root] + list(args), check=check)


def has_remote(root):
    return bool(git(root, "remote", check=False).stdout.strip())


def has_commits(root):
    return git(root, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode == 0


class GitHub:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, body=None):
        req = urllib.request.Request(
            API + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "t3code-projekt-waechter",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                return resp.status, json.loads(data) if data else None
        except urllib.error.HTTPError as exc:
            return exc.code, None


SSH_BLOCK = "# waechter:{name}\nHost github-{name}\n  HostName github.com\n  User git\n  IdentityFile ~/.ssh/id_gh_{name}\n  IdentitiesOnly yes\n# /waechter:{name}\n"

# Laeuft als t3, nie als root: ~/.ssh gehoert t3, ein Agent koennte dort einen
# Symlink auf eine Systemdatei legen. Als t3 kann er sich damit nur selbst schaden.
SSH_CONFIG_EDIT = r"""
import os, re, sys
name, present = sys.argv[1], sys.argv[2] == "1"
cfg = os.path.expanduser("~/.ssh/config")
text = open(cfg).read() if os.path.exists(cfg) else ""
text = re.sub(r"# waechter:" + re.escape(name) + r"\n.*?# /waechter:" + re.escape(name) + r"\n", "", text, flags=re.S)
if present:
    text += sys.argv[3]
fd = os.open(cfg, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(text)
os.chmod(cfg, 0o600)
"""


def ssh_config_set(name, present):
    as_t3(["python3", "-c", SSH_CONFIG_EDIT, name, "1" if present else "0", SSH_BLOCK.format(name=name)])


def read_pub(name):
    return as_t3(["cat", f"{SSH_DIR}/id_gh_{name}.pub"]).stdout.strip()


def remove_key_files(name):
    as_t3(["rm", "-f", f"{SSH_DIR}/id_gh_{name}", f"{SSH_DIR}/id_gh_{name}.pub"])


def create_repo(gh, owner, root, state):
    name = repo_name(root)
    if not name:
        log(f"{root}: kein gueltiger Repo-Name, uebersprungen")
        return
    status, _ = gh.call("GET", f"/repos/{owner}/{name}")
    if status == 200:
        log(f"{root}: Repo {owner}/{name} gibt es schon, nichts angelegt")
        return
    status, data = gh.call("POST", "/user/repos", {
        "name": name, "private": True, "auto_init": False,
        "description": "Angelegt vom t3code-Projekt-Waechter",
    })
    if status != 201 or not data or not data.get("private"):
        log(f"{root}: Repo anlegen fehlgeschlagen (HTTP {status})")
        return
    key = f"{SSH_DIR}/id_gh_{name}"
    if as_t3(["test", "-e", key], check=False).returncode != 0:
        as_t3(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"t3code deploy {name}", "-f", key])
    pub = read_pub(name)
    if not pub.startswith("ssh-ed25519 "):
        log(f"{root}: oeffentlicher Schluessel unbrauchbar, nichts eingetragen")
        return
    status, kdata = gh.call("POST", f"/repos/{owner}/{name}/keys", {
        "title": "t3code (Projekt-Waechter)", "key": pub, "read_only": False,
    })
    if status != 201:
        log(f"{root}: Deploy-Key eintragen fehlgeschlagen (HTTP {status})")
        return
    ssh_config_set(name, True)
    git(root, "remote", "add", "origin", f"git@github-{name}:{owner}/{name}.git")
    state.setdefault("repos", {})[root] = {"repo": f"{owner}/{name}", "key_id": kdata["id"], "name": name}
    log(f"{root}: privates Repo {owner}/{name} angelegt")


def push_repo(root):
    if not has_commits(root):
        return
    res = git(root, "push", "--all", "--porcelain", "origin", check=False)
    if res.returncode != 0:
        log(f"{root}: Push abgelehnt oder fehlgeschlagen: {res.stderr.strip()[-300:]}")
        return
    n = pushed_count(res.stdout)
    if n:
        log(f"{root}: {n} Branch(es) gepusht")


def pushed_count(porcelain):
    """Zeilen von 'git push --porcelain' mit neuem oder vorgerueckten Branch."""
    return sum(1 for line in porcelain.splitlines() if "\t" in line and line[:1] in (" ", "*"))


def archive_repo(gh, root, info, state):
    repo = info["repo"]
    status, _ = gh.call("PATCH", f"/repos/{repo}", {"archived": True})
    if status not in (200, 404):
        log(f"{root}: Archivieren von {repo} fehlgeschlagen (HTTP {status})")
        return
    gh.call("DELETE", f"/repos/{repo}/keys/{info['key_id']}")
    ssh_config_set(info["name"], False)
    remove_key_files(info["name"])
    state["repos"].pop(root, None)
    state.get("missing_since", {}).pop(root, None)
    log(f"{root}: {repo} archiviert (umkehrbar in den GitHub-Einstellungen)")


def load_state():
    try:
        return json.loads(STATE_FILE.read_text())
    except (OSError, ValueError):
        return {"repos": {}, "missing_since": {}}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(STATE_FILE)


def main():
    if not TOKEN_FILE.exists() or not TOKEN_FILE.read_text().strip():
        log("Kein GitHub-Token, Waechter macht nichts")
        return 0
    gh = GitHub(TOKEN_FILE.read_text().strip())
    status, me = gh.call("GET", "/user")
    if status != 200:
        log(f"GitHub-Token ungueltig (HTTP {status})")
        return 1
    state = load_state()
    create, push, archive, missing = plan(
        t3_projects(), state, has_remote, os.path.isdir, int(time.time()))
    state["missing_since"] = missing
    for root in create:
        create_repo(gh, me["login"], root, state)
        save_state(state)
    for root in push + [r for r in create if r in state.get("repos", {})]:
        push_repo(root)
    for root in archive:
        archive_repo(gh, root, state["repos"][root], state)
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
