"""Tests fuer tools/projekt-sync/projekt_sync.py (nur Beispielwerte)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "projekt-sync"))

import projekt_sync as s  # noqa: E402

NOW = 1_000_000


def test_geheimes_wird_erkannt():
    for f in [".env", "app/.env.local", "certs/server.pem", "id_ed25519", "deploy.key",
              "terraform.tfstate", "passwort.txt", "User API Token.txt", "credentials.json",
              "secrets.yaml", "TOKEN"]:
        assert s.is_secret(f), f


def test_normaler_code_ist_nicht_geheim():
    for f in ["src/tokenizer.py", "auth/password_reset.py", ".env.example", "README.md",
              "secret_santa/app.js", "keyboard.css", "docs/api-key-rotation.md"]:
        assert not s.is_secret(f), f


def test_pruefung_vor_dem_hochladen():
    ok = [("main.py", 100, NOW - 600)]
    assert s.check_files(ok, NOW) is None
    assert s.check_files([], NOW) == "noch leer"
    assert "geheim" in s.check_files(ok + [(".env", 10, NOW - 600)], NOW)
    assert "50 MB" in s.check_files([("video.mp4", 60 * 1024 * 1024, NOW - 600)], NOW)
    many = [(f"f{i}", 40 * 1024 * 1024, NOW - 600) for i in range(6)]
    assert "200 MB" in s.check_files(many, NOW)
    assert s.check_files([("main.py", 100, NOW - 10)], NOW) == "wird gerade bearbeitet"


def test_klonen_nur_was_fehlt():
    repos = [
        {"name": "neu", "nameWithOwner": "Owner/neu", "isArchived": False},
        {"name": "da", "nameWithOwner": "Owner/da", "isArchived": False},
        {"name": "alt", "nameWithOwner": "Owner/alt", "isArchived": True},
        {"name": "weg", "nameWithOwner": "Owner/weg", "isArchived": False},
    ]
    todo = s.plan_clone(repos, {"owner/da"}, {"owner/weg"})
    assert [r["name"] for r in todo] == ["neu"]


def test_remote_repo():
    assert s.remote_repo("https://github.com/Owner/Repo.git") == "owner/repo"
    assert s.remote_repo("git@github.com:owner/repo.git") == "owner/repo"
