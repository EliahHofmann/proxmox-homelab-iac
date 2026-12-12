"""Prueft, dass Renovate jede fest eingetragene Version im Repo findet.

Faellt ein neues image:-Feld oder eine *_version-Variable durchs Raster,
wuerde sie nie aktualisiert - ohne dass es jemand merkt.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((ROOT / "renovate.json").read_text(encoding="utf-8"))

# Lokal gebaute Images, keine Registry
IGNORED_IMAGES = ("paperless-proton-bridge:local", "halcyon")
IGNORED_VERSIONS = ("halcyon_version",)


def managers():
    for m in CONFIG["customManagers"]:
        files = [re.compile(p.strip("/")) for p in m["managerFilePatterns"]]
        rx = [re.compile(s.replace("(?<", "(?P<")) for s in m["matchStrings"]]
        yield files, rx


def repo_files():
    for p in ROOT.rglob("*"):
        if p.is_file() and ".git" not in p.parts:
            yield p.relative_to(ROOT).as_posix()


def matches():
    """Alle Treffer als (datei, match)."""
    found = []
    all_files = list(repo_files())
    for files, rx in managers():
        for rel in all_files:
            if any(f.search(rel) for f in files):
                text = (ROOT / rel).read_text(encoding="utf-8")
                for r in rx:
                    found += [(rel, m) for m in r.finditer(text)]
    return found


def matched_spans():
    spans = {}
    for rel, m in matches():
        spans.setdefault(rel, []).append(m.span())
    return spans


def line_is_matched(rel, offset, spans):
    return any(a <= offset < b for a, b in spans.get(rel, []))


def line_offsets(rel, pattern):
    text = (ROOT / rel).read_text(encoding="utf-8")
    pos = 0
    for n, line in enumerate(text.splitlines(keepends=True), 1):
        m = re.match(pattern, line)
        if m:
            yield n, line.strip(), pos + m.start(1)
        pos += len(line)


def test_every_image_line_is_detected_or_ignored():
    spans = matched_spans()
    missed = []
    for rel in repo_files():
        if not re.search(r"^ansible/roles/[^/]+/templates/[^/]*compose[^/]*\.j2$", rel):
            continue
        for n, line, off in line_offsets(rel, r"^\s*(image:)"):
            if "{{" in line or any(i in line for i in IGNORED_IMAGES):
                continue
            if not line_is_matched(rel, off, spans):
                missed.append(f"{rel}:{n}: {line}")
    assert not missed, "Renovate findet diese Images nicht:\n" + "\n".join(missed)


def test_every_version_default_has_renovate_comment():
    spans = matched_spans()
    missed = []
    for rel in repo_files():
        if not re.search(r"^ansible/roles/[^/]+/defaults/main\.yml$", rel):
            continue
        for n, line, off in line_offsets(rel, r"^([a-z_]+_version):"):
            if line.split(":")[0] in IGNORED_VERSIONS:
                continue
            if not line_is_matched(rel, off, spans):
                missed.append(f"{rel}:{n}: {line}")
    assert not missed, "Ohne '# renovate:'-Kommentar:\n" + "\n".join(missed)


# Nur die Namen: die Versionen aendert Renovate selbst, sonst bricht jeder
# Update-PR an diesem Test.
EXPECTED = {
    "grafana/loki",
    "nginx",
    "prom/prometheus",
    "prom/alertmanager",
    "prom/blackbox-exporter",
    "prom/node-exporter",
    "prompve/prometheus-pve-exporter",
    "grafana/grafana",
    "traefik",
    "favonia/cloudflare-ddns",
    "mariadb",
    "fireflyiii/core",
    "fireflyiii/data-importer",
    "binwiederhier/ntfy",
    "docker.io/library/redis",
    "docker.io/library/postgres",
    "docker.io/valkey/valkey",
    "ghcr.io/immich-app/postgres",
    "collabora/code",
    "vaultwarden/server",
    "cloudflare/cloudflared",
    "adguard/adguardhome",
    "ghcr.io/immich-app/immich-server",
    "ghcr.io/paperless-ngx/paperless-ngx",
    "jellyfin/jellyfin",
    "tailscale/tailscale",
}


def test_expected_dependencies():
    disabled = {n for r in CONFIG["packageRules"] if r.get("enabled") is False
                for n in r.get("matchPackageNames", [])}
    found = {(m["depName"], m["currentValue"]) for rel, m in matches()
             if m["depName"] not in disabled}
    assert {name for name, _ in found} == EXPECTED
    # Jede gefundene Version ist fest gepinnt, kein leerer Wert und kein "latest"
    assert all(v and v != "latest" for _, v in found), sorted(found)
    assert "paperless-proton-bridge" in disabled
    digests = {m["depName"] for rel, m in matches() if m.groupdict().get("currentDigest")}
    assert {"docker.io/valkey/valkey", "ghcr.io/immich-app/postgres"} <= digests


def test_patch_automerge_minor_major_never():
    rules = CONFIG["packageRules"]
    auto = [r for r in rules if r.get("automerge") is True]
    assert auto, "keine Automerge-Regel"
    for r in auto:
        assert set(r.get("matchUpdateTypes", [])) <= {"patch", "digest"}, r
        assert r.get("matchUpdateTypes"), "Automerge ohne matchUpdateTypes gilt fuer alles"
    assert CONFIG.get("automerge") is not True
    # Einmal pro Woche, Nacht auf Sonntag 1-5 Uhr: jeder Renovate-Lauf belegt den
    # einzigen Runner, jede Nacht staute das die eigenen Deploys
    assert CONFIG["schedule"] == ["* 1-4 * * 0"]
    assert CONFIG["timezone"] == "Europe/Berlin" or ":timezone(Europe/Berlin)" in CONFIG["extends"]


def regex_werte(obj, schluessel=""):
    """Alle Werte, die Renovate als Regex liest: matchStrings und /.../-Muster."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from regex_werte(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from regex_werte(v, schluessel)
    elif isinstance(obj, str):
        if schluessel == "matchStrings" or (len(obj) > 2 and obj.startswith("/") and obj.endswith("/")):
            yield schluessel, obj


def test_keine_lookarounds_fuer_re2():
    # Renovate prueft Muster mit RE2: Lookaheads/-behinds und Rueckverweise machen
    # die ganze Konfiguration ungueltig, Renovate stellt dann alle PRs ein.
    verboten = ("(?!", "(?=", "(?<!", "(?<=", "\\1")
    werte = list(regex_werte(CONFIG))
    assert werte, "keine Regex-Werte gefunden"
    for k, muster in werte:
        assert not any(v in muster for v in verboten), f"{k}: {muster}"


def test_ignorepaths_ist_bewusst_gesetzt():
    # Explicit empty list: replaces the config:recommended defaults
    # (**/tests/**, **/vendor/** ...), so Renovate scans every file this test
    # checks. Any entry added here must be a deliberate decision.
    assert CONFIG["ignorePaths"] == []


def regel_fuer(paket):
    return [r for r in CONFIG["packageRules"] if paket in r.get("matchPackageNames", [])]


def test_automerge_fenster_deckt_die_ganze_nacht():
    # Mit nur einer Stunde schaffte Renovate hoechstens einen Merge pro Nacht,
    # die Patch-PRs stauten sich ueber Tage.
    assert CONFIG["automergeSchedule"] == CONFIG["schedule"]


def test_neu_aufbauen_nur_bei_konflikt():
    # Sonst baut jede Aenderung an main alle offenen Update-PRs neu auf, und jeder
    # Neuaufbau startet die ganze Pipeline (2026-12-07: 10 PRs, Stunden Stau)
    assert CONFIG["rebaseWhen"] == "conflicted"


def test_sicherheitsupdates_warten_nicht_auf_das_wochenfenster():
    assert CONFIG["vulnerabilityAlerts"]["schedule"] == ["at any time"]
    assert CONFIG["vulnerabilityAlerts"]["automergeSchedule"] == ["at any time"]
    # Im Wochenfenster muessen alle Dienst-Branches Platz haben, sonst staut es sich
    assert CONFIG["prHourlyLimit"] >= 4


def test_mariadb_bleibt_auf_der_lts_reihe():
    # 11.8 ist LTS bis Juni 2028; 12.x/13.x sind kurzlebige Reihen.
    regeln = regel_fuer("mariadb")
    assert [r["allowedVersions"] for r in regeln if "allowedVersions" in r] == ["<11.9"]


def test_paperless_postgres_hoechstens_18():
    regeln = regel_fuer("docker.io/library/postgres")
    assert [r["allowedVersions"] for r in regeln if "allowedVersions" in r] == ["<19"]
