"""Short animations for the end of a game, as lists of pictures at ten per second.

Only visible places are drawn, and with few shades: that keeps the pictures small enough to arrive in time.
"""
import math
import random

from . import draw

SHADES = (1, 0.55, 0.25)


def shade(color, step):
    return tuple(round(c * SHADES[min(step, len(SHADES) - 1)]) for c in color)


class Stage(draw.Canvas):
    def __init__(self, field):
        super().__init__()
        self.field = field

    def dot(self, x, y, color):
        cell = round(x), round(y)
        if self.field.visible(cell):
            self.set(*cell, color)


def panes(visible):
    """[1, 2, 3, 5, 6] becomes [(1, 3), (5, 6)]: the stretches without a hidden place."""
    out = []
    for n in visible:
        if out and out[-1][1] == n - 1:
            out[-1] = out[-1][0], n
        else:
            out.append((n, n))
    return out


def crash(snake, field, rng=random):
    """A shock wave runs out from the head, then the snake falls apart."""
    snake, pictures = list(snake), []
    hx, hy = snake[0]
    for i in range(9):
        stage, radius = Stage(field), 1 + i * 1.7
        for y in range(draw.SIZE):
            for x in range(draw.SIZE):
                if abs(math.hypot(x - hx, y - hy) - radius) < 0.8:
                    stage.dot(x, y, shade(draw.YELLOW if i < 3 else draw.RED, i // 3))
        for cell in snake:
            stage.dot(*cell, draw.WHITE if i in (0, 2) else draw.RED)
        pictures.append(stage.picture())
    drift = [rng.uniform(-1.5, 1.5) for _ in snake]
    delay = [rng.uniform(0, 0.5) for _ in snake]
    for i in range(1, 13):
        stage = Stage(field)
        for (x, y), side, wait in zip(snake, drift, delay):
            t = max(0, i / 10 - wait)
            stage.dot(x + side * t, y + 22 * t * t, shade(draw.RED, int(t / 0.35)))
        pictures.append(stage.picture())
    return pictures


def sad_face(field):
    """Two eyes, a mouth and a tear."""
    columns, rows = panes(field.columns), panes(field.rows)
    width, height = field.right - field.left, field.bottom - field.top
    if len(columns) == 2:  # an eye in each upper pane
        eyes = [round((a + b) / 2) for a, b in columns]
    else:
        eyes = [field.left + round(width * 0.28), field.right - round(width * 0.28)]
    eye_y = field.top + round(height * 0.22)
    base, depth = field.bottom - round(height * 0.08), height * 0.24
    pictures = []
    for i in range(20):
        stage = Stage(field)
        for x in eyes:
            for dx in (0, 1):
                for dy in ((1,) if i in (9, 10) else (0, 1, 2)):  # a blink
                    stage.dot(x + dx, eye_y + dy, draw.YELLOW)
        for x in range(field.left + round(width * 0.15), field.right - round(width * 0.15) + 1):
            u = (x - (field.left + field.right) / 2) / (width * 0.35)
            top = base - depth * (1 - u * u)
            stage.dot(x, top, draw.YELLOW)
            stage.dot(x, top + 1, draw.YELLOW)
        tear = eye_y + 3 + (i - 3) * 0.7
        if i >= 3:
            stage.dot(eyes[1] + 1, tear, draw.BLUE)
            stage.dot(eyes[1] + 1, tear + 1, draw.BLUE)
        pictures.append(stage.picture())
    return pictures


def fireworks(field, rng=random):
    """Rockets that burst in the middle of the window panes."""
    def parts(visible):
        """The panes that are wide enough; a very wide one counts as two."""
        out = []
        for a, b in panes(visible):
            if b - a >= 11:
                out += [(a, (a + b) // 2), ((a + b) // 2 + 1, b)]
            elif b - a >= 3:
                out.append((a, b))
        return out or [(visible[0], visible[-1])]

    columns, rows = parts(field.columns), parts(field.rows)
    colors = [draw.MINT, draw.YELLOW, draw.RED, draw.BLUE, (255, 60, 220), draw.HEAD]
    spots = [(c, r) for r in rows for c in columns]
    order, rockets = [], []
    while len(order) < 8:  # every pane in turn, in a new order each round
        order += rng.sample(spots, len(spots))
    for n, (c, r) in enumerate(order[:8]):
        x, y = (c[0] + c[1]) / 2 + rng.choice((-0.5, 0.5)), (r[0] + r[1]) / 2 + rng.choice((-0.5, 0.5))
        rockets.append((n * 5, x, y, colors[n % len(colors)], rng.uniform(0, 0.5)))
    pictures = []
    for i in range(51):
        stage = Stage(field)
        for start, x, y, color, turn in rockets:
            age = i - start
            if 0 <= age < 5:  # on its way up
                height = field.bottom - (field.bottom - y) * (1 - (1 - (age + 1) / 5) ** 2)
                stage.dot(x, height, draw.WHITE)
                stage.dot(x, height + 1, shade(draw.YELLOW, 1))
                stage.dot(x, height + 2, shade(draw.YELLOW, 2))
            elif 5 <= age < 15:
                t = age - 4
                radius = 4.6 * (1 - 0.72 ** t)
                if t == 1:
                    stage.dot(x, y, draw.WHITE)
                for k in range(12):
                    angle = (k + turn) * math.pi / 6
                    dx, dy = math.cos(angle), math.sin(angle)
                    fall = 0.03 * t * t
                    if t < 7:
                        stage.dot(x + dx * radius * 0.55, y + dy * radius * 0.55 + fall, shade(color, t // 3 + 1))
                    stage.dot(x + dx * radius, y + dy * radius + fall, draw.WHITE if t == 2 else shade(color, max(0, t - 4) // 2))
        pictures.append(stage.picture())
    return pictures
