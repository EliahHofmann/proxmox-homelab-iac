#!/usr/bin/env python3
"""Wake-on-LAN gate for the NAS.

The NAS suspends itself when idle (about 4 W instead of 60 W). Clients connect to this gate
instead of the NAS. For every new connection the gate tries the NAS; if it does not answer,
it sends a magic packet and keeps trying until the NAS is up (about 8-10 s), then pipes the
bytes through unchanged. The client only notices a slower first connection.

Configuration (environment):
  NG_NAS_IP        address of the NAS
  NG_NAS_MAC       MAC address of its wake-capable NIC
  NG_BROADCAST     broadcast address for the magic packet
  NG_PORTS         listen[:target] list, e.g. "2222:22,8080"
  NG_WAKE_TIMEOUT  seconds to wait for the NAS after the first magic packet (default 120)

Logs one line per connection (client, port, wait time); never payload.
"""
import asyncio
import os
import socket
import sys
import time

WOL_PORTS = (9,)
WOL_MIN_INTERVAL = 3.0


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def parse_ports(spec):
    """'2222:22,8080' -> {2222: 22, 8080: 8080}"""
    ports = {}
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        listen, _, target = item.partition(":")
        ports[int(listen)] = int(target or listen)
    return ports


def magic_packet(mac):
    raw = bytes.fromhex(mac.replace(":", "").replace("-", ""))
    if len(raw) != 6:
        raise ValueError(f"invalid MAC address: {mac}")
    return b"\xff" * 6 + raw * 16


def broadcast_sender(address):
    def send(pkt):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for port in WOL_PORTS:
                s.sendto(pkt, (address, port))
    return send


class Gate:
    def __init__(self, nas_ip, mac, broadcast, wake_timeout=120.0, retry=1.0, connect_timeout=2.0, sender=None):
        self.nas_ip = nas_ip
        self.packet = magic_packet(mac)
        self.wake_timeout = wake_timeout
        self.retry = retry
        self.connect_timeout = connect_timeout
        self.send = sender or broadcast_sender(broadcast)
        self._last_wol = float("-inf")

    def wake(self):
        """Send a magic packet, at most once every few seconds however many clients wait."""
        now = time.monotonic()
        if now - self._last_wol < WOL_MIN_INTERVAL:
            return
        self._last_wol = now
        try:
            self.send(self.packet)
        except OSError as e:
            log(f"magic packet failed: {e}")

    async def connect(self, port, opener=asyncio.open_connection):
        """Connect to the NAS, waking it if needed. Returns ((reader, writer), woke)."""
        deadline = time.monotonic() + self.wake_timeout
        woke = False
        while True:
            try:
                return await asyncio.wait_for(opener(self.nas_ip, port), self.connect_timeout), woke
            except ConnectionRefusedError:
                # The NAS is up but the service is not: waking does not help,
                # unless it is still starting right after a wake-up
                if not woke:
                    raise
            except (OSError, asyncio.TimeoutError):
                self.wake()
                woke = True
            if time.monotonic() > deadline:
                raise TimeoutError(f"NAS did not answer on port {port} within {self.wake_timeout:.0f} s")
            await asyncio.sleep(self.retry)

    async def handle(self, client_r, client_w, port):
        peer = (client_w.get_extra_info("peername") or ("?",))[0]
        start = time.monotonic()
        try:
            (nas_r, nas_w), woke = await self.connect(port)
        except Exception as e:
            log(f"{peer} -> :{port} failed after {time.monotonic() - start:.1f} s: {e}")
            client_w.close()
            return
        log(f"{peer} -> :{port} {'woke the NAS, ' if woke else ''}connected after {time.monotonic() - start:.1f} s")
        writers = (client_w, nas_w)

        async def pipe(src, dst):
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
                if dst.can_write_eof():
                    dst.write_eof()
            except (ConnectionError, OSError):
                # One side is gone: close both so the other side notices too
                for w in writers:
                    w.close()

        await asyncio.gather(pipe(client_r, nas_w), pipe(nas_r, client_w))
        for w in writers:
            w.close()


async def serve(gate, ports, host="0.0.0.0"):
    servers = []
    for listen, target in ports.items():
        servers.append(await asyncio.start_server(
            lambda r, w, t=target: gate.handle(r, w, t), host, listen, reuse_address=True))
        log(f"listening on {host}:{listen} -> {gate.nas_ip}:{target}")
    await asyncio.gather(*(s.serve_forever() for s in servers))


def main():
    env = os.environ
    gate = Gate(env["NG_NAS_IP"], env["NG_NAS_MAC"], env["NG_BROADCAST"],
                wake_timeout=float(env.get("NG_WAKE_TIMEOUT", "120")))
    asyncio.run(serve(gate, parse_ports(env["NG_PORTS"])))


if __name__ == "__main__":
    main()
