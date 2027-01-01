"""Game rules, settings and text layout."""
import json
import random
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from sn3k import SIZE, animations, config, curtain, draw
from sn3k.highscores import Highscores, check_name
from sn3k.game import DOWN, LEFT, RIGHT, UP, Field, Game, turn_for

WINDOW = {"hidden_columns": "0-1, 9-10, 18-19", "hidden_rows": "0, 9-10, 19"}


def lit(picture):
    return {(i % SIZE, i // SIZE) for i in range(SIZE * SIZE) if any(picture[i * 3:i * 3 + 3])}


class Rules(unittest.TestCase):
    def setUp(self):
        self.field = config.field(WINDOW)
        self.game = Game(self.field, rng=random.Random(1))

    def place(self, *snake, heading=RIGHT, target=None):
        self.game.snake.clear()
        self.game.snake.extend(snake)
        self.game.heading, self.game.target = heading, target

    def test_field_edges_and_middle(self):
        f = self.field
        self.assertEqual((f.left, f.right, f.top, f.bottom), (2, 17, 1, 18))
        self.assertTrue(f.inside((9, 9)))
        self.assertFalse(f.visible((9, 5)))
        self.assertFalse(f.inside((1, 5)))

    def test_targets_are_never_hidden(self):
        for seed in range(2000):
            game = Game(self.field, rng=random.Random(seed))
            self.assertTrue(self.field.visible(game.target))
            self.assertNotIn(game.target, game.snake)

    def test_starts_visible(self):
        self.assertTrue(all(self.field.visible(c) for c in self.game.snake))

    def test_passes_behind_the_middle(self):
        self.place((8, 5), (7, 5), (6, 5))
        for _ in range(3):
            self.assertEqual(self.game.step(), "moved")
        self.assertEqual(self.game.snake[0], (11, 5))

    def test_hidden_edge_is_a_wall(self):
        self.place((17, 5), (16, 5), (15, 5))
        self.assertEqual(self.game.step(), "over")

    def test_wraps_around_the_visible_edge(self):
        self.game.walls = False
        self.place((17, 5), (16, 5), (15, 5))
        self.game.step()
        self.assertEqual(self.game.snake[0], (2, 5))

    def test_eating_grows(self):
        self.place((5, 5), (4, 5), (3, 5), target=(6, 5))
        self.assertEqual(self.game.step(), "ate")
        self.assertEqual((self.game.score, len(self.game.snake)), (1, 4))

    def test_following_the_tail_is_allowed(self):
        self.place((5, 5), (5, 6), (6, 6), (6, 5))
        self.assertEqual(self.game.step(), "moved")

    def test_biting_itself_ends_the_game(self):
        self.place((5, 5), (5, 6), (6, 6), (6, 5), (6, 4))
        self.assertEqual(self.game.step(), "over")

    def test_no_reverse_and_two_quick_turns(self):
        self.place((5, 5), (4, 5), (3, 5))
        self.assertFalse(self.game.turn(LEFT))
        self.assertTrue(self.game.turn(UP))
        self.assertFalse(self.game.turn(DOWN))
        self.assertTrue(self.game.turn(LEFT))
        self.assertFalse(self.game.turn(DOWN))
        self.game.step(), self.game.step()
        self.assertEqual(self.game.snake[0], (4, 4))

    def test_first_turn_may_go_anywhere(self):
        for direction in (UP, DOWN, LEFT, RIGHT):
            game = Game(self.field)
            game.turn(direction)
            self.assertEqual(game.step() in ("moved", "ate"), True)

    def test_filling_everything_wins(self):
        cells = [(x, y) for y in self.field.rows for x in self.field.columns]
        last = (2, 1)
        cells.remove(last)
        cells.remove((3, 1))
        self.place((3, 1), *cells, heading=LEFT, target=last)
        self.assertEqual(self.game.step(), "over")
        self.assertTrue(self.game.won)

    def test_behind_swaps_left_and_right_only(self):
        self.assertEqual(turn_for("left", True), RIGHT)
        self.assertEqual(turn_for("left", False), LEFT)
        self.assertEqual(turn_for("up", True), UP)

    def test_too_little_space(self):
        with self.assertRaises(ValueError):
            Field(range(16))


class Settings(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(config.parse_ranges(" 0-1, 9 ,"), {0, 1, 9})
        self.assertEqual(config.format_ranges({10, 9, 0, 19}), "0, 9-10, 19")
        for bad in ("20", "5-2", "x", "-1"):
            with self.assertRaises(ValueError):
                config.parse_ranges(bad)

    def test_bad_settings(self):
        for bad in ({"brightness": 0}, {"brightness": True}, {"walls": 1}, {"default_side": "left"}, {"open_from": "24:00"},
                    {"curtain_ip": "curtain"}, {"ntfy_topic": "file:///etc/passwd"}, {"start_speed": 9.0}, {"extra": 1},
                    {"hidden_columns": "0-19"}, {"brightness": float("nan")}):
            with self.assertRaises(ValueError, msg=bad):
                config.check(bad)
        self.assertEqual(config.check({}), config.DEFAULTS)

    def test_opening_hours(self):
        def at(start, end, hour):
            return config.is_open({"open_from": start, "open_until": end}, datetime(2027, 1, 1, hour))
        self.assertEqual([at("07:00", "22:00", h) for h in (6, 7, 21, 22)], [False, True, True, False])
        self.assertEqual([at("17:00", "01:00", h) for h in (16, 17, 0, 1)], [False, True, True, False])
        self.assertTrue(at("08:00", "08:00", 3))


class Text(unittest.TestCase):
    def test_avoids_hidden_places(self):
        field = config.field(WINDOW)
        for lines in (["SN3K", ".CH"], ["CODE", "0000"], ["7"], ["128"]):
            for mirrored in (False, True):
                cells = lit(draw.text(lines, [draw.MINT, draw.MINT], field, mirrored))
                self.assertTrue(cells)
                self.assertTrue(all(field.visible(c) for c in cells), lines)

    def test_large_letters_where_they_fit(self):
        window, narrow = config.field(WINDOW), config.field({"hidden_columns": "0-6, 13-19", "hidden_rows": ""})
        tall = config.field({"hidden_columns": "", "hidden_rows": "0-5, 14-19"})
        for mirrored in (False, True):
            self.assertEqual(draw.address_pages("sn3k.ch", window, mirrored), [["SN", "3K"], [".CH"]])
            self.assertEqual(draw.address_pages("sn3k.ch", narrow, mirrored), [["SN3K", ".CH"]])
            self.assertEqual(draw.address_pages("sn3k.ch", tall, mirrored), [["SN3K", ".CH"]])
            self.assertEqual(draw.address_pages("ab.ch", window, mirrored), [["AB", ".CH"]])
            self.assertEqual(draw.address_pages("ab.com", window, mirrored), [["AB"], [".COM"]])
            self.assertEqual(draw.code_lines("0826", window, mirrored), ["08", "26"])
            self.assertEqual(draw.code_lines("0826", tall, mirrored), ["CODE", "0826"])

    def test_centred_in_each_pane(self):
        field = config.field({"hidden_columns": "0, 9, 18-19", "hidden_rows": "8, 17-19"})  # four panes of 8 by 8
        for mirrored in (False, True):
            cells = lit(draw.text(["SN", "3K"], [draw.MINT, draw.MINT], field, mirrored))
            for columns in (range(1, 9), range(10, 18)):
                xs = [x for x, _ in cells if x in columns]
                outer, bar = (min(xs) - 1, 8 - max(xs)) if columns[0] == 1 else (17 - max(xs), min(xs) - 10)
                self.assertEqual((outer, bar), (1, 2))
            self.assertEqual({y for _, y in cells}, set(range(0, 7)) | set(range(10, 17)), "a free row on both sides of the bar")
            self.assertFalse({x for x, _ in lit(draw.text([".CH"], [draw.MINT], field, mirrored))} & {8, 10})

    def test_mirrored_is_the_same_text_from_behind(self):
        field = config.field({"hidden_columns": "0-2, 9", "hidden_rows": ""})
        flipped = config.field({"hidden_columns": "10, 17-19", "hidden_rows": ""})
        behind = lit(draw.text(["SN3K"], [draw.MINT], field, True))
        self.assertEqual({(19 - x, y) for x, y in behind}, lit(draw.text(["SN3K"], [draw.MINT], flipped, False)))

    def test_long_text_scrolls_inside_the_field(self):
        field = config.field(WINDOW)
        pictures = {draw.text(["A-LONG-NAME"], [draw.MINT], field, False, None, t) for t in range(90)}
        self.assertGreater(len(pictures), 60)
        self.assertTrue(all(field.inside(c) for p in pictures for c in lit(p)))


class Animations(unittest.TestCase):
    def test_small_and_inside_the_window(self):
        fields = [config.field({"hidden_columns": c, "hidden_rows": r}) for c, r in
                  (("", ""), ("0, 9, 18-19", "8, 17-19"), ("0-6, 13-19", "0-5, 14-19"), ("1, 3, 5, 7, 9", "2, 4, 6"))]
        for field in fields:
            snake = [(field.right, y) for y in range(field.top, field.bottom + 1)]
            for pictures in (animations.fall_apart(snake, field), animations.sad_face(field), animations.fireworks(field)):
                self.assertTrue(all(field.visible(c) for p in pictures for c in lit(p)))
                self.assertGreater(len(set(pictures)), 3)
                for picture in pictures:
                    self.assertLessEqual(len(curtain.drawing(picture)), 24, "two datagrams fit into a tenth of a second")


class Scores(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "highscores.json"
        self.scores = Highscores(self.path)

    def order(self):
        again = Highscores(self.path).entries
        self.assertEqual(again, self.scores.entries, "reading the file keeps the order")
        return [(e["name"], e["score"]) for e in again]

    def test_newer_wins_a_tie(self):
        for name, score in (("a", 5), ("b", 5), ("c", 9), ("d", 5)):
            self.assertTrue(self.scores.add(name, score))
        self.assertEqual(self.order(), [("c", 9), ("d", 5), ("b", 5), ("a", 5)])

    def test_a_player_can_have_several_entries(self):
        for score in (16, 14, 16):
            self.assertTrue(self.scores.add("Ada", score))
        self.assertEqual(self.order(), [("Ada", 16), ("Ada", 16), ("Ada", 14)])
        self.assertFalse(self.scores.remove({"name": "Ada"}))
        self.assertTrue(self.scores.remove(dict(self.scores.entries[2])))
        self.assertEqual(self.order(), [("Ada", 16), ("Ada", 16)])

    def test_thirty_at_most(self):
        for i in range(30):
            self.scores.add(f"p{i}", 10 + i)
        self.assertFalse(self.scores.add("low", 9))
        self.assertTrue(self.scores.add("tie", 10))
        names = [name for name, _ in self.order()]
        self.assertEqual((len(names), names[-1], "p0" in names), (30, "tie", False))

    def test_no_points_no_entry(self):
        self.assertFalse(self.scores.add("a", 0))
        for name in ("", "<b>"):
            with self.assertRaises(ValueError):
                self.scores.add(name, 5)
        self.assertFalse(self.path.exists())

    def test_names(self):
        for good in ("a", "A-b_9", "x" * 12, "007"):
            self.assertEqual(check_name(good), good)
        for bad in ("", " a", "a\n", "\u0661", "\uff21", "a.b", "a/b", "a'b", '"', "&lt;", "\u202e", "_", "x" * 13, None, 0, b"a", ["a"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                check_name(bad)

    def test_damaged_file(self):
        good = {"name": "ok", "score": 3, "time": "2027-01-01T18:00:00+01:00"}
        bad = [{**good, "name": "<script>"}, {**good, "score": "9"}, {**good, "score": True}, {**good, "time": "x"}, {**good, "time": "2027-01-01"},
               {**good, "score": 9999}, {"name": "x"}, 5, None]
        self.path.write_text(json.dumps([*bad, good]))
        self.assertEqual(Highscores(self.path).entries, [good])
        for text in ("{", "5", "{}", "null"):
            self.path.write_text(text)
            self.assertEqual(Highscores(self.path).entries, [])


if __name__ == "__main__":
    unittest.main()
