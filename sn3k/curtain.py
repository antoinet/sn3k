"""Talks to the curtain over the LAN.

The picture format is explained at https://github.com/antoinet/H70BC/blob/main/docs/pictures-and-animations.md
It uses Govee's unofficial "ptReal" command, so a firmware update could change it.
"""
import asyncio
import base64
import json
import logging
import socket
import struct
import time
import zlib

from . import SIZE

log = logging.getLogger("sn3k.curtain")
GROUP, SCAN_PORT, REPLY_PORT, CONTROL_PORT = "239.255.255.250", 4001, 4002, 4003
PER_MESSAGE, MESSAGE_GAP = 12, 0.04  # packets per datagram, seconds between datagrams
FRAME_GAP = 0.1                      # at most 10 pictures a second
REPEAT = 60.0                        # send an unchanged picture again, because UDP can lose packets;
                                     # only rarely, because the curtain dims briefly each time
STATUS_EVERY = 10
LOST_AFTER = 45


# ---------------------------------------------------------------- packets
def seal(body):
    """Pad to 19 bytes and append the XOR of all bytes."""
    body = bytes(body).ljust(19, b"\0")
    checksum = 0
    for b in body:
        checksum ^= b
    return body + bytes([checksum])


def upload(data):
    """Split data into numbered 20-byte A3 packets."""
    parts = [data[:15]] + [data[i:i + 17] for i in range(15, len(data), 17)]
    packets = [seal(bytes([0xA3, 0, 1, len(parts)]) + parts[0])]
    for i, part in enumerate(parts[1:], 1):
        packets.append(seal(bytes([0xA3, 0xFF if i == len(parts) - 1 else i]) + part))
    return packets


def png(pixels):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    row = SIZE * 3
    raw = b"".join(b"\0" + pixels[i:i + row] for i in range(0, len(pixels), row))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def drawing(pixels):
    """Packets for one still picture of 20x20 RGB pixels."""
    image = png(pixels)
    layer = (b"\0" + struct.pack("<H", len(image)) + image
             + bytes([0, 0, 100, 1]) + struct.pack("<H", 10000))
    data = b"\x53\0\0\0" + bytes([100, 0, 1]) + struct.pack("<H", len(layer)) + layer
    return upload(data) + [seal(b"\x33\x05\x0A\x20\x03")]


# ---------------------------------------------------------------- connection
class Curtain(asyncio.DatagramProtocol):
    """Keeps the curtain showing self.picture. Setting that attribute is all the rest of the program does."""

    def __init__(self, ip="", brightness=60, simulate=False):
        self.fixed_ip, self.ip = ip, ip or None
        self.brightness, self.simulate = brightness, simulate
        self.picture = bytes(SIZE * SIZE * 3)
        self.wanted_on = False        # what this program asked for
        self.switched_off = False     # somebody turned it off in the app or by remote control
        self.last_seen = None
        self._seen_on = False         # the curtain has confirmed our last "on"
        self._repeat_off = 0
        self._asked_at = 0.0
        self._sock = self._transport = None

    @property
    def reachable(self):
        return self.simulate or (self.last_seen is not None and time.monotonic() - self.last_seen < LOST_AFTER)

    @property
    def usable(self):
        return self.reachable and not self.switched_off

    # incoming
    def datagram_received(self, raw, address):
        try:
            message = json.loads(raw)["msg"]
            data = message["data"]
            if message["cmd"] == "scan" and data["sku"] == "H70BC" and not self.fixed_ip:
                if self.ip != address[0]:
                    log.info("Found the curtain at %s", address[0])
                    self.ip = address[0]
                    self._announce()
            elif message["cmd"] == "devStatus" and address[0] == self.ip:
                self.last_seen = time.monotonic()
                self._check_power(data["onOff"] == 1)
        except (ValueError, KeyError, TypeError):
            pass

    def _check_power(self, is_on):
        """Tell apart a lost command, which is repeated, and somebody using the app, which is respected."""
        if time.monotonic() - self._asked_at < 3:  # give the curtain a moment to follow our command
            return
        if not self.wanted_on:
            if is_on and self._repeat_off:
                self._repeat_off -= 1
                self.send("turn", {"value": 0})
        elif is_on:
            if self.switched_off:
                log.info("The curtain was turned on again")
            self._seen_on, self.switched_off = True, False
        elif not self._seen_on:
            self._announce()
        elif not self.switched_off:
            log.info("Somebody turned the curtain off; waiting until it is on again")
            self.switched_off = True

    def error_received(self, error):
        log.debug("Network: %s", error)

    # outgoing
    def send(self, cmd, data):
        if self.simulate or not self.ip or not self._sock:
            return
        try:
            self._sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), (self.ip, CONTROL_PORT))
        except OSError as error:  # Wi-Fi briefly gone; the next picture tries again
            log.debug("Cannot send: %s", error)

    def _announce(self):
        """Tell the curtain the current state, for example after it was found."""
        if self.wanted_on:
            self._asked_at = time.monotonic()
            self.send("turn", {"value": 1})
            self.send("brightness", {"value": self.brightness})

    def turn(self, on):
        if on != self.wanted_on:
            self.wanted_on, self.switched_off, self._seen_on, self._repeat_off = on, False, False, 2
            if on:
                self._announce()
            else:
                self._asked_at = time.monotonic()
                self.send("turn", {"value": 0})

    def configure(self, ip, brightness):
        if ip != self.fixed_ip:
            self.fixed_ip, self.ip, self.last_seen, self.switched_off = ip, ip or None, None, False
            self._announce()
        if brightness != self.brightness:
            self.brightness = brightness
            if self.wanted_on:
                self.send("brightness", {"value": brightness})

    # background work
    async def watch(self):
        """Ask for the status now and then, and search while the curtain is missing."""
        if self.simulate:
            await asyncio.Event().wait()  # background jobs must not end
        scan = json.dumps({"msg": {"cmd": "scan", "data": {"account_topic": "reserve"}}}).encode()
        while True:
            if not self.reachable:  # after a power cut, "off" means not yet on
                self._seen_on = False
            self.send("devStatus", {})
            if not self.fixed_ip and not self.reachable:
                try:
                    self._transport.sendto(scan, (GROUP, SCAN_PORT))
                except OSError as error:
                    log.debug("Cannot search: %s", error)
            await asyncio.sleep(STATUS_EVERY if self.reachable else 3)

    async def stream(self):
        sent, sent_at = None, 0.0
        while True:
            await asyncio.sleep(0.01)
            if self.simulate or not self.ip or not self.wanted_on or self.switched_off:
                sent = None
                continue
            picture, now = self.picture, time.monotonic()
            if picture == sent and now - sent_at < REPEAT:
                continue
            encoded = [base64.b64encode(p).decode() for p in drawing(picture)]
            for i in range(0, len(encoded), PER_MESSAGE):
                if i:
                    await asyncio.sleep(MESSAGE_GAP)
                self.send("ptReal", {"command": encoded[i:i + PER_MESSAGE]})
            sent, sent_at = picture, now
            await asyncio.sleep(max(0, now + FRAME_GAP - time.monotonic()))

    async def open(self):
        if self.simulate:
            return
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setblocking(False)
        self._transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: self, local_addr=("0.0.0.0", REPLY_PORT))

    def close(self):
        """Turn the curtain off, so that it does not advertise a game that is not running."""
        self.turn(False)
        if self._transport:
            self._transport.close()
        if self._sock:
            self._sock.close()
            self._sock = None
