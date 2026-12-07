"""Tests fuer das Weck-Tor zum NAS (ansible/roles/nasgate/files/nas_wake_proxy.py)."""
import asyncio
import errno
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("nas_wake_proxy", ROOT / "ansible/roles/nasgate/files/nas_wake_proxy.py")
wp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wp)


def test_ports_mit_und_ohne_ziel():
    assert wp.parse_ports("2222:22, 8080,8188") == {2222: 22, 8080: 8080, 8188: 8188}


def test_magic_packet_aufbau():
    pkt = wp.magic_packet("02:00:00:aa:bb:cc")
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    assert pkt[6:] == bytes.fromhex("020000aabbcc") * 16


def gate(**kw):
    sent = []
    g = wp.Gate("192.0.2.1", "02:00:00:aa:bb:cc", "192.0.2.255", wake_timeout=kw.pop("wake_timeout", 5),
                retry=0.01, sender=lambda pkt: sent.append(pkt), **kw)
    return g, sent


def test_wacher_nas_wird_nicht_geweckt():
    g, sent = gate()

    async def opener(host, port):
        return "r", "w"

    conn, woke = asyncio.run(g.connect(8080, opener=opener))
    assert conn == ("r", "w") and woke is False and sent == []


def test_schlafender_nas_wird_geweckt_und_dann_verbunden():
    g, sent = gate()
    tries = []

    async def opener(host, port):
        tries.append(port)
        if len(tries) < 3:
            raise OSError(errno.EHOSTUNREACH, "No route to host")
        return "r", "w"

    conn, woke = asyncio.run(g.connect(8080, opener=opener))
    assert conn == ("r", "w") and woke is True
    assert sent and sent[0] == wp.magic_packet("02:00:00:aa:bb:cc")


def test_abgelehnter_port_weckt_nicht():
    # Der NAS ist wach, nur der Dienst laeuft nicht: kein Magic Packet, sofort Fehler
    g, sent = gate()

    async def opener(host, port):
        raise ConnectionRefusedError

    with pytest.raises(ConnectionRefusedError):
        asyncio.run(g.connect(8080, opener=opener))
    assert sent == []


def test_nas_wacht_nicht_auf():
    g, sent = gate(wake_timeout=0.1)

    async def opener(host, port):
        raise OSError(errno.EHOSTUNREACH, "No route to host")

    with pytest.raises(TimeoutError):
        asyncio.run(g.connect(8080, opener=opener))
    assert sent


def test_magic_packet_nicht_oefter_als_alle_paar_sekunden():
    g, sent = gate()
    g.wake()
    g.wake()
    assert len(sent) == 1


def test_daten_laufen_in_beide_richtungen():
    async def scenario():
        async def echo(r, w):
            w.write(b"echo:" + await r.read(100))
            await w.drain()
            w.close()

        upstream = await asyncio.start_server(echo, "127.0.0.1", 0)
        up_port = upstream.sockets[0].getsockname()[1]
        g = wp.Gate("127.0.0.1", "02:00:00:aa:bb:cc", "127.255.255.255", wake_timeout=2, sender=lambda p: None)
        front = await asyncio.start_server(lambda r, w: g.handle(r, w, up_port), "127.0.0.1", 0)
        port = front.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(b"hallo")
        await w.drain()
        data = await asyncio.wait_for(r.read(100), 2)
        w.close()
        upstream.close()
        front.close()
        return data

    assert asyncio.run(scenario()) == b"echo:hallo"
