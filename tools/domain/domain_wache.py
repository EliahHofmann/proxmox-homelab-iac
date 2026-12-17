#!/usr/bin/env python3
"""Domain-Wache: vergleicht die oeffentlichen DNS-Eintraege und Dienste mit dem Soll.

Laeuft stuendlich auf einem GitHub-Runner (nicht im Homelab), damit sie auch
meldet, wenn das Homelab selbst nicht erreichbar ist. Rot = GitHub schickt
die Fehler-Mail des Laufs.

Geprueft werden per DNS-ueber-HTTPS (Cloudflare):
  Nameserver, MX, SPF, DMARC, CAA
und per HTTPS jeder oeffentliche Hostname:
  Antwort ohne 5xx (Tunnel/Dienst da), Zertifikat noch lange genug gueltig.

Domain und Hostnamen stehen nicht im Repo (oeffentlich), sondern kommen aus
der Umgebung: WATCH_DOMAIN und WATCH_HOSTS (Subdomains, kommagetrennt).
Im Soll (domain.expected.yml) steht {domain} als Platzhalter.

Exit: 0 alles wie erwartet, 1 Abweichung, 2 Konfiguration fehlt.
"""
import argparse
import json
import os
import socket
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

import yaml

DOH_URL = "https://cloudflare-dns.com/dns-query"
TYPES = {"NS": 2, "MX": 15, "TXT": 16, "CAA": 257}
DEFAULT_EXPECTED = Path(__file__).with_name("domain.expected.yml")

Resolver = Callable[[str, str], list]
HostProbe = Callable[[str], tuple]


class ConfigError(Exception):
    pass


# ---------------------------------------------------------------- DNS

def _txt_join(data: str) -> str:
    """TXT kommt als ein oder mehrere Strings in Anfuehrungszeichen."""
    data = data.strip()
    if not data.startswith('"'):
        return data
    parts, cur, inside, esc = [], [], False, False
    for ch in data:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            if inside:
                parts.append("".join(cur))
                cur = []
            inside = not inside
        elif inside:
            cur.append(ch)
    return "".join(parts)


def _caa_from_generic(data: str) -> str:
    """RFC-3597-Form '\\# 22 00 05 69 73 73 75 65 ...' in '0 issue "..."' umwandeln."""
    raw = bytes.fromhex("".join(data.split()[2:]))
    flags, taglen = raw[0], raw[1]
    tag = raw[2:2 + taglen].decode()
    value = raw[2 + taglen:].decode()
    return f'{flags} {tag} "{value}"'


def normalize(rtype: str, data: str) -> str:
    data = data.strip()
    if rtype == "TXT":
        return _txt_join(data)
    if rtype == "CAA" and data.startswith("\\#"):
        return _caa_from_generic(data)
    if rtype in ("NS", "MX"):
        return data.rstrip(".").lower()
    return data


def doh_resolver(name: str, rtype: str) -> list:
    query = urllib.parse.urlencode({"name": name, "type": rtype})
    req = urllib.request.Request(f"{DOH_URL}?{query}", headers={"accept": "application/dns-json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        answer = json.load(resp)
    if answer.get("Status") not in (0, 3):  # 3 = NXDOMAIN, das ist eine Antwort
        raise RuntimeError(f"DNS-Status {answer.get('Status')}")
    want = TYPES[rtype]
    return sorted(normalize(rtype, a["data"]) for a in answer.get("Answer", []) if a.get("type") == want)


# ---------------------------------------------------------------- HTTPS

def https_probe(host: str, timeout: float = 15.0) -> tuple:
    """Liefert (HTTP-Status, Tage bis Zertifikatsablauf). Weiterleitungen werden nicht verfolgt."""
    ctx = ssl.create_default_context()
    with socket.create_connection((host, 443), timeout=timeout) as raw:
        with ctx.wrap_socket(raw, server_hostname=host) as tls:
            cert = tls.getpeercert()
            not_after = ssl.cert_time_to_seconds(cert["notAfter"])
            tls.sendall(f"HEAD / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: domain-wache\r\n"
                        "Connection: close\r\n\r\n".encode())
            line = tls.recv(64).split(b"\r\n", 1)[0].decode(errors="replace")
    status = int(line.split()[1]) if line.startswith("HTTP/") else 0
    return status, (not_after - time.time()) / 86400


# ---------------------------------------------------------------- Soll/Ist

def _fill(value, domain):
    if isinstance(value, str):
        return value.replace("{domain}", domain)
    if isinstance(value, list):
        return [_fill(v, domain) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, domain) for k, v in value.items()}
    return value


def dmarc_tags(record: str) -> dict:
    tags = {}
    for part in record.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            tags[k.strip().lower()] = v.strip()
    return tags


def check(domain: str, hosts: list, expected: dict, resolve: Resolver, probe: HostProbe) -> list:
    """Gibt eine Liste lesbarer Abweichungen zurueck (leer = alles gut)."""
    exp = _fill(expected, domain)
    found = []

    def dns(name, rtype):
        try:
            return resolve(name, rtype)
        except Exception as exc:  # Netzfehler sind selbst ein Befund
            found.append(f"{rtype} {name}: Abfrage fehlgeschlagen ({type(exc).__name__})")
            return None

    ns = dns(domain, "NS")
    if ns is not None and sorted(ns) != sorted(exp["nameservers"]):
        found.append(f"NS: ist {ns}, soll {sorted(exp['nameservers'])}")

    mx = dns(domain, "MX")
    if mx is not None and sorted(mx) != sorted(exp["mx"]):
        found.append(f"MX: ist {mx}, soll {sorted(exp['mx'])}")

    txt = dns(domain, "TXT")
    if txt is not None:
        spf = [t for t in txt if t.lower().startswith("v=spf1")]
        if spf != [exp["spf"]]:
            found.append(f"SPF: ist {spf}, soll [{exp['spf']!r}]")

    dm = dns(f"_dmarc.{domain}", "TXT")
    if dm is not None:
        recs = [t for t in dm if t.lower().startswith("v=dmarc1")]
        if len(recs) != 1:
            found.append(f"DMARC: {len(recs)} Eintraege statt 1")
        else:
            tags = dmarc_tags(recs[0])
            for k, v in exp["dmarc"].items():
                if tags.get(k) != str(v):
                    found.append(f"DMARC {k}: ist {tags.get(k)!r}, soll {str(v)!r}")

    caa = dns(domain, "CAA")
    if caa is not None:
        for want in exp["caa"]["required"]:
            if want not in caa:
                found.append(f"CAA fehlt: {want}")
        allowed = set(exp["caa"]["required"]) | set(exp["caa"].get("allowed", []))
        for have in caa:
            if have not in allowed:
                found.append(f"CAA unerwartet: {have}")

    min_days = exp["cert_min_days"]
    for sub in hosts:
        host = f"{sub}.{domain}"
        try:
            status, days = probe(host)
        except Exception as exc:
            found.append(f"{sub}: nicht erreichbar ({type(exc).__name__})")
            continue
        if status == 0 or status >= 500:
            found.append(f"{sub}: HTTP {status}")
        if days < min_days:
            found.append(f"{sub}: Zertifikat laeuft in {days:.0f} Tagen ab")
    return found


# ---------------------------------------------------------------- CLI

def load_env(env) -> tuple:
    domain = env.get("WATCH_DOMAIN", "").strip().lower().rstrip(".")
    hosts = [h.strip().lower() for h in env.get("WATCH_HOSTS", "").split(",") if h.strip()]
    if not domain:
        raise ConfigError("WATCH_DOMAIN fehlt")
    return domain, hosts


def main(argv=None, env=None, resolve: Resolver = doh_resolver, probe: HostProbe = https_probe) -> int:
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--expected", type=Path, default=DEFAULT_EXPECTED)
    args = ap.parse_args(argv)
    try:
        domain, hosts = load_env(env)
    except ConfigError as exc:
        print(f"Konfiguration: {exc}", file=sys.stderr)
        return 2
    if env.get("GITHUB_ACTIONS") == "true":
        # Logs sind oeffentlich: Domain und Hostnamen nie im Klartext
        for secret in [domain, *hosts]:
            print(f"::add-mask::{secret}")
    expected = yaml.safe_load(args.expected.read_text(encoding="utf-8"))
    found = check(domain, hosts, expected, resolve, probe)
    if not found:
        print(f"Domain-Wache: alles wie erwartet ({len(hosts)} Dienste geprueft)")
        return 0
    print(f"Domain-Wache: {len(found)} Abweichung(en)")
    for line in found:
        print(f"  - {line.replace(domain, '<domain>')}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
