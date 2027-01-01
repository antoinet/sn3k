# Who may play, whose turn it is, and what the curtain shows.
# The same behaviour as ../../sn3k/arcade.py, which explains it. Times are in milliseconds.
import asyncio
import gc
import json
import os
from binascii import hexlify

from . import clock, draw, settings
from .clock import ms
from .rules import TURNS, Game, turn_for

CODE_LIFETIME, ALLOWED_FOR = 300000, 600000
PAGE, SCORE, CODE_BETWEEN_GAMES = 5000, 5000, 8000
TRIES, TRIES_ALL, TRIES_WINDOW = 5, 20, 60000
OFFLINE_AFTER = 60000  # without the relay nobody can play, so the curtain stops advertising
LOG, OLD_LOG, BEST = "games.jsonl", "games_old.jsonl", "best.txt"
LOG_SIZE = 30000       # then it becomes the old log, which is replaced


class Visitor:
    def __init__(self, side):
        self.token = hexlify(os.urandom(8)).decode()
        self.side, self.phone = side, None  # phone: its number at the relay, None while disconnected
        self.allowed_until = -1
        self.away_since = self.last_result = self.sent = None
        self.watching = False

    def allowed(self):
        return ms() < self.allowed_until


class Arcade:
    def __init__(self, values, curtain, relay):
        self.settings, self.curtain, self.relay = values, curtain, relay
        self.field = settings.field(values)
        self.visitors, self.queue = [], []
        self.player = self.game = None
        self.phase = "closed"
        self.codes, self.code_since = [self.new_code(), None], ms()
        self.wrong = {}
        self.setup_until, self.setup_picture = -1, None
        self.last_input = 0
        self.shown = None  # what self.curtain.picture was made from
        self.games = self.read_log()
        try:
            with open(BEST) as file:
                self.best = int(file.read())
        except (OSError, ValueError):
            self.best = 0

    def configure(self, values):
        self.settings, self.field, self.shown = values, settings.field(values), None
        self.curtain.configure(values["curtain_ip"], values["brightness"])
        self.update()

    # -------------------------------------------------------- open or closed
    def in_setup(self):
        return ms() < self.setup_until

    def asleep(self):
        now = clock.local()
        return now is not None and not settings.is_open(self.settings, now[11:16])

    def is_closed(self):
        offline = self.relay.offline_for() > OFFLINE_AFTER or clock.local() is None
        return offline or self.asleep() or not self.curtain.usable()

    def must_stop(self):
        return self.in_setup() or self.is_closed()

    # -------------------------------------------------------- codes
    def new_code(self):
        while True:  # equal chances for all codes
            n = int.from_bytes(os.urandom(2), "big")
            if n < 60000:
                return "%04d" % (n % 10000)

    def try_code(self, visitor, code, address):
        now = ms()
        self.wrong = {k: v for k, v in self.wrong.items() if now - v[1] < TRIES_WINDOW}
        if address in self.wrong and self.wrong[address][0] >= TRIES or sum(v[0] for v in self.wrong.values()) >= TRIES_ALL:
            return "wait"
        if code is None or code not in self.codes:
            self.wrong.setdefault(address, [0, now])[0] += 1
            return "wrong"
        visitor.allowed_until = now + ALLOWED_FOR
        return None

    # -------------------------------------------------------- visitors
    def by_phone(self, phone):
        for v in self.visitors:
            if v.phone == phone:
                return v

    def message(self, phone, m, address):
        # Everything a phone sends ends up here. Its content can be anything.
        kind, v = m.get("t"), self.by_phone(phone)
        if v is None:
            if kind == "hello":
                self.connect(phone, m.get("token"))
        elif kind == "turn":
            if v is self.player and self.game and isinstance(m.get("d"), str) and m["d"] in TURNS:
                self.last_input = ms()
                self.game.turn(turn_for(m["d"], v.side == "behind"))
        elif kind == "code":
            code = m.get("code")
            problem = self.try_code(v, code if isinstance(code, str) else None, address)
            if problem:
                self.relay.send(phone, {"t": "code", "problem": problem})
            else:
                self.join(v)
        elif kind == "join":
            self.join(v)
        elif kind == "side":
            if m.get("side") in ("front", "behind"):
                v.side = m["side"]
        elif kind == "watch":
            v.watching = True
            self.send_board()
        elif kind == "leave":
            v.last_result = None
            if v in self.queue:
                self.queue.remove(v)
            if v is self.player:
                self.player = None
        self.update()

    def connect(self, phone, token):
        found = None
        for v in self.visitors:
            if v.token == token:
                found = v
        if not found:
            found = Visitor(self.settings["default_side"])
            self.visitors.append(found)
        if found.phone is not None:
            self.relay.drop(found.phone)
        found.phone, found.sent, found.away_since, found.watching = phone, None, None, False
        self.relay.send(phone, {"t": "token", "token": found.token})

    def disconnect(self, phone):
        v = self.by_phone(phone)
        if v:
            v.phone, v.away_since = None, ms()

    def disconnect_all(self):
        for v in self.visitors:
            if v.phone is not None:
                self.disconnect(v.phone)

    def forget_old(self):
        for v in self.visitors[:]:
            if v.phone is None and not v.allowed() and v is not self.player:
                self.visitors.remove(v)
                if v in self.queue:
                    self.queue.remove(v)

    def join(self, v):
        if v is self.player or v in self.queue or self.is_closed() or self.settings["need_code"] and not v.allowed():
            return
        v.allowed_until, v.last_result = ms() + ALLOWED_FOR, None
        self.queue.append(v)

    # -------------------------------------------------------- what the phones see
    def view(self, v):
        s = self.settings
        out = {"t": "view", "side": v.side, "swapped": v.side != s["default_side"], "best": self.best}
        busy = self.player is not None or bool(self.queue)
        if v is self.player:
            out.update({"screen": "play", "phase": self.phase, "score": self.game.score if self.game else 0})
        elif self.in_setup() or self.is_closed():
            out.update({"screen": "closed", "why": "hours" if self.asleep() else "setup" if self.in_setup() else "offline",
                        "opens": s["open_from"]})
        elif v in self.queue:
            out.update({"screen": "queue", "place": self.queue.index(v) + 1})
        elif v.last_result:
            out.update({"screen": "over", "allowed": v.allowed() or not s["need_code"]})
            out.update(v.last_result)
        elif s["need_code"] and not v.allowed():
            out.update({"screen": "code", "busy": busy})
        else:
            out.update({"screen": "start", "busy": busy})
        return out

    def update(self):
        for v in self.visitors:
            if v.phone is not None:
                view = self.view(v)
                if view != v.sent:
                    v.sent = view
                    self.relay.send(v.phone, view)

    def send_board(self, dead=False):
        v, game, f = self.player, self.game, self.field
        if v and game and v.phone is not None and v.watching:
            self.relay.send(v.phone, {"t": "board", "snake": game.snake, "target": game.target, "dead": dead,
                                      "edges": [f.left, f.right, f.top, f.bottom],
                                      "hidden": [sorted(f.hidden_columns), sorted(f.hidden_rows)]})

    # -------------------------------------------------------- log
    def read_log(self):
        last = []
        for name in (OLD_LOG, LOG):
            try:
                with open(name) as file:
                    for line in file:
                        try:
                            last = last[-9:] + [json.loads(line)]
                        except ValueError:  # half a line after a power cut
                            pass
            except OSError:
                pass
        return last

    def write_log(self, entry):
        self.games = self.games[-9:] + [entry]
        try:
            with open(LOG, "a") as file:
                file.write(json.dumps(entry) + "\n")
                size = file.tell()
            if size > LOG_SIZE:
                os.rename(LOG, OLD_LOG)
            if entry["score"] > self.best:
                with open(BEST, "w") as file:
                    file.write(str(entry["score"]))
        except OSError as error:
            print("Cannot write the log:", error)

    # -------------------------------------------------------- the curtain
    def text(self, lines, colors, side, fallback=""):
        # Drawing text takes a while, so do it only when something changes.
        key = (tuple(lines), side, self.moving and ms() // 200)
        if key != self.shown:
            self.curtain.picture = draw.text(lines, colors, self.field, side == "behind", fallback, ms() // 200)
            first = self.shown is None or self.shown[:2] != key[:2]
            if first:  # does this text fit, or does it scroll?
                other = draw.text(lines, colors, self.field, side == "behind", fallback, ms() // 200 + 1)
                self.moving = other != self.curtain.picture
                key = (key[0], key[1], self.moving and ms() // 200)
            self.shown = key

    moving = False

    def draw_game(self, game, blink=False, dead=False):
        self.shown = None
        self.curtain.picture = draw.game(game, blink, dead)

    def show_code(self):
        self.text(["CODE", self.codes[0]], [draw.BLUE, draw.WHITE], self.settings["default_side"], "CODE " + self.codes[0])

    async def run(self):
        while True:
            try:
                await self.once()
            except Exception as error:  # one broken game must not stop the curtain for good
                if isinstance(error, MemoryError):
                    raise  # start again
                import sys
                sys.print_exception(error)
                self.player = self.game = None
                await asyncio.sleep(1)

    async def once(self):
        if ms() - self.code_since > CODE_LIFETIME:
            self.codes, self.code_since = [self.new_code(), self.codes[0]], ms()
        self.forget_old()
        if self.in_setup():
            self.phase, self.shown = "setup", None
            self.curtain.turn(True)
            self.curtain.picture = self.setup_picture
        elif self.is_closed():
            self.phase = "closed"
            self.queue.clear()
            # Without a curtain keep asking it to turn on; at night or without the relay turn it off.
            self.curtain.turn(not self.asleep() and self.relay.offline_for() <= OFFLINE_AFTER and clock.local() is not None)
        else:
            self.curtain.turn(True)
            while self.queue and self.queue[0].phone is None:
                self.queue.pop(0)
            if self.queue:
                gc.collect()
                await self.play(self.queue.pop(0))
                await self.show_code_between_games()
                return
            self.phase = "advertise"
            if self.settings["need_code"] and ms() % (2 * PAGE) >= PAGE:
                self.show_code()
            else:
                address = self.settings["address"]
                self.text(draw.address_lines(address), [draw.MINT, draw.YELLOW], self.settings["default_side"], address.upper())
        self.update()
        await asyncio.sleep_ms(100)

    async def show_code_between_games(self):
        end = ms() + CODE_BETWEEN_GAMES
        while (self.settings["need_code"] and self.queue and ms() < end and not self.must_stop()
               and any(v.phone is not None and not v.allowed() for v in self.visitors)):
            self.phase = "advertise"
            self.show_code()
            self.update()
            await asyncio.sleep_ms(200)

    # -------------------------------------------------------- one game
    def interrupted(self, visitor):
        if self.player is not visitor:
            return "left"
        if self.must_stop():
            return "closed"
        if ms() - self.last_input > self.settings["idle_seconds"] * 1000:
            return "idle"

    def gone(self, visitor):
        return visitor.away_since is not None and ms() - visitor.away_since > self.settings["reconnect_seconds"] * 1000

    async def play(self, visitor):
        game = self.game = Game(self.field, self.settings["walls"])
        self.player, self.phase, self.last_input = visitor, "ready", ms()
        reason = started = None
        self.send_board()
        while not game.heading and not reason:
            self.update()
            self.draw_game(game, ms() % 800 > 500)
            await asyncio.sleep_ms(50)
            reason = self.interrupted(visitor) or ("left" if self.gone(visitor) else None)
        if not reason:
            started, began = clock.local(), ms()
            print("A game started")
            if self.settings["ntfy_topic"]:
                self.relay.notify(self.settings["ntfy_topic"], "Somebody started a game on your curtain.")
            reason = await self.moves(visitor, game, began)
            self.write_log({"start": started, "seconds": (ms() - began + 500) // 1000, "score": game.score, "end": reason,
                            "side": visitor.side})
            print("Game over:", game.score, reason)
            visitor.last_result = {"score": game.score, "reason": reason, "record": game.score > self.best}
            self.best = max(self.best, game.score)
            visitor.allowed_until = ms() + ALLOWED_FOR
        elif reason == "idle":
            visitor.last_result = {"score": 0, "reason": "idle", "record": False}
        self.player = self.game = None
        self.phase = "over"
        self.update()
        if started and reason != "closed":
            for i in range(6):
                self.draw_game(game, i % 2 == 1, not game.won)
                await asyncio.sleep_ms(200)
            end = ms() + SCORE
            while ms() < end and not self.must_stop():
                self.text([str(game.score)], [draw.YELLOW], visitor.side)
                self.update()
                await asyncio.sleep_ms(100)

    async def moves(self, visitor, game, began):
        s, self.phase = self.settings, "play"
        self.update()
        due = ms()
        while True:
            reason = self.interrupted(visitor)
            if reason:
                return reason
            if visitor.phone is None:
                self.phase, self.last_input = "paused", ms()
                if self.gone(visitor):
                    return "disconnected"
                self.draw_game(game, ms() % 800 > 500)
                await asyncio.sleep_ms(50)
                continue
            if self.phase == "paused":  # back again: go on with the next turn
                self.update()
                before = self.last_input
                while self.last_input == before and visitor.phone is not None and not self.interrupted(visitor):
                    self.draw_game(game, ms() % 800 > 500)
                    await asyncio.sleep_ms(50)
                if self.last_input == before:
                    continue
                self.phase, due = "play", ms()
                self.update()
            if self.queue and ms() - began > s["max_game_seconds"] * 1000:
                return "time"
            result = game.step()
            self.send_board(result == "over" and not game.won)
            if result == "over":
                return "won" if game.won else "crash"
            self.draw_game(game)
            if result == "ate":
                self.update()
            gc.collect()  # a little every step is better than a long pause now and then
            due = max(due + int(1000 / min(s["top_speed"], s["start_speed"] + 0.15 * game.score)), ms())
            await asyncio.sleep_ms(due - ms())
