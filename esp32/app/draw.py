# Pictures for the curtain. A picture is 400 bytes: one palette number per LED, row by row.
# The layout rules are the same as in ../../sn3k/draw.py, which explains them.
from .rules import SIZE

PALETTE = (b"\0\0\0", b"\x28\xff\x96", b"\xff\xaa\x1e", b"\xff\x1e\x28", b"\xff\xff\xff", b"\x1e\x50\xff",
           b"\xbe\xff\x5a", b"\x1b\xcf\x7d", b"\x0d\x9e\x61", b"\0\x6e\x46", b"\x78\0\0", b"\x96\x96\x96", b"\0\x14\x5a")
OFF, MINT, YELLOW, RED, WHITE, BLUE, HEAD, BODY2, BODY3, TAIL, HIDDEN, EDGE, INSIDE = range(13)

# 5x7 letters from space to Z: five columns each, lowest bit at the top
LARGE = (
    "000000000000005F00000007000700147F147F14242A7F2A12231308646236495522500005030000001C2241000041221C00"
    "14083E081408083E080800503000000808080808006060000020100804023E5149453E00427F400042615149462141454B31"
    "1814127F1027454545393C4A49493001710905033649494936064949291E0036360000005636000008142241001414141414"
    "00412214080201510906324979413E7E1111117E7F494949363E414141227F4141221C7F494949417F090909013E4149497A"
    "7F0808087F00417F41002040413F017F081422417F404040407F020C027F7F0408107F3E4141413E7F090909063E4151215E"
    "7F09192946464949493101017F01013F4040403F1F2040201F3F4038403F631408146307087008076151494543"
)
# 3x5 letters: the letter, then one octal digit per row, highest bit on the left
SMALL = (
    "075557126227271747371717455711574717674757771111875757975717A25755B65656C34443D65556E74647F74644"
    "G34553H55755I72227J11152K55655L44447M57755N65555O25552P65644Q25573R65655S34216T72222U55557V55552"
    "W55775X55255Y55222Z71247.00004-00700"
)


def glyph(char, small):
    # (width, dots); unknown letters become a gap
    dots = []
    if small:
        for i in range(0, len(SMALL), 6):
            if SMALL[i] == char:
                dots = [(x, y) for y in range(5) for x in range(3) if int(SMALL[i + 1 + y]) >> (2 - x) & 1]
    else:
        i = (ord(char) - 32) * 10
        if 0 <= i < len(LARGE):
            dots = [(x, y) for x in range(5) for y in range(7) if int(LARGE[i + 2 * x:i + 2 * x + 2], 16) >> y & 1]
    if not dots:
        return 2, dots
    left = min(x for x, _ in dots)
    return max(x for x, _ in dots) - left + 1, [(x - left, y) for x, y in dots]


def place(sizes, visible):
    visible = sorted(visible)
    best, last = None, visible[-1]
    for start in visible:
        position, positions = start, []
        for size in sizes:
            while position <= last and not all(position + i in visible for i in range(size)):
                position += 1
            if position > last:
                break
            positions.append(position)
            position += size + 1
        else:
            end = positions[-1] + sizes[-1] - 1
            rank = (end - positions[0], abs(positions[0] + end - visible[0] - last))
            if best is None or rank < best[0]:
                best = (rank, positions)
    return best and best[1]


def put(picture, x, y, color, mirrored=False):
    if 0 <= x < SIZE and 0 <= y < SIZE:
        picture[y * SIZE + (SIZE - 1 - x if mirrored else x)] = color


def text(lines, colors, field, mirrored, fallback="", tick=0):
    picture = bytearray(SIZE * SIZE)
    columns = [SIZE - 1 - c for c in field.columns] if mirrored else field.columns
    for small in (False, True):
        glyphs = [[glyph(c, small) for c in line] for line in lines]
        tops = place([5 if small else 7] * len(lines), field.rows)
        lefts = [place([g[0] for g in line], columns) for line in glyphs]
        if tops and all(lefts):
            for i in range(len(lines)):
                for (_, dots), x in zip(glyphs[i], lefts[i]):
                    for dx, dy in dots:
                        put(picture, x + dx, tops[i] + dy, colors[i], mirrored)
            return picture
    small = place([7], field.rows) is None
    top = (place([5 if small else 7], field.rows) or [field.top])[0]
    glyphs = [glyph(c, small) for c in fallback]
    first, last = min(columns), max(columns)
    x = last + 1 - tick % (sum(g[0] + 1 for g in glyphs) + last - first + 1)
    for width, dots in glyphs:
        if x <= last and x + width > first:
            for dx, dy in dots:
                if first <= x + dx <= last:
                    put(picture, x + dx, top + dy, colors[0], mirrored)
        x += width + 1
    return picture


def address_lines(address):
    i = address.rfind(".")
    return [address[:i].upper(), address[i:].upper()] if i > 0 else [address.upper()]


def game(state, blink=False, dead=False):
    picture = bytearray(SIZE * SIZE)
    if state.target and not dead:
        put(picture, state.target[0], state.target[1], RED)
    if not blink:
        n = len(state.snake)
        for i in range(n - 1, -1, -1):
            # A few shades only: equal rows make a smaller picture.
            put(picture, state.snake[i][0], state.snake[i][1],
                RED if dead else HEAD if i == 0 else (MINT, BODY2, BODY3, TAIL)[(i - 1) * 4 // max(1, n - 1)])
    return picture


def zones(field):
    picture = bytearray(SIZE * SIZE)
    for y in range(SIZE):
        for x in range(SIZE):
            edge = x in (field.left, field.right) or y in (field.top, field.bottom)
            put(picture, x, y, HIDDEN if not field.visible(x, y) else EDGE if edge else INSIDE)
    return picture
