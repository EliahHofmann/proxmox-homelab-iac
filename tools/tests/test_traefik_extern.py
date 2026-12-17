"""Tests fuer den Tunnel-Schutz in der Traefik-Rolle (nur Beispielwerte)."""
from pathlib import Path

import jinja2
import pytest
import yaml

ROLLE = Path(__file__).resolve().parents[2] / "ansible/roles/traefik"
HEADER = "HeaderRegexp(`Cf-Connecting-IP`, `.+`)"
CTX = {
    "domain_name": "example.org",
    "vault_subdomain": "tresor",
    "vault_internal_ip": "192.0.2.10",
    "vault_internal_port": 8080,
    "nextcloud_subdomain": "wolke",
    "nextcloud_internal_ip": "192.0.2.11",
}


def render(name):
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    text = env.from_string((ROLLE / "templates" / name).read_text(encoding="utf-8")).render(**CTX)
    return yaml.safe_load(text)["http"]


def middlewares():
    return render("extern-schutz.yml.j2")["middlewares"]


def test_sperre_antwortet_immer_403():
    assert middlewares()["sperre-extern"]["ipAllowList"]["sourceRange"] == ["127.0.0.1/32"]


def test_ratelimit_zaehlt_je_client_nicht_je_tunnel():
    rl = middlewares()["ratelimit-extern"]["rateLimit"]
    assert rl["sourceCriterion"] == {"requestHeaderName": "Cf-Connecting-IP"}
    assert rl["average"] > 0 and rl["burst"] >= rl["average"]


def test_vaultwarden_admin_extern_gesperrt():
    r = render("vaultwarden.yml.j2")["routers"]
    admin = r["vaultwarden-admin-extern"]
    assert "PathPrefix(`/admin`)" in admin["rule"] and HEADER in admin["rule"]
    assert admin["middlewares"] == ["sperre-extern"]
    # muss vor dem allgemeinen Tunnel-Router und dem LAN-Router greifen
    assert admin["priority"] > r["vaultwarden-extern"]["priority"] > r["vaultwarden-router"]["priority"]


def test_vaultwarden_lan_ohne_einschraenkung():
    lan = render("vaultwarden.yml.j2")["routers"]["vaultwarden-router"]
    assert "middlewares" not in lan
    assert lan["rule"] == "Host(`tresor.example.org`)"


@pytest.mark.parametrize("datei,router", [
    ("vaultwarden.yml.j2", "vaultwarden-extern"),
    ("nextcloud.yml.j2", "nextcloud-extern"),
])
def test_tunnel_router_mit_ratelimit(datei, router):
    r = render(datei)["routers"][router]
    assert HEADER in r["rule"]
    assert r["middlewares"] == ["ratelimit-extern"]
    assert r["tls"]["domains"][0]["sans"] == ["*.example.org"]


def test_alle_vorlagen_werden_ausgerollt():
    tasks = (ROLLE / "tasks/main.yml").read_text(encoding="utf-8")
    assert '"extern-schutz.yml.j2"' in tasks


def test_vaultwarden_sieht_echte_client_ip():
    compose = Path(__file__).resolve().parents[2] / "ansible/roles/vaultwarden/templates/docker-compose.yml.j2"
    assert "- IP_HEADER=CF-Connecting-IP" in compose.read_text(encoding="utf-8")
