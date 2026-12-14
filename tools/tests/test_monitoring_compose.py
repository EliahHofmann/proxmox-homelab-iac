"""Tests fuer ansible/roles/monitoring/templates/docker-compose.yml.j2 (nur Beispielwerte)."""
from pathlib import Path

import jinja2
import yaml

TEMPLATE = Path(__file__).resolve().parents[2] / "ansible/roles/monitoring/templates/docker-compose.yml.j2"


def render(**extra):
    ctx = {
        "monitoring_install_path": "/opt/monitoring",
        "loki_port": "3100", "loki_gateway_port": "3101", "prometheus_port": "9090",
        "grafana_port": "3000", "grafana_admin_password": "x",
        "monitoring_domain": "example.org",
        "monitoring_traefik_ip": "192.0.2.31",
        "monitoring_dienst_checks": [{"name": "paperless", "sub": "papiere"},
                                     {"name": "leer", "sub": ""}],
    }
    ctx.update(extra)
    text = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(TEMPLATE.read_text()).render(**ctx)
    return yaml.safe_load(text)


def test_blackbox_loest_dienstnamen_auf_traefik_auf():
    bb = render()["services"]["blackbox"]
    assert bb["extra_hosts"] == ["papiere.example.org:192.0.2.31"]


def test_blackbox_ist_nur_lokal_erreichbar():
    bb = render()["services"]["blackbox"]
    assert bb["ports"] == ["127.0.0.1:9115:9115"]
    assert bb["image"].startswith("prom/blackbox-exporter:v")


def test_blackbox_liest_konfiguration_aus_ordner():
    bb = render()["services"]["blackbox"]
    assert "/opt/monitoring/blackbox:/etc/blackbox:ro" in bb["volumes"]
    assert "--config.file=/etc/blackbox/blackbox.yml" in bb["command"]
