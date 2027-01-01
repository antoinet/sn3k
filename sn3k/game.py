"""The rules of the game. No network, no clock, no drawing.

Cells are (column, row) as seen from the FRONT of the curtain (the side the LEDs face), with 0,0 in the
top left corner. Players standing behind it are handled by turn_for(), not here.
"""
import random
from collections import deque

from . import SIZE

UP, DOWN, LEFT, RIGHT = (0, -1), (0, 1), (-1, 0), (1, 0)
TURNS = {"up": UP, "down": DOWN, "left": LEFT, "right": RIGHT}
START_LENGTH = 3


def turn_for(name, mirrored):
    """The direction on the curtain for a button. Seen from behind, left and right are swapped."""
    dx, dy = TURNS[name]
    return (-dx if mirrored else dx, dy)


class Field:
    """Where the snake can go and where targets can appear.

    Hidden columns and rows at the edge are outside the field: the snake cannot enter them.
    Hidden ones in the middle belong to the field, but never get a target.
    """

    def __init__(self, hidden_columns=(), hidden_rows=()):
        self.hidden_columns, self.hidden_rows = frozenset(hidden_columns), frozenset(hidden_rows)
        self.columns = [c for c in range(SIZE) if c not in self.hidden_columns]
        self.rows = [r for r in range(SIZE) if r not in self.hidden_rows]
        if not self.columns or not self.rows:
            raise ValueError("All columns or rows are hidden.")
        self.left, self.right = self.columns[0], self.columns[-1]
        self.top, self.bottom = self.rows[0], self.rows[-1]
        if self.right - self.left < 5 or self.bottom - self.top < 5 or len(self.columns) < 4 or len(self.rows) < 4:
            raise ValueError("Too much is hidden: the field must be at least 6 by 6, with 4 visible columns and rows.")

    def inside(self, cell):
        return self.left <= cell[0] <= self.right and self.top <= cell[1] <= self.bottom

    def visible(self, cell):
        return self.inside(cell) and cell[0] not in self.hidden_columns and cell[1] not in self.hidden_rows

    def wrap(self, cell):
        """Leaving on one side means entering on the other."""
        width, height = self.right - self.left + 1, self.bottom - self.top + 1
        return self.left + (cell[0] - self.left) % width, self.top + (cell[1] - self.top) % height


class Game:
    def __init__(self, field, walls=True, rng=None):
        self.field, self.walls, self.rng = field, walls, rng or random.Random()
        self.score, self.over, self.won = 0, False, False
        self.turns = deque()
        self.heading = None  # None until the first turn
        self.snake = deque(self._start())  # head first
        self.target = self._new_target()

    def _start(self):
        """Three cells in a row, as central as possible and visible if there is room."""
        f = self.field
        middle_x, middle_y = (f.left + f.right) / 2, (f.top + f.bottom) / 2

        def rank(cell):
            cells = [(cell[0] + i, cell[1]) for i in range(START_LENGTH)]
            return (sum(not f.visible(c) for c in cells), abs(cell[0] + 1 - middle_x) + abs(cell[1] - middle_y))

        x, y = min(((x, y) for y in range(f.top, f.bottom + 1)
                    for x in range(f.left, f.right - START_LENGTH + 2)), key=rank)
        return [(x + i, y) for i in reversed(range(START_LENGTH))]

    def _new_target(self):
        taken = set(self.snake)
        free = [(x, y) for y in self.field.rows for x in self.field.columns if (x, y) not in taken]
        return self.rng.choice(free) if free else None

    def turn(self, direction):
        """Ask for a turn. Up to two are remembered, so quick double turns work. Returns True if it counts."""
        if self.over:
            return False
        if self.heading is None:
            if direction == LEFT:  # the snake starts facing right; turn it round
                self.snake.reverse()
            self.heading = direction
            return True
        last = self.turns[-1] if self.turns else self.heading
        if direction == last or direction == (-last[0], -last[1]) or len(self.turns) >= 2:
            return False
        self.turns.append(direction)
        return True

    def step(self):
        """Move one cell. Returns "ate", "moved" or "over"."""
        if self.over or self.heading is None:
            return "over" if self.over else "moved"
        if self.turns:
            self.heading = self.turns.popleft()
        head = (self.snake[0][0] + self.heading[0], self.snake[0][1] + self.heading[1])
        if not self.field.inside(head):
            if self.walls:
                self.over = True
                return "over"
            head = self.field.wrap(head)
        eats = head == self.target
        body = self.snake if eats else list(self.snake)[:-1]  # the tail moves away in the same step
        if head in body:
            self.over = True
            return "over"
        self.snake.appendleft(head)
        if not eats:
            self.snake.pop()
            return "moved"
        self.score += 1
        self.target = self._new_target()
        if self.target is None:
            self.over = self.won = True
            return "over"
        return "ate"
