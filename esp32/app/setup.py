# The setup page, a very small web server for the home network. It is not reachable through the relay.
import asyncio
import gc
import json
import os
from binascii import hexlify

from . import draw, settings
from .clock import ms

FILES = {"/setup": ("setup.html", "text/html; charset=utf-8"), "/setup.js": ("setup.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}
HEADERS = ("Connection: close\r\nCache-Control: no-cache\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: no-referrer\r\n"
           "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'self'; "
           "base-uri 'none'; form-action 'none'; frame-ancestors 'none'\r\n\r\n")
REASONS = {200: "OK", 302: "Found", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 415: "Unsupported Media Type"}


def local_name(host):
    # An address, "sn3k" or "sn3k.local"; not a name from the internet that somebody points at this device
    name = host.split(":")[0]
    return all(c in "0123456789." for c in name) or "." not in name or name.endswith((".local", ".lan", ".internal", ".fritz.box"))


class Setup:
    def __init__(self, arcade, relay, web):
        self.arcade, self.relay, self.web = arcade, relay, web
        self.busy = 0

    async def handle(self, reader, writer):
        self.busy += 1
        try:
            if self.busy <= 4:  # more would need too much memory
                await asyncio.wait_for(self.answer(reader, writer), 15)
        except (OSError, EOFError, ValueError, IndexError, asyncio.TimeoutError):
            pass
        finally:
            self.busy -= 1
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass

    async def start(self, writer, status, kind, more=""):
        writer.write(("HTTP/1.1 %d %s\r\nContent-Type: %s\r\n%s" % (status, REASONS[status], kind, more) + HEADERS).encode())
        await writer.drain()

    async def json(self, writer, data, status=200):
        await self.start(writer, status, "application/json")
        writer.write(json.dumps(data).encode())
        await writer.drain()

    async def answer(self, reader, writer):
        method, path, _ = (await reader.readline()).decode().split(" ")
        headers, total = {}, 0
        while True:
            line = (await reader.readline()).decode().strip()
            total += len(line)
            if not line:
                break
            if total > 4000:
                return
            name, _, value = line.partition(":")
            if name.lower() in ("host", "origin", "content-length", "content-type"):
                headers[name.lower()] = value.strip()
        host, origin = headers.get("host", ""), headers.get("origin")
        if not local_name(host) or origin is not None and origin != "http://" + host:
            await self.start(writer, 403, "text/plain")
        elif method == "GET" and path in FILES:
            await self.file(writer, *FILES[path])
        elif method == "GET" and path == "/":
            await self.start(writer, 302, "text/plain", "Location: /setup\r\n")
        elif method == "GET" and path == "/setup/state":
            await self.state(writer)
        elif method == "POST" and path in ("/setup/save", "/setup/pattern", "/setup/topic", "/setup/notify"):
            size = int(headers.get("content-length", "0"))
            if headers.get("content-type", "").split(";")[0] != "application/json" or not 0 < size < 3000:
                await self.start(writer, 415, "text/plain")
                return
            data = json.loads(await reader.readexactly(size))
            if isinstance(data, dict):
                await getattr(self, path[7:])(writer, data)
        else:
            await self.start(writer, 404, "text/plain")

    async def file(self, writer, name, kind):
        with open(self.web + "/" + name, "rb") as file:
            await self.start(writer, 200, kind)
            buffer = bytearray(512)
            while True:
                n = file.readinto(buffer)
                if not n:
                    break
                writer.write(bytes(buffer[:n]))
                await writer.drain()

    async def state(self, writer):
        # In pieces, because one long text needs one long stretch of free memory.
        a, c = self.arcade, self.arcade.curtain
        await self.start(writer, 200, "application/json")
        writer.write(b'{"picture":"')
        if c.wanted_on:
            picture = c.picture
            for y in range(20):
                writer.write(hexlify(b"".join(draw.PALETTE[i] for i in picture[y * 20:y * 20 + 20])))
                await writer.drain()
        writer.write(b'","settings":' + json.dumps(a.settings).encode())
        await writer.drain()
        rest = json.dumps({
            "curtain": {"ip": c.ip, "reachable": c.reachable(), "switched_off": c.switched_off, "simulated": False},
            "phase": a.phase, "code": a.codes[0], "visitors": sum(v.phone is not None for v in a.visitors),
            "queue": len(a.queue), "best": a.best, "games": a.games[::-1], "relay": self.relay.online, "poll": 1500})
        writer.write(b"," + rest[1:].encode())
        await writer.drain()

    async def save(self, writer, data):
        try:
            merged = dict(self.arcade.settings)
            merged.update(data)
            values = settings.check(merged)
            settings.save(values)
        except ValueError as error:
            await self.json(writer, {"error": str(error)}, 400)
            return
        self.arcade.configure(values)
        await self.json(writer, {"settings": values})

    async def pattern(self, writer, data):
        a, kind = self.arcade, data.get("kind")
        try:
            trial = dict(a.settings)
            for key in ("hidden_columns", "hidden_rows", "default_side"):
                if key in data:
                    trial[key] = data[key]
            trial = settings.check(trial)
        except ValueError as error:
            await self.json(writer, {"error": str(error)}, 400)
            return
        if kind == "zones":
            a.setup_picture = draw.zones(settings.field(trial))
        elif kind == "text":
            a.setup_picture = draw.text(draw.address_lines(trial["address"]), [draw.MINT, draw.YELLOW], settings.field(trial),
                                        trial["default_side"] == "behind", trial["address"].upper())
        a.setup_until = ms() + 6000 if kind in ("zones", "text") else -1
        await self.json(writer, {})

    async def topic(self, writer, data):
        await self.json(writer, {"topic": "https://ntfy.sh/sn3k-" + hexlify(os.urandom(12)).decode()})

    async def notify(self, writer, data):
        topic = self.arcade.settings["ntfy_topic"]
        if not topic or not self.relay.online:
            await self.json(writer, {"error": "Save a topic first." if not topic else "Not connected to the relay."}, 400)
            return
        self.relay.notify(topic, "Test: notifications work.")
        for _ in range(100):
            if self.relay.notified:
                break
            await asyncio.sleep_ms(100)
        problem = self.relay.notified[0] if self.relay.notified else "No answer."
        await self.json(writer, {"error": problem} if problem else {})
        gc.collect()
