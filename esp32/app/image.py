# Turns a picture into the curtain's 20-byte packets.
# The firmware cannot compress, so this writes the PNG itself: repeated rows and repeated LEDs become short
# back-references, everything else is stored with the standard ("fixed") Huffman codes.
from binascii import crc32

from .draw import PALETTE
from .rules import SIZE

ROW = SIZE * 3 + 1  # a filter byte, then RGB


_flipped = {}  # codes seen before


class Bits:
    def __init__(self):
        self.out, self.value, self.count = bytearray(b"\x78\x01"), 0, 0

    def put(self, value, count):  # lowest bit first
        self.value |= value << self.count
        self.count += count
        while self.count >= 8:
            self.out.append(self.value & 255)
            self.value >>= 8
            self.count -= 8

    def code(self, value, count):  # Huffman codes go highest bit first
        key = value << 4 | count
        flipped = _flipped.get(key)
        if flipped is None:
            flipped = 0
            for i in range(count):
                flipped = flipped << 1 | (value >> i & 1)
            _flipped[key] = flipped
        self.put(flipped, count)

    def literal(self, byte):
        if byte < 144:
            self.code(0x30 + byte, 8)
        else:
            self.code(0x190 + byte - 144, 9)

    def repeat(self, length, row):
        # Copy from one row (61 bytes) or one LED (3 bytes) earlier. A single reference covers 3 to 258 bytes.
        while length:
            n = min(length, 258)
            if 0 < length - n < 3:
                n -= 3
            length -= n
            extra, more = 0, 0
            if n == 258:
                symbol = 285
            elif n < 11:
                symbol = 254 + n
            else:
                more = 1
                while (n - 3) >> more >= 8:
                    more += 1
                symbol = 257 + 4 * more + ((n - 3) >> more)
                extra = (n - 3) & ((1 << more) - 1)
            if symbol < 280:
                self.code(symbol - 256, 7)
            else:
                self.code(0xC0 + symbol - 280, 8)
            self.put(extra, more)
            if row:
                self.code(11, 5)
                self.put(ROW - 49, 4)
            else:
                self.code(2, 5)


def compress(picture):
    bits = Bits()
    bits.put(3, 3)  # last block, fixed codes
    a, b, same = 1, 0, 0  # a and b: the Adler-32 checksum
    before = None
    for y in range(SIZE):
        row = picture[y * SIZE:(y + 1) * SIZE]
        b += a  # the filter byte is 0
        for color in row:
            p = PALETTE[color]
            a += p[0]
            b += a
            a += p[1]
            b += a
            a += p[2]
            b += a
        a %= 65521
        b %= 65521
        if row == before:
            same += ROW
            continue
        if same:
            bits.repeat(same, True)
            same = 0
        before = row
        bits.literal(0)
        x = 0
        while x < SIZE:
            end = x + 1
            while end < SIZE and row[end] == row[x]:
                end += 1
            for byte in PALETTE[row[x]]:
                bits.literal(byte)
            if end > x + 1:
                bits.repeat((end - x - 1) * 3, False)
            x = end
    if same:
        bits.repeat(same, True)
    bits.code(0, 7)  # end of the block
    if bits.count:
        bits.put(0, 8 - bits.count)
    bits.out.extend((b << 16 | a).to_bytes(4, "big"))
    return bits.out


def chunk(kind, data):
    data = kind + data
    return (len(data) - 4).to_bytes(4, "big") + data + crc32(data).to_bytes(4, "big")


HEAD = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", bytes((0, 0, 0, SIZE, 0, 0, 0, SIZE, 8, 2, 0, 0, 0)))
END = chunk(b"IEND", b"")


def seal(body):
    packet = bytearray(20)
    packet[:len(body)] = body
    checksum = 0
    for b in packet:
        checksum ^= b
    packet[19] = checksum
    return packet


def packets(picture):
    png = HEAD + chunk(b"IDAT", compress(picture)) + END
    size = len(png)
    data = (b"\x53\0\0\0\x64\0\x01" + (size + 9).to_bytes(2, "little") + b"\0" + size.to_bytes(2, "little")
            + png + b"\0\0\x64\x01\x10\x27")
    count = 1 + (max(0, len(data) - 15) + 16) // 17
    out = [seal(bytes((0xA3, 0, 1, count)) + data[:15])]
    for i in range(1, count):
        out.append(seal(bytes((0xA3, 0xFF if i == count - 1 else i)) + data[17 * i - 2:17 * i + 15]))
    out.append(seal(b"\x33\x05\x0A\x20\x03"))
    return out
