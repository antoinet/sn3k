"""Who may play, whose turn it is, and what the curtain shows. Knows nothing about HTTP.

One loop (run) decides everything in order: closed, setup, the next player, or advertising. Visitors only
change small things (a code, a turn), so no locks are needed.
"""
import asyncio
import json
import logging
import random
import secrets
import time
from datetime import datetime

from . import animations, config, draw
from .game import TURNS, Game, turn_for

log = logging.getLogger("sn3k")

CODE_LIFETIME = 300          # a new code every 5 minutes; the previous one stays valid for as long
ALLOWED_FOR = 600            # how long after the last game a visitor can play again without a new code
ADDRESS_SECONDS, ENDING_SECONDS, CODE_SECONDS = 5, 3, 5
SCORE_SECONDS = 3
FRAME = 0.1                  # seconds per picture of an animation
CODE_BETWEEN_GAMES = 8       # shown between games if somebody without a code is waiting
TRIES, TRIES_ALL, TRIES_WINDOW = 5, 20, 60  # wrong codes per address, and from everybody, in this many seconds


class Visitor:
    def __init__(self, side):
        self.token = secrets.token_urlsafe(16)
        self.side = side
        self.allowed_until = 0.0
        self.channel = None          # has send(dict); None while disconnected
        self.name = None             # the nickname, already checked
        self.address = None          # only for the optional log of visits
        self.watching = False        # wants the live view
        self.away_since = None
        self.last_result = None      # {"score": 3, "reason": "crash"} after a game
        self.sent = None

    @property
    def allowed(self):
        return time.monotonic() < self.allowed_until


class Arcade:
    def __init__(self, settings, curtain, log_path, notify=None, rng=None, visits=None, highscores=None):
        self.visits, self.highscores = visits, highscores
        self.settings, self.curtain, self.log_path = settings, curtain, log_path
        self.notify, self.rng = notify, rng or random.Random()
        self.field = config.field(settings)
        self.visitors = {}
        self.queue = []
        self.player = None
        self.game = None
        self.phase = "closed"        # closed, setup, advertise, ready, play, paused, over
        self.codes = [self._new_code(), None]
        self.code_since = time.monotonic()
        self.wrong = {}              # address -> [count, time of the first]; only in memory
        self.setup_until = 0.0
        self.setup_picture = None
        self.last_input = 0.0
        self.input = asyncio.Event()
        self.best = max((g.get("score", 0) for g in self.read_log()), default=0)
        if highscores and highscores.entries:
            self.best = max(self.best, highscores.entries[0]["score"])

    # ------------------------------------------------------------ settings
    def configure(self, settings):
        self.settings, self.field = settings, config.field(settings)
        if self.visits:
            self.visits.enabled = settings["log_addresses"]
        self.curtain.configure(settings["curtain_ip"], settings["brightness"])
        self.update()

    def in_setup(self):
        return time.monotonic() < self.setup_until

    def is_closed(self):
        return not config.is_open(self.settings) or not self.curtain.usable

    def must_stop(self):
        return self.in_setup() or self.is_closed()

    # ------------------------------------------------------------ codes
    def _new_code(self):
        return f"{secrets.randbelow(10000):04}"

    def refresh_code(self):
        if time.monotonic() - self.code_since > CODE_LIFETIME:
            self.codes = [self._new_code(), self.codes[0]]
            self.code_since = time.monotonic()

    def try_code(self, visitor, code, address):
        """Returns None if the code is right, otherwise "wrong" or "wait"."""
        now = time.monotonic()
        self.wrong = {k: v for k, v in self.wrong.items() if now - v[1] < TRIES_WINDOW}
        if self.wrong.get(address, [0])[0] >= TRIES or sum(v[0] for v in self.wrong.values()) >= TRIES_ALL:
            return "wait"
        if code not in [c for c in self.codes if c]:
            self.wrong.setdefault(address, [0, now])[0] += 1
            return "wrong"
        visitor.allowed_until = now + ALLOWED_FOR
        return None

    # ------------------------------------------------------------ visitors
    def connect(self, token, channel):
        """Returns the visitor, the known one if the phone comes back with its token."""
        visitor = self.visitors.get(token)
        if visitor is None:
            visitor = Visitor(self.settings["default_side"])
            self.visitors[visitor.token] = visitor
        old, visitor.channel, visitor.sent, visitor.away_since = visitor.channel, channel, None, None
        visitor.watching = False
        if old:
            old.replaced()
        self.input.set()
        return visitor

    def disconnect(self, visitor, channel):
        if visitor.channel is channel:
            visitor.channel, visitor.away_since = None, time.monotonic()
            self.input.set()

    def forget_old(self):
        for token, v in list(self.visitors.items()):
            if v.channel is None and not v.allowed and v is not self.player:
                del self.visitors[token]
                if v in self.queue:
                    self.queue.remove(v)

    def join(self, visitor):
        if visitor is self.player or visitor in self.queue or self.is_closed():
            return
        if visitor.name is None or self.settings["need_code"] and not visitor.allowed:
            return
        visitor.allowed_until = time.monotonic() + ALLOWED_FOR
        visitor.last_result = None
        self.queue.append(visitor)
        self.input.set()
        self.update()

    def rename(self, visitor, name):
        """Not during a game or while waiting for one."""
        if visitor is not self.player and visitor not in self.queue:
            visitor.name = name

    def send_scores(self, visitor=None):
        """The high scores, to one visitor or to everybody. They need no code."""
        if self.highscores:
            for v in [visitor] if visitor else self.visitors.values():
                if v.channel:
                    v.channel.send({"t": "scores", "scores": self.highscores.entries})

    def leave(self, visitor):
        if visitor in self.queue:
            self.queue.remove(visitor)
        if visitor is self.player:
            self.player = None
            self.input.set()
        self.update()

    def turn(self, visitor, name):
        if visitor is not self.player or not self.game or name not in TURNS:
            return
        self.last_input = time.monotonic()
        self.game.turn(turn_for(name, visitor.side == "behind"))
        self.input.set()

    def choose_side(self, visitor, side):
        if side in ("front", "behind"):
            visitor.side = side
            self.update()

    # ------------------------------------------------------------ what the phones see
    def view(self, v):
        """Everything a phone needs to draw its screen."""
        out = {"side": v.side, "swapped": v.side != self.settings["default_side"],
               "name": v.name, "notice": self.settings["log_addresses"], "best": self.best, "address": self.settings["address"]}
        if v is self.player:
            out.update(screen="play", phase=self.phase, score=self.game.score if self.game else 0)
        elif self.in_setup() or self.is_closed():
            hours = not config.is_open(self.settings)
            out.update(screen="closed", why="hours" if hours else "offline" if not self.in_setup() else "setup",
                       opens=self.settings["open_from"])
        elif v in self.queue:
            out.update(screen="queue", place=self.queue.index(v) + 1)
        elif v.last_result:
            out.update(screen="over", allowed=v.allowed or not self.settings["need_code"], **v.last_result)
        elif self.settings["need_code"] and not v.allowed:
            out.update(screen="code", busy=self.player is not None or bool(self.queue))
        else:
            out.update(screen="start", busy=self.player is not None or bool(self.queue))
        return out

    def update(self):
        for v in self.visitors.values():
            if v.channel:
                view = self.view(v)
                if view != v.sent:
                    v.sent = view
                    v.channel.send({"t": "view", **view})

    def watch(self, visitor):
        visitor.watching = True
        self.send_board()

    def send_board(self, dead=False):
        """The live view. Only the player gets it: the curtain is the place to watch others."""
        v, game, f = self.player, self.game, self.field
        if v and game and v.channel and v.watching:
            v.channel.send({"t": "board", "snake": list(game.snake), "target": game.target, "dead": dead,
                            "edges": [f.left, f.right, f.top, f.bottom],
                            "hidden": [sorted(f.hidden_columns), sorted(f.hidden_rows)]})

    # ------------------------------------------------------------ log
    def read_log(self, last=None):
        try:
            lines = self.log_path.read_text("utf-8").splitlines()
        except FileNotFoundError:
            return []
        games = []
        for line in lines[-last:] if last else lines:
            try:
                games.append(json.loads(line))
            except ValueError:  # half a line after a power cut
                continue
        return games

    def write_log(self, entry):
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as file:
                file.write(json.dumps(entry) + "\n")
        except OSError as error:
            log.error("Cannot write the log: %s", error)

    # ------------------------------------------------------------ the curtain
    def text(self, lines, colors, side, tick=0, fallback=None):
        self.curtain.picture = draw.text(lines, colors, self.field, side == "behind", fallback, tick)

    async def nap(self, seconds):
        """Wait, but not longer than until the next input, connection or disconnection."""
        self.input.clear()
        try:
            await asyncio.wait_for(self.input.wait(), max(0.001, seconds))
        except asyncio.TimeoutError:
            pass

    async def run(self):
        while True:
            try:
                await self.once()
            except asyncio.CancelledError:
                raise
            except Exception:  # one broken game must not stop the curtain for good
                log.exception("Unexpected error")
                self.player = self.game = None
                await asyncio.sleep(1)

    async def once(self):
        self.refresh_code()
        self.forget_old()
        if self.visits:
            self.visits.daily()
        if self.in_setup():
            self.phase = "setup"
            self.curtain.turn(True)
            self.curtain.picture = self.setup_picture or draw.setup_pattern(self.field)
            self.update()
            await asyncio.sleep(0.1)
        elif not config.is_open(self.settings):
            self.phase = "closed"
            self.queue.clear()
            self.curtain.turn(False)
            self.update()
            await asyncio.sleep(0.5)
        elif not self.curtain.usable:
            self.phase = "closed"
            self.queue.clear()
            self.curtain.turn(True)
            self.update()
            await asyncio.sleep(0.5)
        else:
            self.curtain.turn(True)
            while self.queue and self.queue[0].channel is None:
                self.queue.pop(0)
            if self.queue:
                await self.play(self.queue.pop(0))
                await self.show_code_between_games()
            else:
                await self.advertise()

    async def advertise(self):
        """One moment of advertising: the parts of the address and the code take turns."""
        self.phase = "advertise"
        self.update()
        s = self.settings
        address, side, pages = s["address"], s["default_side"], []
        if s["show_address"] or not s["need_code"]:
            parts = draw.address_pages(address, self.field, side == "behind")
            pages = [(ADDRESS_SECONDS if i == 0 else ENDING_SECONDS, lines) for i, lines in enumerate(parts)]
        if s["need_code"]:
            pages.append((CODE_SECONDS, None))
        moment, tick = time.monotonic() % sum(seconds for seconds, _ in pages), int(time.monotonic() * 8)
        for i, (seconds, lines) in enumerate(pages):
            if moment < seconds:
                break
            moment -= seconds
        if lines is None:
            self.show_code()
        elif i == 0:
            colors = [draw.MINT, draw.YELLOW if len(lines) > 1 and lines[1].startswith(".") else draw.MINT]
            self.text(lines, colors, side, tick, address)
        else:
            self.text(lines, [draw.YELLOW], side, tick)
        await self.nap(0.1)

    def show_code(self):
        side, code = self.settings["default_side"], self.codes[0]
        lines = draw.code_lines(code, self.field, side == "behind")
        colors = [draw.BLUE if lines[0] == "CODE" else draw.WHITE, draw.WHITE]
        self.text(lines, colors, side, int(time.monotonic() * 8), "CODE " + code)

    async def show_code_between_games(self):
        """Without this, people who arrive during a game would never see the code while others keep playing."""
        end = time.monotonic() + CODE_BETWEEN_GAMES
        while (self.settings["need_code"] and self.queue and time.monotonic() < end and not self.must_stop()
               and any(v.channel and not v.allowed for v in self.visitors.values())):
            self.phase = "advertise"
            self.show_code()
            self.update()
            await self.nap(0.2)

    # ------------------------------------------------------------ one game
    def interrupted(self, visitor):
        """A reason to end the game now, or None."""
        if self.player is not visitor:
            return "left"
        if self.must_stop():
            return "closed"
        if time.monotonic() - self.last_input > self.settings["idle_seconds"]:
            return "idle"
        return None

    async def play(self, visitor):
        s = self.settings
        game = self.game = Game(self.field, s["walls"], self.rng)
        name = visitor.name
        self.player, self.phase = visitor, "ready"
        self.last_input = time.monotonic()
        reason = started = None
        self.send_board()
        # The snake blinks until the first turn.
        while not game.heading and not reason:
            self.update()
            self.curtain.picture = draw.game(game, blink=time.monotonic() % 0.8 > 0.5)
            await self.nap(0.1)
            reason = self.interrupted(visitor) or ("left" if self.gone(visitor) else None)
        if not reason:
            started, began = datetime.now().astimezone(), time.monotonic()
            log.info("%s started a game", name)
            if self.notify:
                self.notify(name)
            reason = await self.moves(visitor, game, began)
            entry = {"start": started.isoformat(timespec="seconds"), "seconds": round(time.monotonic() - began),
                     "score": game.score, "end": reason, "side": visitor.side,
                     "name": name}
            self.write_log(entry)
            if self.visits:
                self.visits.add("game", visitor.address, name=name, score=game.score, seconds=entry["seconds"])
            log.info("Game over: %s, score %s, %s", name, game.score, reason)
            record = game.score > self.best
            self.best = max(self.best, game.score)
            visitor.last_result = {"score": game.score, "reason": reason, "record": record}
            visitor.allowed_until = time.monotonic() + ALLOWED_FOR
            placed = bool(self.highscores) and self.highscores.add(name, game.score)
            if placed:
                self.send_scores()
        elif reason == "idle":
            visitor.last_result = {"score": 0, "reason": "idle", "record": False}
        self.player = self.game = None
        self.phase = "over"
        self.update()
        if started and reason != "closed":
            await self.show_end(game, visitor, reason, placed)

    def gone(self, visitor):
        """True once the phone has been away for too long."""
        away = visitor.away_since
        return away is not None and time.monotonic() - away > self.settings["reconnect_seconds"]

    async def moves(self, visitor, game, began):
        s, self.phase = self.settings, "play"
        self.update()
        due = time.monotonic()
        while True:
            reason = self.interrupted(visitor)
            if reason:
                return reason
            if visitor.channel is None:
                self.phase = "paused"
                self.last_input = time.monotonic()
                if self.gone(visitor):
                    return "disconnected"
                self.curtain.picture = draw.game(game, blink=time.monotonic() % 0.8 > 0.5)
                await self.nap(0.1)
                continue
            if self.phase == "paused":  # back again: go on with the next turn
                self.update()
                before = self.last_input
                while self.last_input == before and visitor.channel and not self.interrupted(visitor):
                    self.curtain.picture = draw.game(game, blink=time.monotonic() % 0.8 > 0.5)
                    await self.nap(0.1)
                if self.last_input == before:
                    continue
                self.phase, due = "play", time.monotonic()
                self.update()
            if self.queue and time.monotonic() - began > s["max_game_seconds"]:
                return "time"
            result = game.step()
            self.send_board(dead=result == "over" and not game.won)
            if result == "over":
                return "won" if game.won else "crash"
            self.curtain.picture = draw.game(game)
            if result == "ate":
                self.update()
            speed = min(s["top_speed"], s["start_speed"] + 0.15 * game.score)
            due = max(due + 1 / speed, time.monotonic())
            await asyncio.sleep(due - time.monotonic())

    async def show_end(self, game, visitor, reason, placed):
        """How the game ended, without words: fireworks for a place in the high scores, otherwise a sad face."""
        pictures = []
        if reason == "crash":
            pictures += animations.crash(game.snake, self.field)
        if placed or game.won:
            pictures += animations.fireworks(self.field)
        elif reason == "crash":
            pictures += animations.sad_face(self.field)
        else:
            pictures += [draw.game(game, blink=i // 2 % 2 == 1, dead=True) for i in range(12)]
        score = draw.text([str(game.score)], [draw.YELLOW], self.field, visitor.side == "behind")
        pictures += [score] * round(SCORE_SECONDS / FRAME)
        shown = None
        for picture in pictures:
            if self.must_stop():
                return
            self.curtain.picture = picture
            if picture != shown and visitor.channel and visitor.watching and visitor is not self.player:
                visitor.channel.send({"t": "frame", "picture": picture.hex()})  # the live view
            shown = picture
            self.update()
            await asyncio.sleep(FRAME)
