"""Tests fuer tools/domain/domain_wache.py (eingespielte Antworten, nur Beispielwerte)."""
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "domain"))

import domain_wache as dw  # noqa: E402

DOMAIN = "example.org"
EXPECTED = yaml.safe_load(dw.DEFAULT_EXPECTED.read_text(encoding="utf-8"))
GUT = {
    ("example.org", "NS"): ["iris.ns.cloudflare.com", "maxim.ns.cloudflare.com"],
    ("example.org", "MX"): ["10 mail.protonmail.ch", "20 mailsec.protonmail.ch"],
    ("example.org", "TXT"): ["protonmail-verification=abc", "v=spf1 include:_spf.protonmail.ch ~all"],
    ("_dmarc.example.org", "TXT"): ["v=DMARC1; p=quarantine; pct=100; rua=mailto:dmarc-berichte@example.org"],
    ("example.org", "CAA"): ['0 issue "letsencrypt.org"', '0 issuewild "letsencrypt.org"'],
}


def resolver(overrides=None):
    data = {**GUT, **(overrides or {})}

    def resolve(name, rtype):
        value = data[(name, rtype)]
        if isinstance(value, Exception):
            raise value
        return value
    return resolve


def probe_ok(host):
    return 302, 80.0


def run(overrides=None, hosts=("wolke",), probe=probe_ok, expected=EXPECTED):
    return dw.check(DOMAIN, list(hosts), expected, resolver(overrides), probe)


def test_soll_gleich_ist_keine_meldung():
    assert run() == []


def test_falscher_nameserver():
    out = run({("example.org", "NS"): ["evil.example.net"]})
    assert len(out) == 1 and out[0].startswith("NS:")


def test_mx_geaendert():
    assert any(m.startswith("MX:") for m in run({("example.org", "MX"): ["10 mx.example.net"]}))


def test_spf_weicher_oder_doppelt():
    assert run({("example.org", "TXT"): ["v=spf1 +all"]})
    zwei = ["v=spf1 include:_spf.protonmail.ch ~all", "v=spf1 -all"]
    assert run({("example.org", "TXT"): zwei})


def test_dmarc_ohne_berichtadresse():
    out = run({("_dmarc.example.org", "TXT"): ["v=DMARC1; p=quarantine"]})
    assert any("DMARC rua" in m for m in out) and any("DMARC pct" in m for m in out)


def test_dmarc_fehlt():
    assert run({("_dmarc.example.org", "TXT"): []}) == ["DMARC: 0 Eintraege statt 1"]


def test_caa_fehlt_und_fremde_stelle():
    out = run({("example.org", "CAA"): ['0 issue "letsencrypt.org"', '0 issue "evil-ca.example"']})
    assert 'CAA fehlt: 0 issuewild "letsencrypt.org"' in out
    assert 'CAA unerwartet: 0 issue "evil-ca.example"' in out


def test_caa_erlaubte_zusaetze():
    exp = {**EXPECTED, "caa": {**EXPECTED["caa"], "allowed": ['0 issue "pki.goog"']}}
    caa = GUT[("example.org", "CAA")] + ['0 issue "pki.goog"']
    assert run({("example.org", "CAA"): caa}, expected=exp) == []


def test_dns_ausfall_ist_befund():
    out = run({("example.org", "MX"): TimeoutError()})
    assert out == ["MX example.org: Abfrage fehlgeschlagen (TimeoutError)"]


def test_tunnel_weg_meldet_5xx():
    assert run(probe=lambda h: (530, 80.0)) == ["wolke: HTTP 530"]


def test_zertifikat_laeuft_ab():
    assert run(probe=lambda h: (200, 5.2)) == ["wolke: Zertifikat laeuft in 5 Tagen ab"]


def test_host_nicht_erreichbar():
    def kaputt(host):
        raise ConnectionRefusedError()
    assert run(probe=kaputt) == ["wolke: nicht erreichbar (ConnectionRefusedError)"]


def test_txt_mehrteilig_und_caa_generisch():
    assert dw.normalize("TXT", '"v=spf1 include:a" " ~all"') == "v=spf1 include:a ~all"
    generic = "\\# 21 00 05 69 73 73 75 65 6c 65 74 73 65 6e 63 72 79 70 74 2e 6f 72 67"
    assert dw.normalize("CAA", generic) == '0 issue "letsencrypt.org"'
    assert dw.normalize("MX", "10 Mail.ProtonMail.ch.") == "10 mail.protonmail.ch"


def test_main_falsche_solldatei_wird_rot(tmp_path, capsys):
    falsch = tmp_path / "soll.yml"
    falsch.write_text(yaml.safe_dump({**EXPECTED, "mx": ["10 mx.example.net"]}), encoding="utf-8")
    env = {"WATCH_DOMAIN": DOMAIN, "WATCH_HOSTS": "wolke"}
    rc = dw.main(["--expected", str(falsch)], env=env, resolve=resolver(), probe=probe_ok)
    assert rc == 1
    out = capsys.readouterr().out
    assert "MX" in out and DOMAIN not in out  # Domain nie im Klartext


def test_main_maskiert_in_actions(capsys):
    env = {"WATCH_DOMAIN": DOMAIN, "WATCH_HOSTS": "wolke, tresor", "GITHUB_ACTIONS": "true"}
    rc = dw.main([], env=env, resolve=resolver(), probe=probe_ok)
    out = capsys.readouterr().out
    assert rc == 0
    assert "::add-mask::example.org" in out and "::add-mask::tresor" in out


def test_main_ohne_domain():
    assert dw.main([], env={}, resolve=resolver(), probe=probe_ok) == 2
