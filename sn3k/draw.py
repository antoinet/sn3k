"""Draws everything that appears on the curtain.

Text is laid out as the reader sees it, around the hidden columns and rows, and then mirrored if the
reader stands behind the curtain.
"""
from functools import lru_cache

from . import SIZE

MINT, YELLOW, RED, WHITE, BLUE = (40, 255, 150), (255, 170, 30), (255, 30, 40), (255, 255, 255), (30, 80, 255)
HEAD, TAIL = (190, 255, 90), (0, 110, 70)
OFF = (0, 0, 0)

# 5x7 letters from space to Z: five columns each, lowest bit at the top.
FONT = (
        "0000000000 00005F0000 0007000700 147F147F14 242A7F2A12 2313086462 3649552250 0005030000 "
        "001C224100 0041221C00 14083E0814 08083E0808 0050300000 0808080808 0060600000 2010080402 "
        "3E5149453E 00427F4000 4261514946 2141454B31 1814127F10 2745454539 3C4A494930 0171090503 "
        "3649494936 064949291E 0036360000 0056360000 0814224100 1414141414 0041221408 0201510906 "
        "324979413E 7E1111117E 7F49494936 3E41414122 7F4141221C 7F49494941 7F09090901 3E4149497A "
        "7F0808087F 00417F4100 2040413F01 7F08142241 7F40404040 7F020C027F 7F0408107F 3E4141413E "
        "7F09090906 3E4151215E 7F09192946 4649494931 01017F0101 3F4040403F 1F2040201F 3F4038403F "
        "6314081463 0708700807 6151494543 "
).split()

# 3x5 letters: one octal digit per row, highest bit on the left.
SMALL = {
    "0": "75557", "1": "26227", "2": "71747", "3": "71717", "4": "55711", "5": "74717", "6": "74757", "7":
    "71111", "8": "75757", "9": "75717", "A": "25755", "B": "65656", "C": "34443", "D": "65556", "E": "74647",
    "F": "74644", "G": "34553", "H": "55755", "I": "72227", "J": "11152", "K": "55655", "L": "44447", "M":
    "57755", "N": "65555", "O": "25552", "P": "65644", "Q": "25573", "R": "65655", "S": "34216", "T": "72222",
    "U": "55557", "V": "55552", "W": "55775", "X": "55255", "Y": "55222", "Z": "71247", ".": "00004", "-":
    "00700",
}


class Canvas:
    def __init__(self):
        self.data = bytearray(SIZE * SIZE * 3)

    def set(self, x, y, color):
        if 0 <= x < SIZE and 0 <= y < SIZE:
            i = (y * SIZE + x) * 3
            self.data[i:i + 3] = bytes(color)

    def picture(self, mirrored=False):
        if not mirrored:
            return bytes(self.data)
        return b"".join(bytes(self.data[(y * SIZE + x) * 3:(y * SIZE + x) * 3 + 3])
                        for y in range(SIZE) for x in reversed(range(SIZE)))


# ---------------------------------------------------------------- text
@lru_cache(maxsize=None)
def glyph(char, small):
    """(width, dots) of a letter; unknown ones become a gap."""
    char = char.upper()
    if char == "." and not small:
        return 1, ((0, 5), (0, 6))  # narrow, so that ".C" leaves a gap in a pane of eight columns
    if small:
        rows = SMALL.get(char, "00000")
        dots = [(x, y) for y, row in enumerate(rows) for x in range(3) if int(row) >> (2 - x) & 1]
    else:
        index = ord(char) - 32
        columns = bytes.fromhex(FONT[index]) if 0 <= index < len(FONT) else b""
        dots = [(x, y) for x, bits in enumerate(columns) for y in range(7) if bits >> y & 1]
    if not dots:
        return 2, ()
    left = min(x for x, _ in dots)
    return max(x for x, _ in dots) - left + 1, tuple((x - left, y) for x, y in dots)


def place(sizes, visible):
    """Positions for things in a row, each fully visible, with a gap between them. None if they do not fit.

    Prefers the arrangement that is closest together, then the most central one, and centres it in each window pane.
    """
    visible, best = sorted(visible), None
    shown = set(visible)
    middle = (visible[0] + visible[-1]) / 2
    for start in visible:
        position, positions = start, []
        for size in sizes:
            while position <= visible[-1] and not all(position + i in shown for i in range(size)):
                position += 1
            if position > visible[-1]:
                break
            positions.append(position)
            position += size + 1
        else:
            end = positions[-1] + sizes[-1] - 1
            rank = (end - positions[0], abs((positions[0] + end) / 2 - middle))
            if best is None or rank < best[0]:
                best = (rank, positions)
    return best and spread(best[1], sizes, visible, middle)


def spread(positions, sizes, visible, middle):
    """Centre the things within each window pane, away from the hidden bars between the panes."""
    out = []
    while positions:
        first = last = positions[0]  # the pane around the next thing
        while first - 1 in visible:
            first -= 1
        while last + 1 in visible:
            last += 1
        count = sum(p <= last for p in positions)
        length = positions[count - 1] + sizes[count - 1] - positions[0]
        spare = last - first + 1 - length
        # An odd spare place goes on the side of the bar.
        shift = first + (spare // 2 if first + last <= 2 * middle else (spare + 1) // 2) - positions[0]
        out += [p + shift for p in positions[:count]]
        positions, sizes = positions[count:], sizes[count:]
    return out


def text(lines, colors, field, mirrored, fallback=None, tick=0):
    """A picture with text lines; colors has one colour per line.

    Uses large letters if they fit, then small ones. Otherwise fallback scrolls by, one LED per tick.
    """
    columns = [SIZE - 1 - c for c in field.columns] if mirrored else field.columns
    canvas = Canvas()
    for small in (False, True):
        height = 5 if small else 7
        tops = place([height] * len(lines), field.rows)
        lefts = [place([glyph(c, small)[0] for c in line], columns) for line in lines]
        if tops and all(lefts):
            for line, color, top, left in zip(lines, colors, tops, lefts):
                for char, x in zip(line, left):
                    for dx, dy in glyph(char, small)[1]:
                        canvas.set(x + dx, top + dy, color)
            return canvas.picture(mirrored)
    line = fallback or " ".join(lines)
    small = place([7], field.rows) is None
    top = (place([5 if small else 7], field.rows) or [field.top])[0]
    x = max(columns) + 1 - tick % scroll_length(line, field, small)
    for char in line:
        width, dots = glyph(char, small)
        for dx, dy in dots:
            if min(columns) <= x + dx <= max(columns):
                canvas.set(x + dx, top + dy, colors[0])
        x += width + 1
    return canvas.picture(mirrored)


def scroll_length(line, field, small=False):
    return sum(glyph(c, small)[0] + 1 for c in line) + field.right - field.left + 1


def address_lines(address):
    """"sn3k.ch" becomes ["SN3K", ".CH"], which fits on most curtains."""
    name, dot, ending = address.upper().rpartition(".")
    return [name, dot + ending] if name else [ending]


def fits_large(lines, field, mirrored):
    columns = [SIZE - 1 - c for c in field.columns] if mirrored else field.columns
    return bool(place([7] * len(lines), field.rows)
                and all(place([glyph(c, False)[0] for c in line], columns) for line in lines))


def address_pages(address, field, mirrored):
    """What to show one after the other, as lists of lines.

    Small letters run into each other from a distance. If the address fits only in small ones, but half of the name
    fits in large ones, the name takes both lines: "SN" above "3K", then ".CH". Behind a window with four panes, each
    letter gets a pane.
    """
    lines = address_lines(address)
    name, half = lines[0], (len(lines[0]) + 1) // 2
    halves = [name[:half], name[half:]]
    if fits_large(lines, field, mirrored):
        return [lines]
    if fits_large([name], field, mirrored):
        return [[line] for line in lines]
    if len(name) > 1 and fits_large(halves, field, mirrored):
        return [halves] + [[line] for line in lines[1:]]
    return [lines]


def code_lines(code, field, mirrored):
    """"4826" as "48" above "26" in large digits, or with the word CODE in small ones."""
    halves = [code[:2], code[2:]]
    return halves if fits_large(halves, field, mirrored) else ["CODE", code]


# ---------------------------------------------------------------- pictures
def blend(a, b, share):
    return tuple(round(p + (q - p) * share) for p, q in zip(a, b))


def game(state, blink=False, dead=False):
    """The snake and its target. blink hides the snake for a moment; dead paints it red."""
    canvas = Canvas()
    if state.target and not dead:
        canvas.set(*state.target, RED)
    if not blink:
        last = max(1, len(state.snake) - 1)
        for i, cell in reversed(list(enumerate(state.snake))):
            color = RED if dead else HEAD if i == 0 else blend(MINT, TAIL, i / last)
            canvas.set(*cell, color)
    return canvas.picture()


def setup_pattern(field):
    """Hidden LEDs red, the edge of the field white, the rest blue."""
    canvas = Canvas()
    for y in range(SIZE):
        for x in range(SIZE):
            edge = x in (field.left, field.right) or y in (field.top, field.bottom)
            canvas.set(x, y, (120, 0, 0) if not field.visible((x, y)) else (150, 150, 150) if edge else (0, 20, 90))
    return canvas.picture()
