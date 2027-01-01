"""The ESP32 version.

Same: its pictures and rules must equal those of the Raspberry Pi version. Runs everywhere.
Together: the real relay, the real ESP32 code in MicroPython, and a fake curtain. Runs only if you name the tools:
    MICROPYTHON=/path/to/micropython WRANGLER=/path/to/wrangler python3 -m unittest tests.test_esp32
"""
import asyncio
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from aiohttp import ClientSession, ClientWebSocketResponse

from sn3k import config, curtain, draw
from sn3k.game import Field, Game

from .test_play import FakeCurtain, Phone

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "esp32"))
from app import draw as small_draw  # noqa: E402
from app import image, rules  # noqa: E402

MICROPYTHON, WRANGLER = os.environ.get("MICROPYTHON"), os.environ.get("WRANGLER")
TOKEN = "a-test-token-that-is-long-enough"


def rgb(picture):
    return b"".join(small_draw.PALETTE[i] for i in picture)


class Same(unittest.TestCase):
    FIELDS = [(c, r) for c in ("", "0, 9, 18-19", "0-1, 9-10, 18-19", "0-4, 15-19", "3, 7, 11") for r in ("", "8, 17-19", "0-2, 10")]

    def fields(self):
        for columns, rows in self.FIELDS:
            c, r = config.parse_ranges(columns), config.parse_ranges(rows)
            yield Field(c, r), rules.Field(c, r)

    def decode(self, picture):
        packets = image.packets(picture)
        data = bytes(packets[0][4:19]) + b"".join(bytes(p[2:19]) for p in packets[1:-1])
        self.assertEqual(len(packets) - 1, packets[0][3])
        size = int.from_bytes(data[10:12], "little")
        self.assertEqual(int.from_bytes(data[7:9], "little"), size + 9)
        # The frame around the picture is the same as in the version that was tried on a real curtain.
        reference = curtain.drawing(rgb(picture))
        known = reference[0][4:19] + b"".join(p[2:19] for p in reference[1:-1])
        known_size = int.from_bytes(known[10:12], "little")
        self.assertEqual(data[:7], known[:7])
        self.assertEqual(data[12:12 + 33], known[12:12 + 33])
        self.assertEqual(data[12 + size - 12:].rstrip(b"\0"), known[12 + known_size - 12:].rstrip(b"\0"))
        self.assertEqual(packets[-1], reference[-1])
        length = int.from_bytes(data[45:49], "big")
        self.assertEqual(zlib.crc32(data[49:53 + length]), int.from_bytes(data[53 + length:57 + length], "big"))
        return FakeCurtain.decode(data)

    def test_random_pictures_survive_the_encoder(self):
        rng = random.Random(3)
        for _ in range(400):
            picture = bytearray(400)
            for _ in range(rng.choice((0, 1, 5, 30, 200, 400))):
                picture[rng.randrange(400)] = rng.randrange(len(small_draw.PALETTE))
            self.assertEqual(self.decode(picture), rgb(picture))

    def test_same_text_and_zones(self):
        for big, small in self.fields():
            self.assertEqual(rgb(small_draw.zones(small)), draw.setup_pattern(big))
            for lines in (["SN3K", ".CH"], ["CODE", "4826"], ["128"], ["LONG-NAME", ".ORG"]):
                for mirrored in (False, True):
                    for tick in (0, 31):
                        self.assertEqual(rgb(small_draw.text(lines, [1, 2], small, mirrored, "".join(lines), tick)),
                                         draw.text(lines, [draw.MINT, draw.YELLOW], big, mirrored, "".join(lines), tick))

    def test_same_game(self):
        for big, small in self.fields():
            for seed in range(10):
                rng = random.Random(seed)
                a, b = Game(big, seed % 2 == 0), rules.Game(small, seed % 2 == 0)
                self.assertEqual(list(a.snake), b.snake)
                for _ in range(300):
                    direction = rng.choice(list(rules.TURNS.values()))
                    a.turn(direction), b.turn(direction)
                    b.target = a.target
                    self.assertTrue(small.visible(*b.new_target()))
                    result = a.step()
                    self.assertEqual(result, b.step())
                    self.assertEqual((list(a.snake), a.score), (b.snake, b.score))
                    if result == "over":
                        break


class Targets(unittest.TestCase):
    def test_every_free_place_gets_targets(self):
        game = rules.Game(rules.Field({0, 9, 18, 19}, {8, 17, 18, 19}))
        free = {(x, y) for x in game.field.columns for y in game.field.rows} - set(game.snake)
        self.assertEqual({game.new_target() for _ in range(6000)}, free)
        game.snake = list(free)[1:] + game.snake
        self.assertEqual(game.new_target(), list(free)[0])
        game.snake.append(list(free)[0])
        self.assertIsNone(game.new_target())


@unittest.skipUnless(MICROPYTHON and WRANGLER, "needs MICROPYTHON and WRANGLER")
class Together(unittest.IsolatedAsyncioTestCase):
    HEAP = os.environ.get("HEAP", "260k")
    SECURE = False

    @classmethod
    def setUpClass(cls):
        cls.state = tempfile.TemporaryDirectory()
        cls.relay = subprocess.Popen(
            [WRANGLER, "dev", "--port", "18787", "--ip", "127.0.0.1", "--var", "DEVICE_TOKEN:" + TOKEN, "--persist-to", cls.state.name,
             "--show-interactive-dev-session=false"], cwd=ROOT / "relay", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, env={**os.environ, "WRANGLER_SEND_METRICS": "false"})

    @classmethod
    def tearDownClass(cls):
        os.killpg(cls.relay.pid, signal.SIGTERM)
        cls.relay.wait(10)
        cls.state.cleanup()

    async def asyncSetUp(self):
        self.folder = tempfile.TemporaryDirectory()
        loop = asyncio.get_running_loop()
        self.transport, self.fake = await loop.create_datagram_endpoint(FakeCurtain, local_addr=("127.0.0.1", 4003))
        self.client, self.phones, self.esp, self.url = ClientSession(), [], None, "http://127.0.0.1:18787"
        end = time.monotonic() + 40
        while True:
            try:
                async with self.client.get(self.url + "/") as r:
                    if r.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() > end:
                self.fail("the relay does not start")
            await asyncio.sleep(0.3)

    def start_esp(self, token=TOKEN, relay="127.0.0.1:18787"):
        self.log = open(Path(self.folder.name) / "out.txt", "w+")
        code = (f"import sys; sys.path.insert(0, {str(ROOT / 'esp32')!r}); from app import run; "
                f"run.start({relay!r}, {token!r}, {self.SECURE}, 18080, {str(ROOT / 'sn3k/web')!r})")
        self.esp = subprocess.Popen([MICROPYTHON, "-X", "heapsize=" + self.HEAP, "-c", code], cwd=self.folder.name,
                                    stdout=self.log, stderr=self.log)

    def stop_esp(self):
        self.esp.kill()
        self.esp.wait()
        self.log.close()

    async def start(self, **settings):
        values = {"open_from": "00:00", "open_until": "00:00", "curtain_ip": "127.0.0.1", "start_speed": 9.0, "top_speed": 9.0, **settings}
        (Path(self.folder.name) / "config.json").write_text(json.dumps(values))
        self.start_esp()
        await self.until(lambda s: s["phase"] == "advertise")

    async def setup(self):
        async with self.client.get("http://127.0.0.1:18080/setup/state") as r:
            return json.loads(await r.read())

    async def until(self, wanted, seconds=15):
        end = time.monotonic() + seconds
        while True:
            try:
                state = await self.setup()
                if wanted(state):
                    return state
            except OSError:
                state = None
            if time.monotonic() > end:
                self.log.seek(0)
                self.fail(f"{state}\n{self.log.read()}")
            await asyncio.sleep(0.1)

    async def asyncTearDown(self):
        for phone in self.phones:
            phone.reader.cancel()
            await phone.ws.close()
        await self.client.close()
        if self.esp:
            self.assertIsNone(self.esp.poll(), (Path(self.folder.name) / "out.txt").read_text())
            self.esp.kill()
            self.esp.wait()
            self.assertNotIn("Traceback", (Path(self.folder.name) / "out.txt").read_text())
            self.log.close()
        self.transport.close()
        self.folder.cleanup()

    async def phone(self, token=""):
        ws: ClientWebSocketResponse = await self.client.ws_connect(self.url.replace("http", "ws") + "/ws")
        phone = Phone(ws)
        self.phones.append(phone)
        await phone.send(t="hello", token=token)
        return phone

    async def enter(self, phone):
        await phone.until(screen="code")
        await phone.send(t="code", code=(await self.setup())["code"])

    async def test_a_whole_game(self):
        await self.start(hidden_columns="0, 9, 18-19")
        phone, other = await self.phone(), await self.phone()
        await phone.send(t="watch")
        await self.enter(phone)
        await phone.until(screen="play", phase="ready")
        await other.until(screen="code", busy=True)
        self.fake.pictures.clear()
        await phone.send(t="turn", d="left")  # seen from behind, so the snake goes right
        await phone.until(phase="play")
        view = await phone.until(screen="over")
        self.assertEqual((view["reason"], view["allowed"]), ("crash", True))
        heads = [b["snake"][0][0] for b in phone.boards if not b["dead"]]
        self.assertEqual(heads[-1], 17, "the hidden edge is a wall")
        self.assertTrue(phone.boards[-1]["dead"])
        self.assertEqual(other.boards, [])
        times = [t for t, _ in self.fake.pictures]
        self.assertGreater(min(b - a for a, b in zip(times, times[1:])), 0.06)
        state = await self.until(lambda s: s["phase"] == "advertise")
        self.assertEqual(len(state["games"]), 1)
        self.assertRegex(state["games"][0]["start"], r"^20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        await phone.send(t="join")
        await phone.until(screen="play")

    async def test_codes_queue_and_return(self):
        await self.start(start_speed=1.0, top_speed=1.0)
        first, second = await self.phone(), await self.phone()
        await first.until(screen="code")
        await first.send(t="join")
        await first.send(t="code", code="12345")
        await asyncio.sleep(0.4)
        self.assertEqual((first.problem, first.view["screen"]), ("wrong", "code"))
        await self.enter(first)
        await first.until(screen="play")
        await self.enter(second)
        await second.until(screen="queue", place=1)
        await first.send(t="turn", d="up")
        await first.until(phase="play")
        await first.ws.close()
        await self.until(lambda s: s["phase"] == "paused")
        again = await self.phone(first.token)
        await again.until(screen="play", phase="paused")
        await again.send(t="turn", d="left")
        await again.until(phase="play")
        await again.send(t="leave")
        await second.until(screen="play", seconds=20)
        for _ in range(4):
            await again.send(t="code", code="x")
        await again.send(t="code", code="y")
        await asyncio.sleep(0.5)
        self.assertEqual(again.problem, "wait")

    async def test_relay_without_and_with_the_esp32(self):
        phone = await self.phone()
        await phone.until(screen="closed", why="offline")
        self.start_esp("a-wrong-token-that-is-long-enough")
        await asyncio.sleep(2)
        self.assertFalse((await self.setup())["relay"])
        self.stop_esp()
        await self.start()
        await asyncio.sleep(0.3)
        self.assertTrue(phone.ws.closed, "phones connect again when the ESP32 arrives")
        phone = await self.phone()
        await phone.until(screen="code")
        self.stop_esp()
        await phone.until(screen="closed", why="offline")
        self.start_esp()
        await self.until(lambda s: s["phase"] == "advertise")

    async def test_nonsense_and_public_pages(self):
        await self.start()
        for text in ("x", "[]", "{}", "null", '{"t":1}', "9" * 700):
            ws = await self.client.ws_connect(self.url.replace("http", "ws") + "/ws")
            await ws.send_str(text)
            self.assertTrue((await ws.receive(timeout=5)).type.name in ("CLOSE", "CLOSED"), text)
        phone = await self.phone({"a": [1]})
        for text in ('{"t":"side","side":[1]}', '{"t":"turn","d":{"a":1}}', '{"t":"code","code":[]}', '{"t":"code"}', '{"t":"hello"}'):
            await phone.ws.send_str(text)
        await phone.until(screen="code")
        for path, status in (("/", 200), ("/game.js", 200), ("/style.css", 200), ("/setup", 404), ("/setup.html", 404), ("/setup.js", 404),
                             ("/device", 426)):
            async with self.client.get(self.url + path) as r:
                self.assertEqual(r.status, status, path)
                self.assertIn("default-src 'none'", r.headers["Content-Security-Policy"])
        home = "http://127.0.0.1:18080"
        for headers in ({"Host": "evil.example"}, {"Origin": "https://evil.example"}):
            async with self.client.get(home + "/setup/state", headers=headers) as r:
                self.assertEqual(r.status, 403)
        async with self.client.post(home + "/setup/save", data="{}") as r:
            self.assertEqual(r.status, 415)
        async with self.client.post(home + "/setup/save", json={"hidden_columns": "0-19"}) as r:
            self.assertEqual(r.status, 400)
        async with self.client.post(home + "/setup/save", json={"hidden_columns": "10,9", "brightness": 30}) as r:
            self.assertEqual((await r.json())["settings"]["hidden_columns"], "9-10")
        for page in ("/setup", "/setup.js", "/style.css"):
            async with self.client.get(home + page) as r:
                self.assertEqual(r.status, 200)
                self.assertGreater(len(await r.read()), 1000)
        self.assertEqual(json.loads((Path(self.folder.name) / "config.json").read_text())["brightness"], 30)

    async def test_night(self):
        hour = time.gmtime().tm_hour + 1  # Zurich is one or two hours ahead; both are outside these hours
        await self.start()
        phone = await self.phone()
        await phone.until(screen="code")
        async with self.client.post("http://127.0.0.1:18080/setup/save",
                                    json={"open_from": f"{(hour + 4) % 24:02}:00", "open_until": f"{(hour + 5) % 24:02}:00"}) as r:
            self.assertEqual(r.status, 200)
        await phone.until(screen="closed", why="hours")
        await asyncio.sleep(0.3)
        self.assertEqual(self.fake.on, 0)


if __name__ == "__main__":
    unittest.main()
