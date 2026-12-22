#!/usr/bin/env python3
"""Projekt-Waechter fuer t3code (laeuft als root, per Timer).

Neues T3-Projekt unter PROJEKTE ohne Git-Remote:
  privates GitHub-Repo anlegen, eigenen Deploy-Key nur fuer dieses Repo
  erzeugen und eintragen, Remote setzen.
Jeder Lauf: committete Branches der eigenen Repos zu GitHub pushen
  (nie --force; abgelehnte Pushes werden nur protokolliert).
Jedes private Repo des Kontos, das hier fehlt (z. B. am PC oder Laptop angelegt):
  eigenen Deploy-Key eintragen, nach PROJEKTE klonen, in T3 als Projekt anlegen.
Jeder Lauf: eigene Repos holen und vorspulen, wenn dort nichts offen ist
  (nur fast-forward, nie bei uncommitteten Aenderungen oder eigenen Commits).
Projekt in T3 entfernt oder Ordner geloescht:
  hier angelegtes Repo auf GitHub ARCHIVIEREN (umkehrbar), Deploy-Key entfernen.
  Geklonte Repos werden nicht archiviert (sie gehoeren auch PC/Laptop), nur der
  Deploy-Key kommt weg und das Repo wird hier nicht wieder geklont.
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
DROSSEL = "/usr/local/sbin/t3code-ssh-drossel"
# Hoechstens so viele Archivierungen pro Lauf: schuetzt vor Massen-Archivierung,
# falls die T3-Datenbank einmal leer oder kaputt gelesen wird
MAX_ARCHIVE_PER_RUN = 2
# Ordner muss so lange fehlen, bevor archiviert wird (Umbenennen, Verschieben)
GRACE_SECONDS = 600
# Neue Klone pro Lauf (Leitung ist langsam, der Timer laeuft alle 2 min)
MAX_CLONE_PER_RUN = 2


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


def remote_repo(url):
    """'owner/name' aus einer GitHub-Remote-URL (SSH-Alias, git@ oder https), sonst None."""
    m = re.match(r"^(?:git@[^:]+:|ssh://git@[^/]+/|https://github\.com/)([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return m.group(1).lower() if m else None


def plan_clone(account_repos, local, ignored):
    """Welche Repos des Kontos fehlen hier? Reine Funktion.

    account_repos: Liste von GitHub-Repo-Objekten, local: Menge 'owner/name' (klein),
    ignored: Menge 'owner/name', die hier bewusst entfernt wurden.
    """
    out = []
    for r in account_repos:
        full = r["full_name"].lower()
        if r.get("archived") or not r.get("private") or full in local or full in ignored:
            continue
        if not repo_name(r["name"]):
            continue
        out.append(r)
    return sorted(out, key=lambda r: r["full_name"].lower())


def ff_decision(dirty, ahead, behind):
    """Darf vorgespult werden? Nur sauber, ohne eigene Commits und wenn etwas neu ist."""
    return not dirty and ahead == 0 and behind > 0


def as_t3(args, cwd=None, check=True):
    env = {"HOME": str(HOME), "PATH": f"{HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
           # Jeder Git-Transfer gedrosselt: 250 KB/s runter, 100 KB/s hoch
           "GIT_SSH_COMMAND": f"ssh -o ProxyCommand='{DROSSEL} %h %p 250000 100000'"}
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


def origin_of(root):
    res = git(root, "remote", "get-url", "origin", check=False)
    return remote_repo(res.stdout) if res.returncode == 0 else None


def local_repos():
    """{'owner/name': root} fuer alle Ordner in PROJEKTE mit GitHub-Remote."""
    out = {}
    for d in sorted(PROJEKTE.iterdir()) if PROJEKTE.is_dir() else []:
        if d.is_dir() and (d / ".git").exists():
            full = origin_of(str(d))
            if full:
                out[full] = str(d)
    return out


def account_repos(gh):
    repos, page = [], 1
    while page <= 10:
        status, data = gh.call("GET", f"/user/repos?affiliation=owner&per_page=100&page={page}")
        if status != 200 or data is None:
            return None
        repos += data
        if len(data) < 100:
            break
        page += 1
    return repos


def add_deploy_key(gh, owner, name, title):
    key = f"{SSH_DIR}/id_gh_{name}"
    if as_t3(["test", "-e", key], check=False).returncode != 0:
        as_t3(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", f"t3code deploy {name}", "-f", key])
    pub = read_pub(name)
    if not pub.startswith("ssh-ed25519 "):
        return None
    status, kdata = gh.call("POST", f"/repos/{owner}/{name}/keys", {
        "title": title, "key": pub, "read_only": False,
    })
    if status != 201:
        return None
    ssh_config_set(name, True)
    return kdata["id"]


def clone_repo(gh, repo, state):
    owner, name = repo["owner"]["login"], repo["name"]
    alias = repo_name(name)
    dest = PROJEKTE / alias
    if dest.exists():
        log(f"{dest}: Ordner gibt es schon, {repo['full_name']} nicht geklont")
        return
    key_id = add_deploy_key(gh, owner, name, "t3code (Projekt-Waechter, geklont)")
    if key_id is None:
        log(f"{repo['full_name']}: Deploy-Key eintragen fehlgeschlagen, nicht geklont")
        return
    res = as_t3(["git", "clone", "--quiet", f"git@github-{alias}:{owner}/{name}.git", str(dest)], check=False)
    if res.returncode != 0:
        log(f"{repo['full_name']}: Klonen fehlgeschlagen: {res.stderr.strip()[-300:]}")
        gh.call("DELETE", f"/repos/{owner}/{name}/keys/{key_id}")
        ssh_config_set(alias, False)
        remove_key_files(alias)
        return
    as_t3(["t3", "project", "add", "--title", name, str(dest)], check=False)
    state.setdefault("repos", {})[str(dest)] = {
        "repo": f"{owner}/{name}", "key_id": key_id, "name": alias, "origin": "cloned"}
    log(f"{repo['full_name']}: nach {dest} geklont und in T3 angelegt")


def pull_repo(root):
    """Holen und vorspulen, nur wenn hier nichts offen ist."""
    if git(root, "fetch", "--quiet", "--prune", "origin", check=False).returncode != 0:
        log(f"{root}: Holen fehlgeschlagen")
        return
    if git(root, "rev-parse", "--abbrev-ref", "@{u}", check=False).returncode != 0:
        return
    dirty = bool(git(root, "status", "--porcelain", check=False).stdout.strip())
    counts = git(root, "rev-list", "--left-right", "--count", "HEAD...@{u}", check=False).stdout.split()
    if len(counts) != 2:
        return
    ahead, behind = int(counts[0]), int(counts[1])
    if ff_decision(dirty, ahead, behind):
        if git(root, "merge", "--ff-only", "--quiet", "@{u}", check=False).returncode == 0:
            log(f"{root}: {behind} Commit(s) von GitHub uebernommen")
    elif behind and (dirty or ahead):
        log(f"{root}: GitHub ist weiter, hier ist aber etwas offen - nicht vorgespult")


def release_repo(gh, root, info, state):
    """Geklontes Repo hier entfernt: Key weg, nicht wieder klonen, nichts archivieren."""
    if info.get("key_id"):
        gh.call("DELETE", f"/repos/{info['repo']}/keys/{info['key_id']}")
    ssh_config_set(info["name"], False)
    remove_key_files(info["name"])
    state["repos"].pop(root, None)
    state.get("missing_since", {}).pop(root, None)
    state.setdefault("ignored", [])
    if info["repo"].lower() not in state["ignored"]:
        state["ignored"].append(info["repo"].lower())
    log(f"{root}: hier entfernt, {info['repo']} wird nicht wieder geklont (GitHub unveraendert)")


def adopt_existing(state, projects):
    """Schon vorhandene T3-Projekte mit GitHub-Remote (von Hand eingerichtet) uebernehmen."""
    tracked = state.setdefault("repos", {})
    for full, root in local_repos().items():
        if root not in tracked and root in projects:
            alias = None
            url = git(root, "remote", "get-url", "origin", check=False).stdout.strip()
            m = re.match(r"^git@github-([^:]+):", url)
            alias = m.group(1) if m else repo_name(full.split("/")[1])
            tracked[root] = {"repo": full, "key_id": None, "name": alias, "origin": "adopted"}
            log(f"{root}: als {full} uebernommen")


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
    projects = t3_projects()
    if projects is not None:
        adopt_existing(state, projects)
    create, push, archive, missing = plan(
        projects, state, has_remote, os.path.isdir, int(time.time()))
    state["missing_since"] = missing
    for root in create:
        create_repo(gh, me["login"], root, state)
        save_state(state)
    for root in push:
        pull_repo(root)
    for root in push + [r for r in create if r in state.get("repos", {})]:
        push_repo(root)
    for root in archive:
        info = state["repos"][root]
        if info.get("origin") in ("cloned", "adopted"):
            release_repo(gh, root, info, state)
        else:
            archive_repo(gh, root, info, state)
    save_state(state)
    if projects is not None:
        repos = account_repos(gh)
        if repos is not None:
            todo = plan_clone(repos, set(local_repos()), set(state.get("ignored", [])))
            for repo in todo[:MAX_CLONE_PER_RUN]:
                clone_repo(gh, repo, state)
                save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
