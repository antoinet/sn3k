"""The two websites.

public   the game, reached through the tunnel. Listens on this computer only.
private  the same game plus the setup page, for the home network. Never connect the tunnel to it.
"""
import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout, WSMsgType, web

from . import config, draw
from .highscores import check_name

log = logging.getLogger("sn3k.web")
WEB = Path(__file__).parent / "web"
MAX_VISITORS, MAX_PER_ADDRESS = 60, 12
MESSAGES_PER_SECOND = 25
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                               "connect-src 'self' ws: wss:; base-uri 'none'; form-action 'none'; "
                               "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def full_address(request):
    """Logged only if the owner switched that on."""
    address = request.remote or ""
    try:
        if ipaddress.ip_address(address).is_loopback:  # the tunnel runs on this computer
            address = request.headers.get("CF-Connecting-IP", address)
        return str(ipaddress.ip_address(address))
    except ValueError:
        return "unknown"


def visitor_address(request):
    """Used only in memory, to limit wrong codes and connections. An IPv6 household counts as one address."""
    address = full_address(request)
    if address == "unknown":
        return address
    ip = ipaddress.ip_address(address)
    return str(ipaddress.ip_network(f"{ip}/64", False)) if ip.version == 6 else str(ip)


def same_site(request):
    """Browsers say which site a request comes from; other sites may not use ours."""
    origin = request.headers.get("Origin")
    return origin is None or urlsplit(origin).netloc == request.host


def local_name(host):
    """An address, "localhost", "raspberrypi" or "raspberrypi.local"; not a name from the internet."""
    name = urlsplit("//" + host).hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return "." not in name or name.endswith((".local", ".lan", ".internal", ".home.arpa", ".fritz.box"))


@web.middleware
async def harden(request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as error:
        error.headers.update(HEADERS)
        raise
    if not response.prepared:
        response.headers.update(HEADERS)
    return response


@web.middleware
async def only_from_home(request, handler):
    """A second lock in case the tunnel is pointed at the wrong port by mistake."""
    try:
        from_home = ipaddress.ip_address(request.remote or "").is_private
    except ValueError:
        from_home = False
    through_tunnel = any(h in request.headers for h in ("CF-Connecting-IP", "CF-Ray", "X-Forwarded-For"))
    if not from_home or through_tunnel or not local_name(request.host) or not same_site(request):
        raise web.HTTPForbidden(text="This page works only in the home network.")
    return await handler(request)


class Channel:
    """Sends to one phone without ever blocking the game. A phone that cannot keep up is dropped."""

    def __init__(self, ws):
        self.ws, self.messages = ws, asyncio.Queue(50)

    def send(self, message):
        try:
            self.messages.put_nowait(message)
        except asyncio.QueueFull:
            self.replaced()

    def replaced(self):
        asyncio.ensure_future(self.ws.close(code=4000))

    async def pump(self):
        while True:
            message = await self.messages.get()
            try:
                await self.ws.send_str(json.dumps(message))
            except (ConnectionError, RuntimeError):
                return


class Site:
    def __init__(self, arcade, config_path):
        self.arcade, self.config_path = arcade, config_path
        self.addresses = {}
        self.session = None
        self.tasks = set()
        self.notify_error = None

    # ------------------------------------------------------------ the game
    def file(self, name):
        async def handler(_):
            return web.FileResponse(WEB / name)
        return handler

    def page(self, name):
        """An HTML page whose scripts and styles carry a version, as in game.js?v=1a2b3c4d.

        Cloudflare tells browsers to keep them for hours, whatever we say. With a new address after every change,
        a new page never meets an old script.
        """
        def versioned(match):
            return f"{match[1]}?v={hashlib.sha256((WEB / match[1]).read_bytes()).hexdigest()[:8]}"
        text = re.sub(r'(?<=")(\w+\.(?:js|css))(?=")', versioned, (WEB / name).read_text("utf-8"))

        async def handler(_):
            return web.Response(text=text, content_type="text/html")
        return handler

    async def socket(self, request):
        if not same_site(request):
            raise web.HTTPForbidden(text="Wrong site.")
        address = visitor_address(request)
        if sum(self.addresses.values()) >= MAX_VISITORS or self.addresses.get(address, 0) >= MAX_PER_ADDRESS:
            raise web.HTTPServiceUnavailable(text="Too many visitors.")
        self.addresses[address] = self.addresses.get(address, 0) + 1
        ws = web.WebSocketResponse(heartbeat=8, max_msg_size=512)
        visitor = pump = None
        channel = Channel(ws)
        try:
            await ws.prepare(request)
            pump = asyncio.ensure_future(channel.pump())
            second, count = 0, 0
            async for raw in ws:
                if raw.type != WSMsgType.TEXT:
                    break
                now = int(time.monotonic())
                second, count = now, count + 1 if now == second else 1
                if count > MESSAGES_PER_SECOND:
                    break
                try:
                    message = json.loads(raw.data)
                    kind = message["t"]
                except (ValueError, KeyError, TypeError):
                    break
                if visitor is None:
                    if kind != "hello":
                        break
                    visitor = self.arcade.connect(str(message.get("token", "")), channel)
                    self.visit(visitor, full_address(request))
                    channel.send({"t": "token", "token": visitor.token})
                    self.arcade.send_scores(visitor)
                    self.arcade.update()
                else:
                    self.handle(visitor, kind, message, channel, address)
        finally:
            if visitor:
                self.arcade.disconnect(visitor, channel)
            if pump:
                pump.cancel()
            self.addresses[address] -= 1
            if not self.addresses[address]:
                del self.addresses[address]
            await ws.close()
        return ws

    def visit(self, visitor, address):
        """A phone that comes back after a pause is the same visit, unless its address changed."""
        if visitor.address != address:
            visitor.address = address
            if self.arcade.visits:
                self.arcade.visits.add("visit", address)

    def handle(self, visitor, kind, message, channel, address):
        arcade = self.arcade
        if kind in ("code", "join") and "name" in message:
            try:
                arcade.rename(visitor, check_name(message["name"]))
            except ValueError:
                channel.send({"t": "name", "problem": "name"})
                return
        if kind == "turn":
            arcade.turn(visitor, str(message.get("d")))
        elif kind == "code":
            problem = arcade.try_code(visitor, str(message.get("code"))[:8], address)
            if problem:
                if problem == "wrong" and arcade.visits:
                    arcade.visits.add("wrong code", visitor.address)
                channel.send({"t": "code", "problem": problem})
            else:
                arcade.join(visitor)
        elif kind == "join":
            arcade.join(visitor)
            arcade.update()
        elif kind == "watch":
            arcade.watch(visitor)
        elif kind == "side":
            arcade.choose_side(visitor, message.get("side"))
        elif kind == "leave":
            visitor.last_result = None
            arcade.leave(visitor)

    def public(self):
        app = web.Application(middlewares=[harden], client_max_size=1024)
        self.add_game(app)
        return app

    def add_game(self, app):
        app.router.add_get("/", self.page("index.html"))
        for name in ("game.js", "style.css"):
            app.router.add_get("/" + name, self.file(name))
        app.router.add_get("/ws", self.socket)

    # ------------------------------------------------------------ setup, home network only
    def private(self):
        app = web.Application(middlewares=[harden, only_from_home], client_max_size=10000)
        self.add_game(app)
        app.router.add_get("/setup", self.page("setup.html"))
        app.router.add_get("/setup.js", self.file("setup.js"))
        app.router.add_get("/setup/state", self.state)
        app.router.add_post("/setup/save", self.save)
        app.router.add_post("/setup/pattern", self.pattern)
        app.router.add_post("/setup/remove", self.remove_score)
        app.router.add_post("/setup/topic", self.topic)
        app.router.add_post("/setup/notify", self.test_notification)
        return app

    async def body(self, request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType(text="JSON only.")
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise web.HTTPBadRequest(text="Not a JSON object.")
        return data

    async def state(self, _):
        a = self.arcade
        curtain = a.curtain
        return web.json_response({
            "settings": a.settings, "phase": a.phase, "picture": curtain.picture.hex() if curtain.wanted_on else "",
            "curtain": {"ip": curtain.ip, "reachable": curtain.reachable, "switched_off": curtain.switched_off,
                        "simulated": curtain.simulate},
            "code": a.codes[0], "visitors": sum(v.channel is not None for v in a.visitors.values()),
            "queue": len(a.queue), "best": a.best, "games": a.read_log(20)[::-1], "notify_error": self.notify_error,
            "scores": a.highscores.entries if a.highscores else [],
            "visits": list(a.visits.last)[::-1] if a.visits else [],
        })

    async def save(self, request):
        data = await self.body(request)
        try:
            settings = config.check({**self.arcade.settings, **data})
            config.save(self.config_path, settings)
        except ValueError as error:
            return web.json_response({"error": str(error)}, status=400)
        except OSError as error:
            return web.json_response({"error": f"Cannot save: {error}"}, status=500)
        self.arcade.configure(settings)
        return web.json_response({"settings": settings})

    async def pattern(self, request):
        """Show a test picture for a few seconds; the page repeats the request while it is wanted."""
        data, arcade = await self.body(request), self.arcade
        kind = data.get("kind")
        try:
            trial = config.check({**arcade.settings, **{k: data[k] for k in
                                                        ("hidden_columns", "hidden_rows", "default_side") if k in data}})
        except ValueError as error:
            return web.json_response({"error": str(error)}, status=400)
        if kind == "zones":
            arcade.setup_picture = draw.setup_pattern(config.field(trial))
        elif kind == "text":
            field, mirrored = config.field(trial), trial["default_side"] == "behind"
            arcade.setup_picture = draw.text(draw.address_pages(trial["address"], field, mirrored)[0],
                                             [draw.MINT, draw.MINT], field, mirrored)
        arcade.setup_until = time.monotonic() + 5 if kind in ("zones", "text") else 0
        return web.json_response({})

    async def remove_score(self, request):
        """For nicknames that should not be public."""
        name = (await self.body(request)).get("name")
        if not self.arcade.highscores or not self.arcade.highscores.remove(name):
            return web.json_response({"error": "No such entry."}, status=404)
        self.arcade.send_scores()
        return web.json_response({})

    async def topic(self, request):
        await self.body(request)
        return web.json_response({"topic": config.new_topic()})

    # ------------------------------------------------------------ notifications
    async def test_notification(self, request):
        await self.body(request)
        if not self.arcade.settings["ntfy_topic"]:
            return web.json_response({"error": "Save a topic first."}, status=400)
        await self.push("Test: notifications work.")
        return web.json_response({"error": self.notify_error} if self.notify_error else {})

    def notify(self, name=None):
        """Called when a game starts. Runs on its own, so a slow server cannot delay the game."""
        if self.arcade.settings["ntfy_topic"]:
            task = asyncio.ensure_future(self.push(f"{name or 'Somebody'} started a game on your curtain."))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def push(self, text):
        if self.session is None:
            self.session = ClientSession(timeout=ClientTimeout(total=10))
        try:
            async with self.session.post(self.arcade.settings["ntfy_topic"], data=text.encode(),
                                         headers={"Title": "sn3k", "Tags": "snake"}) as answer:
                self.notify_error = None if answer.status < 300 else f"The server answered {answer.status}."
        except (ClientError, asyncio.TimeoutError, OSError) as error:
            self.notify_error = f"Not sent: {error or 'no answer'}"
        if self.notify_error:
            log.warning("Notification: %s", self.notify_error)

    async def say_goodbye(self):
        """Disconnect all phones, so that stopping takes no time. They reconnect by themselves."""
        sockets = [v.channel.ws for v in self.arcade.visitors.values() if v.channel]
        if sockets:
            await asyncio.wait([asyncio.ensure_future(ws.close(code=1001)) for ws in sockets], timeout=2)

    async def close(self):
        if self.session:
            await self.session.close()
