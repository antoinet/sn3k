"""Whole games: real web server, real WebSockets, and a fake curtain that decodes the network traffic."""
import asyncio
import base64
import json
import re
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from aiohttp import ClientSession, WSMsgType, WSServerHandshakeError, web

from sn3k import animations
from sn3k import arcade as arcade_module
from sn3k import config, draw
from sn3k.arcade import Arcade
from sn3k.curtain import Curtain
from sn3k.highscores import Highscores
from sn3k.server import Site
from sn3k.visits import Visits

ROOT = Path(__file__).parent.parent
ALWAYS = {"open_from": "00:00", "open_until": "00:00", "curtain_ip": "127.0.0.1", "start_speed": 9.0, "top_speed": 9.0}


class FakeCurtain(asyncio.DatagramProtocol):
    def __init__(self):
        self.on, self.pictures, self.parts, self.commands = 1, [], [], []
        self.ignore_turns = 0

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, raw, _):
        message = json.loads(raw)["msg"]
        cmd, data = message["cmd"], message["data"]
        self.commands.append(cmd)
        if cmd == "turn":
            if self.ignore_turns:
                self.ignore_turns -= 1
            else:
                self.on = data["value"]
        elif cmd == "devStatus":
            reply = {"msg": {"cmd": "devStatus", "data": {"onOff": self.on, "brightness": 60}}}
            self.transport.sendto(json.dumps(reply).encode(), ("127.0.0.1", 4002))
        elif cmd == "ptReal":
            for packet in map(base64.b64decode, data["command"]):
                checksum = 0
                for b in packet:
                    checksum ^= b
                assert len(packet) == 20 and checksum == 0
                if packet[0] == 0xA3:
                    self.parts = [packet[4:19]] if packet[1] == 0 else self.parts + [packet[2:19]]
                else:
                    self.pictures.append((time.monotonic(), self.decode(b"".join(self.parts))))

    @staticmethod
    def decode(data):
        assert data[0] == 0x53
        size, = struct.unpack("<H", data[10:12])
        image, pixels = data[12:12 + size], b""
        position = 8
        while position < len(image):
            length, = struct.unpack(">I", image[position:position + 4])
            if image[position + 4:position + 8] == b"IDAT":
                pixels = zlib.decompress(image[position + 8:position + 8 + length])
            position += length + 12
        return b"".join(pixels[y * 61 + 1:y * 61 + 61] for y in range(20))


class Phone:
    def __init__(self, ws):
        self.ws, self.view, self.token, self.problem, self.boards = ws, {}, None, None, []
        self.scores, self.frames = None, []
        self.reader = asyncio.ensure_future(self.read())

    async def read(self):
        async for raw in self.ws:
            if raw.type == WSMsgType.TEXT:
                m = json.loads(raw.data)
                if m["t"] == "view":
                    self.view = m
                elif m["t"] == "token":
                    self.token = m["token"]
                elif m["t"] == "board":
                    self.boards.append(m)
                elif m["t"] == "frame":
                    self.frames.append(bytes.fromhex(m["picture"]))
                elif m["t"] == "scores":
                    self.scores = m["scores"]
                elif m["t"] in ("code", "name"):
                    self.problem = m["problem"]

    async def send(self, **message):
        await self.ws.send_str(json.dumps(message))

    async def until(self, seconds=8, **wanted):
        end = time.monotonic() + seconds
        while not all(self.view.get(k) == v for k, v in wanted.items()):
            if time.monotonic() > end:
                raise AssertionError(f"waited for {wanted}, got {self.view}")
            await asyncio.sleep(0.01)
        return self.view


class Play(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.saved = {n: getattr(arcade_module, n) for n in ("SCORE_SECONDS", "CODE_BETWEEN_GAMES", "FRAME")}
        arcade_module.SCORE_SECONDS, arcade_module.CODE_BETWEEN_GAMES, arcade_module.FRAME = 0.3, 0.5, 0.02
        self.folder = tempfile.TemporaryDirectory()
        self.data = Path(self.folder.name)
        loop = asyncio.get_running_loop()
        self.transport, self.fake = await loop.create_datagram_endpoint(FakeCurtain, local_addr=("127.0.0.1", 4003))
        self.pushed = []
        self.runners, self.phones, self.jobs = [], [], []
        self.client = ClientSession()

    async def start(self, **settings):
        settings = config.check({**ALWAYS, **settings})
        self.curtain = Curtain("127.0.0.1", settings["brightness"])
        self.arcade = Arcade(settings, self.curtain, self.data / "games.jsonl",
                             visits=Visits(self.data / "visits.jsonl", settings["log_addresses"]),
                             highscores=Highscores(self.data / "highscores.json"))
        self.site = Site(self.arcade, self.data / "config.json")
        self.arcade.notify = self.site.notify
        await self.curtain.open()
        self.urls = []
        for app in (self.site.public(), self.site.private()):
            runner = web.AppRunner(app)
            await runner.setup()
            self.runners.append(runner)
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            self.urls.append("http://127.0.0.1:%s" % site._server.sockets[0].getsockname()[1])
        self.jobs = [asyncio.ensure_future(j()) for j in (self.curtain.watch, self.curtain.stream, self.arcade.run)]
        end = time.monotonic() + 3
        while self.arcade.phase != "advertise" and time.monotonic() < end:
            await asyncio.sleep(0.02)

    async def asyncTearDown(self):
        for job in self.jobs:
            job.cancel()
        for phone in self.phones:
            phone.reader.cancel()
            await phone.ws.close()
        await self.client.close()
        self.curtain.close()
        for runner in self.runners:
            await runner.cleanup()
        await self.site.close()
        self.transport.close()
        self.folder.cleanup()
        for name, value in self.saved.items():
            setattr(arcade_module, name, value)

    async def phone(self, token="", headers=None):
        phone = Phone(await self.client.ws_connect(self.urls[0] + "/ws", headers=headers))
        self.phones.append(phone)
        await phone.send(t="hello", token=token)
        return phone

    async def enter(self, phone):
        await phone.until(screen="code")
        await phone.send(t="code", code=self.arcade.codes[0], name="Tester")

    async def test_advertises_address_and_code(self):
        names = ("ADDRESS_SECONDS", "ENDING_SECONDS", "CODE_SECONDS")
        old = {n: getattr(arcade_module, n) for n in names}
        for name in names:
            setattr(arcade_module, name, 1)
        try:
            await self.start()
            await asyncio.sleep(3.3)
            seen = {p for _, p in self.fake.pictures}
            self.arcade.configure({**self.arcade.settings, "show_address": False})
            await asyncio.sleep(0.3)
            self.fake.pictures.clear()
            self.arcade.codes[0] = "1357"
            await asyncio.sleep(3.3)
        finally:
            for name in names:
                setattr(arcade_module, name, old[name])
        field = self.arcade.field
        code = draw.text(["13", "57"], [draw.WHITE, draw.WHITE], field, True)
        self.assertEqual({p for _, p in self.fake.pictures}, {code}, "only the code")
        self.assertIn(draw.text(["SN", "3K"], [draw.MINT, draw.MINT], field, True), seen)
        self.assertIn(draw.text([".CH"], [draw.YELLOW], field, True), seen)
        self.assertEqual(len(seen - {bytes(1200)}), 3)  # it may start dark

    async def test_a_whole_game(self):
        hits = []

        async def topic(request):
            hits.append((await request.text(), dict(request.headers)))
            return web.Response()
        app = web.Application()
        app.router.add_post("/secret", topic)
        runner = web.AppRunner(app)
        await runner.setup()
        self.runners.append(runner)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        await self.start(ntfy_topic="http://127.0.0.1:%s/secret" % site._server.sockets[0].getsockname()[1])
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(screen="play", phase="ready")
        await asyncio.sleep(0.3)
        self.assertEqual(hits, [], "no notification before the first turn")
        start = self.arcade.game.snake[0]
        await phone.send(t="turn", d="left")  # the default side is behind, so the snake goes right
        await phone.until(phase="play")
        await asyncio.sleep(0.25)
        self.assertGreater(self.arcade.game.snake[0][0], start[0])
        view = await phone.until(screen="over")
        self.assertEqual(view["reason"], "crash")
        self.assertTrue(view["allowed"])
        self.assertEqual([text for text, _ in hits], ["Tester started a game on your curtain."])
        games = self.arcade.read_log()
        self.assertEqual(len(games), 1)
        self.assertEqual(set(games[0]), {"start", "seconds", "score", "end", "side", "name"})
        self.assertEqual(games[0]["name"], "Tester")
        await phone.send(t="join", name="Ada_1")  # again, without a code
        await self.play_to_the_end(phone, 3)
        self.assertEqual(hits[1][0], "Ada_1 started a game on your curtain.")
        self.assertEqual(self.arcade.read_log()[1]["name"], "Ada_1")

    async def test_addresses_are_logged_only_if_wanted(self):
        await self.start()
        file, v6 = self.data / "visits.jsonl", {"CF-Connecting-IP": "2001:db8::7"}
        phone = await self.phone(headers={"CF-Connecting-IP": "203.0.113.9"})
        self.assertFalse((await phone.until(screen="code"))["notice"])
        self.assertFalse(file.exists())
        self.arcade.configure(config.check({**ALWAYS, "log_addresses": True}))
        phone = await self.phone(headers=v6)
        await phone.until(screen="code", notice=True)
        await phone.send(t="code", code="x", name="Tester")
        await phone.send(t="code", code=self.arcade.codes[0], name="Ada_1")
        await phone.until(phase="ready")
        await phone.ws.close()
        again = await self.phone(phone.token, headers=v6)  # the same visit
        await again.send(t="turn", d="up")
        await again.until(screen="over")
        entries = [json.loads(line) for line in file.read_text().splitlines()]
        self.assertEqual([e["event"] for e in entries], ["visit", "wrong code", "game"])
        self.assertEqual(entries[2]["name"], "Ada_1")
        self.assertEqual({e["address"] for e in entries}, {"2001:db8::7"})
        self.assertNotIn("address", self.arcade.read_log()[0])
        async with self.client.get(self.urls[1] + "/setup/state") as r:
            self.assertEqual(len((await r.json())["visits"]), 3)
        forged = await self.phone(headers={"CF-Connecting-IP": "<b>x</b>"})
        await forged.until(screen="code")
        self.assertEqual(self.arcade.visits.last[-1]["address"], "unknown")

    async def test_wrong_codes(self):
        await self.start()
        right = self.arcade.codes[0]
        wrong = "0000" if right != "0000" else "1111"
        phone = await self.phone()
        await phone.until(screen="code")
        for _ in range(5):
            await phone.send(t="code", code=wrong, name="Tester")
        await phone.send(t="code", code=right, name="Tester")
        await asyncio.sleep(0.2)
        self.assertEqual(phone.problem, "wait")
        self.assertEqual(phone.view["screen"], "code")
        await phone.send(t="join", name="Tester")
        await asyncio.sleep(0.1)
        self.assertEqual(phone.view["screen"], "code", "joining needs a code")
        other = await self.phone(headers={"CF-Connecting-IP": "203.0.113.9"})
        await self.enter(other)
        await other.until(screen="play")

    async def test_no_input_returns_to_advertising(self):
        await self.start(idle_seconds=5)
        self.arcade.settings["idle_seconds"] = 0.5
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(screen="play")
        await phone.until(screen="over", reason="idle")
        await asyncio.sleep(0.2)
        self.assertEqual(self.arcade.phase, "advertise")
        self.assertEqual(self.arcade.read_log(), [], "a game that never started is not logged")

    async def test_lost_phone_comes_back(self):
        await self.start(start_speed=1.0, top_speed=1.0)
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(phase="ready")
        await phone.send(t="turn", d="up")
        await phone.until(phase="play")
        game, head = self.arcade.game, None
        await phone.ws.close()
        await asyncio.sleep(1.2)
        head = game.snake[0]
        self.assertEqual(self.arcade.phase, "paused")
        again = await self.phone(phone.token)
        await again.until(screen="play", phase="paused")
        await asyncio.sleep(1.2)
        self.assertEqual(game.snake[0], head, "waits for the next turn")
        await again.send(t="turn", d="left")
        await again.until(phase="play")
        self.assertIs(self.arcade.game, game)

    async def test_lost_phone_stays_away(self):
        await self.start(start_speed=1.0, top_speed=1.0, reconnect_seconds=1)
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(phase="ready")
        await phone.send(t="turn", d="up")
        await phone.until(phase="play")
        await phone.ws.close()
        await asyncio.sleep(3.5)
        self.assertEqual(self.arcade.phase, "advertise")
        self.assertEqual(self.arcade.read_log()[0]["end"], "disconnected")

    async def test_queue_and_code_between_games(self):
        await self.start()
        first, second, third = await self.phone(), await self.phone(), await self.phone()
        await self.enter(first)
        await first.until(screen="play")
        await self.enter(second)
        await second.until(screen="queue", place=1)
        await third.until(screen="code", busy=True)
        await first.send(t="turn", d="up")
        await first.until(screen="over")
        self.fake.pictures.clear()
        await second.until(screen="play")
        c = self.arcade.codes[0]
        code = draw.text([c[:2], c[2:]], [draw.WHITE, draw.WHITE], self.arcade.field, True)
        self.assertIn(code, [p for _, p in self.fake.pictures])
        await first.send(t="turn", d="up")  # not the player any more
        await asyncio.sleep(0.1)
        self.assertEqual(second.view["phase"], "ready")
        await second.send(t="leave")
        await second.until(screen="start")

    async def test_live_view_is_for_the_player_only(self):
        await self.start(hidden_columns="0, 9, 18-19")
        player, other = await self.phone(), await self.phone()
        await player.send(t="watch")
        await other.send(t="watch")
        await self.enter(player)
        await player.until(phase="ready")
        await player.send(t="turn", d="up")
        await player.until(screen="over")
        self.assertEqual(other.boards, [])
        self.assertEqual(player.boards[0]["edges"], [1, 17, 0, 19])
        self.assertEqual([b["dead"] for b in player.boards[-2:]], [False, True])
        heads = [b["snake"][0][1] for b in player.boards[1:-1]]
        self.assertEqual(heads, list(range(heads[0], -1, -1)), "every step arrives")

    async def test_side_can_be_switched(self):
        await self.start(start_speed=1.0, top_speed=1.0)
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(phase="ready")
        await phone.send(t="side", side="front")
        await phone.until(side="front", swapped=True)
        await phone.send(t="turn", d="left")
        await phone.until(phase="play")
        self.assertEqual(self.arcade.game.heading, (-1, 0))

    async def test_turned_off_in_the_app(self):
        await self.start()
        phone = await self.phone()
        await phone.until(screen="code")
        self.curtain._check_power(True)
        self.curtain._asked_at = 0
        self.curtain._check_power(True)
        self.fake.on = 0
        self.curtain.send("devStatus", {})
        await phone.until(screen="closed", why="offline")
        await asyncio.sleep(0.5)
        self.assertEqual(self.fake.on, 0, "must respect that somebody turned it off")
        self.fake.on = 1
        self.curtain.send("devStatus", {})
        await phone.until(screen="code")

    async def test_a_lost_turn_on_is_repeated(self):
        self.fake.on, self.fake.ignore_turns = 0, 1
        await self.start()
        self.assertEqual(self.fake.on, 0)
        self.curtain._asked_at = 0
        self.curtain.send("devStatus", {})
        await asyncio.sleep(0.3)
        self.assertEqual(self.fake.on, 1)
        self.assertFalse(self.curtain.switched_off)

    async def test_closed_at_night(self):
        await self.start()
        phone = await self.phone()
        await phone.until(screen="code")
        now = time.localtime()
        later = f"{(now.tm_hour + 2) % 24:02}:00"
        self.arcade.configure(config.check({**ALWAYS, "open_from": later, "open_until": f"{(now.tm_hour + 3) % 24:02}:00"}))
        await phone.until(screen="closed", why="hours", opens=later)
        await asyncio.sleep(0.2)
        self.assertEqual(self.fake.on, 0)

    async def test_setup_page_is_private(self):
        await self.start()
        public, private = self.urls
        async with self.client.get(public + "/setup") as r:
            self.assertEqual(r.status, 404)
        async with self.client.get(private + "/setup") as r:
            self.assertEqual(r.status, 200)
        for headers in ({"CF-Ray": "1"}, {"Host": "evil.example"}, {"Origin": "https://evil.example"}):
            async with self.client.get(private + "/setup/state", headers=headers) as r:
                self.assertEqual(r.status, 403, headers)
        async with self.client.post(private + "/setup/save", data="{}") as r:
            self.assertEqual(r.status, 415)
        async with self.client.post(private + "/setup/save", json={"hidden_columns": "0-19"}) as r:
            self.assertEqual(r.status, 400)
        async with self.client.post(private + "/setup/save", json={"hidden_columns": "10,9", "brightness": 30}) as r:
            self.assertEqual((await r.json())["settings"]["hidden_columns"], "9-10")
        self.assertEqual(config.load(self.data / "config.json")["brightness"], 30)

    async def play_to_the_end(self, phone, points):
        await phone.until(phase="ready")
        await phone.send(t="turn", d="up")
        await phone.until(phase="play")
        self.arcade.game.score = points
        await phone.until(screen="over")

    async def test_high_scores(self):
        await self.start()
        watcher, phone = await self.phone(), await self.phone()
        await phone.until(screen="code")
        self.assertEqual(watcher.scores, [])
        await phone.send(t="code", code=self.arcade.codes[0], name="Ada_1")
        await self.play_to_the_end(phone, 7)
        self.assertEqual([(s["name"], s["score"]) for s in phone.scores], [("Ada_1", 7)])
        await asyncio.sleep(0.1)
        self.assertEqual(watcher.scores, phone.scores, "visible without a code")
        self.assertEqual(watcher.view["screen"], "code")
        for message in ({}, {"name": ""}):
            await phone.send(t="join", **message)
            await asyncio.sleep(0.1)
            self.assertEqual((phone.problem, phone.view["screen"]), ("name", "over"), "no game without a nickname")
        await watcher.send(t="join", name="Eve")
        await asyncio.sleep(0.2)
        self.assertEqual(watcher.view["screen"], "code", "a nickname does not replace the code")
        self.assertEqual(Highscores(self.data / "highscores.json").entries, phone.scores)
        for body, status in (({"name": ["Ada_1"]}, 404), ({}, 404), ({"name": "Ada_1"}, 404), (dict(phone.scores[0]), 200)):
            async with self.client.post(self.urls[1] + "/setup/remove", json=body) as r:
                self.assertEqual(r.status, status)
        async with self.client.post(self.urls[0] + "/setup/remove", json={"name": "x"}) as r:
            self.assertEqual(r.status, 404, "not on the public site")
        await asyncio.sleep(0.1)
        self.assertEqual(watcher.scores, [])

    async def test_end_without_words(self):
        await self.start()
        phone = await self.phone()
        await phone.send(t="watch")
        await self.enter(phone)
        await self.play_to_the_end(phone, 0)
        await asyncio.sleep(1.5)
        field, score = self.arcade.field, draw.text(["0"], [draw.YELLOW], self.arcade.field, True)
        face = animations.sad_face(field)[0]
        self.assertIn(face, phone.frames)
        self.assertEqual(phone.frames[-1], score)
        phone.frames.clear()
        await phone.send(t="join", name="Ada_1")
        await self.play_to_the_end(phone, 5)
        await asyncio.sleep(2.5)
        self.assertNotIn(face, phone.frames, "fireworks instead")
        self.assertGreater(len(phone.frames), 50)
        self.arcade.highscores.entries = [{"name": "x", "score": 50, "time": "2027-01-01T00:00:00+01:00"}] * 30
        for end in ("crash", "left"):
            phone.frames.clear()
            await phone.send(t="join", name="Ada_1")
            await phone.until(phase="ready")
            await phone.send(t="turn", d="up")
            await phone.until(phase="play")
            self.arcade.game.score = 5
            if end == "left":
                await phone.send(t="leave")
            await phone.until(screen="over", reason=end)
            await asyncio.sleep(1.5)
            self.assertIn(face, phone.frames)
            self.assertLess(len(phone.frames), 45, "no fireworks")
            fallen = phone.frames[:phone.frames.index(face)]
            self.assertGreater(len(fallen), 8, "the snake falls apart first")

    async def test_bad_nicknames_do_not_start_a_game(self):
        await self.start()
        phone = await self.phone()
        await phone.until(screen="code")
        for name in ("<b>x</b>", "a b", "x" * 13, "\u00e4", "\u0430dmin", "a\n", "a\0", "---", "", None, 5, ["a"], {"a": 1}, True):
            phone.problem = None
            await phone.send(t="code", code=self.arcade.codes[0], name=name)
            await asyncio.sleep(0.06)
            self.assertEqual((phone.problem, phone.view["screen"]), ("name", "code"), repr(name))
        await phone.send(t="code", code=self.arcade.codes[0], name="ok")
        await phone.until(screen="play")
        await phone.send(t="join", name="other")  # no renaming during a game
        await asyncio.sleep(0.1)
        self.assertEqual(self.arcade.player.name, "ok")

    async def test_scripts_have_a_version(self):
        await self.start()
        for url, names in ((self.urls[0] + "/", ("style.css", "game.js")), (self.urls[1] + "/setup", ("style.css", "setup.js"))):
            async with self.client.get(url) as r:
                page = await r.text()
            for name in names:
                address = re.search(r'"(%s\?v=[0-9a-f]{8})"' % re.escape(name), page)[1]
                async with self.client.get(url.rsplit("/", 1)[0] + "/" + address) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(await r.read(), (ROOT / "sn3k/web" / name).read_bytes())

    async def test_other_sites_cannot_connect(self):
        await self.start()
        with self.assertRaises(WSServerHandshakeError):
            await self.client.ws_connect(self.urls[0] + "/ws", headers={"Origin": "https://evil.example"})

    async def test_nonsense_does_not_stop_the_game(self):
        await self.start()
        for text in ("x", "[]", "{}", '{"t":"turn"}', '{"t":["hello"]}', "9" * 2000):
            ws = await self.client.ws_connect(self.urls[0] + "/ws")
            await ws.send_str(text)
            await ws.receive(timeout=3)
            await ws.close()
        ws = await self.client.ws_connect(self.urls[0] + "/ws")
        await ws.send_str('{"t":"hello","token":{"a":1}}')
        for text in ('{"t":"side","side":[1]}', '{"t":"turn","d":{"a":1}}', '{"t":"code","code":[]}', '{"t":{}}'):
            await ws.send_str(text)
        await ws.close()
        phone = await self.phone()
        await phone.until(screen="code")
        self.assertFalse(self.jobs[2].done())

    async def test_picture_rate(self):
        await self.start()
        phone = await self.phone()
        await self.enter(phone)
        await phone.until(phase="ready")
        self.fake.pictures.clear()
        await phone.send(t="turn", d="up")
        await phone.until(screen="over")
        times = [t for t, _ in self.fake.pictures]
        self.assertGreater(min(b - a for a, b in zip(times, times[1:])), 0.07)


class OldVisits(unittest.TestCase):
    def test_deleted_after_30_days(self):
        with tempfile.TemporaryDirectory() as folder:
            path, now = Path(folder) / "visits.jsonl", datetime.now().astimezone()
            path.write_text("".join(json.dumps({"time": (now - timedelta(days=d)).isoformat(), "address": str(d), "event": "visit"}) + "\n"
                                    for d in (31, 29, 0)) + '{"time": "20')
            visits = Visits(path)
            self.assertEqual([json.loads(line)["address"] for line in path.read_text().splitlines()], ["29", "0"])
            visits.add("visit", "1.2.3.4")
            self.assertEqual(len(path.read_text().splitlines()), 2, "switched off")
            visits.enabled = True
            with patch("sn3k.visits.MAX_BYTES", 1000):
                for _ in range(200):
                    visits.add("visit", "1.2.3.4")
            self.assertLess(path.stat().st_size, 1100)


class Program(unittest.TestCase):
    def test_starts_without_a_curtain_and_stops_cleanly(self):
        with tempfile.TemporaryDirectory() as folder:
            program = subprocess.Popen([sys.executable, "-B", "-m", "sn3k", "--simulate", "--data", folder,
                                        "--public-port", "18000", "--setup-port", "18001"], stderr=subprocess.DEVNULL)
            try:
                opener, answer = urllib.request.build_opener(urllib.request.ProxyHandler({})), None
                end = time.monotonic() + 15
                while answer is None and time.monotonic() < end:
                    try:
                        answer = opener.open("http://127.0.0.1:18000/").status
                    except OSError:
                        time.sleep(0.2)
                time.sleep(1)
                self.assertEqual((answer, program.poll()), (200, None))
                program.terminate()
                self.assertEqual(program.wait(5), 0)
            finally:
                program.kill()


if __name__ == "__main__":
    unittest.main()
