# The rules of the game: the same as in ../../sn3k/game.py, which explains them.
import random

SIZE = 20
TURNS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def turn_for(name, mirrored):
    dx, dy = TURNS[name]
    return (-dx if mirrored else dx, dy)


class Field:
    def __init__(self, hidden_columns, hidden_rows):
        self.hidden_columns, self.hidden_rows = hidden_columns, hidden_rows
        self.columns = [c for c in range(SIZE) if c not in hidden_columns]
        self.rows = [r for r in range(SIZE) if r not in hidden_rows]
        if (len(self.columns) < 4 or len(self.rows) < 4 or self.columns[-1] - self.columns[0] < 5
                or self.rows[-1] - self.rows[0] < 5):
            raise ValueError("Too much is hidden: the field must be at least 6 by 6, with 4 visible columns and rows.")
        self.left, self.right, self.top, self.bottom = self.columns[0], self.columns[-1], self.rows[0], self.rows[-1]

    def inside(self, x, y):
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def visible(self, x, y):
        return self.inside(x, y) and x not in self.hidden_columns and y not in self.hidden_rows


class Game:
    def __init__(self, field, walls=True):
        self.field, self.walls = field, walls
        self.score, self.over, self.won = 0, False, False
        self.turns, self.heading = [], None
        best = None
        for y in range(field.top, field.bottom + 1):
            for x in range(field.left, field.right - 1):
                hidden = sum(not field.visible(x + i, y) for i in range(3))
                rank = (hidden, abs(2 * (x + 1) - field.left - field.right) + abs(2 * y - field.top - field.bottom))
                if best is None or rank < best[0]:
                    best = (rank, x, y)
        self.snake = [(best[1] + i, best[2]) for i in (2, 1, 0)]  # head first
        self.target = self.new_target()

    def new_target(self):
        # Counts the free places first: a list of them would need one long stretch of free memory.
        taken = bytearray(SIZE * SIZE)
        for x, y in self.snake:
            taken[y * SIZE + x] = 1
        free = sum(1 - taken[y * SIZE + x] for y in self.field.rows for x in self.field.columns)
        if not free:
            return None
        choice = random.randrange(free)
        for y in self.field.rows:
            for x in self.field.columns:
                if not taken[y * SIZE + x]:
                    if not choice:
                        return x, y
                    choice -= 1

    def turn(self, direction):
        if self.over:
            return
        if self.heading is None:
            if direction == (-1, 0):
                self.snake.reverse()
            self.heading = direction
            return
        last = self.turns[-1] if self.turns else self.heading
        if direction != last and direction != (-last[0], -last[1]) and len(self.turns) < 2:
            self.turns.append(direction)

    def step(self):
        if self.turns:
            self.heading = self.turns.pop(0)
        f = self.field
        x, y = self.snake[0][0] + self.heading[0], self.snake[0][1] + self.heading[1]
        if not f.inside(x, y):
            if self.walls:
                self.over = True
                return "over"
            x = f.left + (x - f.left) % (f.right - f.left + 1)
            y = f.top + (y - f.top) % (f.bottom - f.top + 1)
        eats = (x, y) == self.target
        tail = None if eats else self.snake.pop()
        if (x, y) in self.snake:
            if tail:
                self.snake.append(tail)
            self.over = True
            return "over"
        self.snake.insert(0, (x, y))
        if not eats:
            return "moved"
        self.score += 1
        self.target = self.new_target()
        if self.target is None:
            self.over = self.won = True
            return "over"
        return "ate"
