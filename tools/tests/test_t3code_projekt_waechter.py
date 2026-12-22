"""Tests fuer ansible/roles/t3code/files/t3code_projekt_waechter.py (nur Beispielwerte)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ansible" / "roles" / "t3code" / "files"))

import t3code_projekt_waechter as w  # noqa: E402

BASE = "/home/t3/projekte"
A, B, C = f"{BASE}/alpha", f"{BASE}/beta", f"{BASE}/gamma"


def run_plan(projects, state, remotes=(), existing=None, now=10_000):
    existing = set(existing if existing is not None else (projects or {}))
    return w.plan(projects, state, lambda r: r in remotes, lambda r: r in existing, now, BASE)


def test_neues_projekt_ohne_remote_wird_angelegt():
    create, push, archive, _ = run_plan({A: "alpha"}, {"repos": {}})
    assert (create, push, archive) == ([A], [], [])


def test_projekt_mit_remote_bleibt_unberuehrt():
    create, push, archive, _ = run_plan({A: "alpha"}, {"repos": {}}, remotes={A})
    assert (create, push, archive) == ([], [], [])


def test_nur_direkt_unter_projekte():
    projects = {"/home/t3/anderswo": "x", f"{A}/unter": "y", "/home/t3/projekte-x/z": "z"}
    create, _, _, _ = run_plan(projects, {"repos": {}})
    assert create == []


def test_eigenes_repo_wird_gepusht():
    state = {"repos": {A: {"repo": "o/alpha", "key_id": 1, "name": "alpha"}}}
    create, push, archive, _ = run_plan({A: "alpha"}, state, remotes={A})
    assert (create, push, archive) == ([], [A], [])


def test_archiv_erst_nach_schonfrist():
    state = {"repos": {A: {"repo": "o/alpha", "key_id": 1, "name": "alpha"}}}
    _, _, archive, missing = run_plan({}, state, now=1000)
    assert archive == [] and missing == {A: 1000}
    state["missing_since"] = missing
    _, _, archive, _ = run_plan({}, state, now=1000 + w.GRACE_SECONDS)
    assert archive == [A]


def test_ordner_wieder_da_setzt_schonfrist_zurueck():
    state = {"repos": {A: {"repo": "o/alpha", "key_id": 1, "name": "alpha"}}, "missing_since": {A: 5}}
    _, push, archive, missing = run_plan({A: "alpha"}, state, remotes={A})
    assert push == [A] and archive == [] and missing == {}


def test_geloeschter_ordner_zaehlt_als_weg():
    state = {"repos": {A: {"repo": "o/alpha", "key_id": 1, "name": "alpha"}}, "missing_since": {A: 0}}
    _, _, archive, _ = run_plan({A: "alpha"}, state, existing=set(), now=w.GRACE_SECONDS)
    assert archive == [A]


def test_unlesbare_datenbank_archiviert_nie():
    state = {"repos": {A: {"repo": "o/a", "key_id": 1, "name": "a"}, B: {"repo": "o/b", "key_id": 2, "name": "b"}},
             "missing_since": {A: 0, B: 0}}
    create, push, archive, _ = run_plan(None, state, existing={A}, now=10 ** 9)
    assert (create, push, archive) == ([], [A], [])


def test_hoechstens_zwei_archivierungen_pro_lauf():
    repos = {r: {"repo": "o/x", "key_id": 1, "name": "x"} for r in (A, B, C)}
    state = {"repos": repos, "missing_since": {A: 0, B: 0, C: 0}}
    _, _, archive, _ = run_plan({}, state, now=10 ** 9)
    assert len(archive) == w.MAX_ARCHIVE_PER_RUN == 2


def test_repo_name():
    assert w.repo_name(f"{BASE}/Mein Projekt!") == "Mein-Projekt"
    assert w.repo_name(f"{BASE}/a.b_c-d") == "a.b_c-d"
    assert w.repo_name(f"{BASE}/...") == ""


def test_pushed_count():
    out = "To git@github-x:o/x.git\n=\trefs/heads/main:refs/heads/main\t[up to date]\n" \
          " \trefs/heads/dev:refs/heads/dev\t1111111..2222222\n*\trefs/heads/neu:refs/heads/neu\t[new branch]\nDone\n"
    assert w.pushed_count(out) == 2


def test_t3_projects_liest_nur_aktive(tmp_path):
    db = tmp_path / "state.sqlite"
    con = sqlite3.connect(db)
    con.execute("create table projection_projects (workspace_root text, title text, deleted_at text)")
    con.executemany("insert into projection_projects values (?,?,?)",
                    [(A, "alpha", None), (B, "beta", "2020-01-01T00:00:00Z")])
    con.commit()
    con.close()
    assert w.t3_projects(db) == {A: "alpha"}


def test_t3_projects_ohne_tabelle_ist_none(tmp_path):
    db = tmp_path / "leer.sqlite"
    sqlite3.connect(db).close()
    assert w.t3_projects(db) is None


def test_remote_repo_aus_urls():
    assert w.remote_repo("git@github-ki:Owner/Repo.git") == "owner/repo"
    assert w.remote_repo("git@github.com:owner/repo") == "owner/repo"
    assert w.remote_repo("https://github.com/owner/repo.git\n") == "owner/repo"
    assert w.remote_repo("https://gitlab.com/owner/repo.git") is None


def _r(name, private=True, archived=False):
    return {"name": name, "full_name": f"owner/{name}", "private": private, "archived": archived,
            "owner": {"login": "owner"}}


def test_plan_clone_nur_fehlende_private():
    repos = [_r("neu"), _r("da"), _r("oeffentlich", private=False), _r("alt", archived=True),
             _r("entfernt")]
    todo = w.plan_clone(repos, {"owner/da"}, {"owner/entfernt"})
    assert [r["name"] for r in todo] == ["neu"]


def test_vorspulen_nur_wenn_nichts_offen():
    assert w.ff_decision(dirty=False, ahead=0, behind=2)
    assert not w.ff_decision(dirty=True, ahead=0, behind=2)
    assert not w.ff_decision(dirty=False, ahead=1, behind=2)
    assert not w.ff_decision(dirty=False, ahead=0, behind=0)
