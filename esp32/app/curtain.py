# Talks to the curtain over the LAN: the same behaviour as ../../sn3k/curtain.py, which explains it.
import asyncio
import json
import socket
from binascii import b2a_base64

from . import image
from .clock import ms

GROUP, SCAN_PORT, REPLY_PORT, CONTROL_PORT = "239.255.255.250", 4001, 4002, 4003
PER_MESSAGE, MESSAGE_GAP = 12, 40
REPEAT, FRAME_GAP = 1000, 100
STATUS_EVERY, LOST_AFTER = 10000, 45000


def address_of(source):
    if isinstance(source, tuple):
        return source[0]
    return socket.inet_ntop(socket.AF_INET, socket.sockaddr(source)[1])  # MicroPython on a computer, for tests


class Curtain:
    def __init__(self, ip, brightness):
        self.fixed_ip, self.ip, self.brightness = ip, ip or None, brightness
        self.picture = bytearray(400)
        self.wanted_on = self.switched_off = self._seen_on = False
        self.last_seen = None
        self._repeat_off = 0
        self._asked_at = -10000
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(socket.getaddrinfo("0.0.0.0", REPLY_PORT)[0][-1])
        self._sock.setblocking(False)

    def reachable(self):
        return self.last_seen is not None and ms() - self.last_seen < LOST_AFTER

    def usable(self):
        return self.reachable() and not self.switched_off

    def _send_to(self, ip, port, cmd, data):
        try:
            self._sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(),
                              socket.getaddrinfo(ip, port)[0][-1])
        except OSError:
            pass  # Wi-Fi briefly gone; the next picture tries again

    def send(self, cmd, data):
        if self.ip:
            self._send_to(self.ip, CONTROL_PORT, cmd, data)

    def _announce(self):
        if self.wanted_on:
            self._asked_at = ms()
            self.send("turn", {"value": 1})
            self.send("brightness", {"value": self.brightness})

    def turn(self, on):
        if on != self.wanted_on:
            self.wanted_on, self.switched_off, self._seen_on, self._repeat_off = on, False, False, 2
            if on:
                self._announce()
            else:
                self._asked_at = ms()
                self.send("turn", {"value": 0})

    def configure(self, ip, brightness):
        if ip != self.fixed_ip:
            self.fixed_ip, self.ip, self.last_seen, self.switched_off = ip, ip or None, None, False
            self._announce()
        if brightness != self.brightness:
            self.brightness = brightness
            if self.wanted_on:
                self.send("brightness", {"value": brightness})

    def _receive(self):
        while True:
            try:
                raw, source = self._sock.recvfrom(1024)
            except OSError:
                return
            try:
                message, ip = json.loads(raw)["msg"], address_of(source)
                data = message["data"]
                if message["cmd"] == "scan" and data["sku"] == "H70BC" and not self.fixed_ip:
                    if self.ip != ip:
                        print("Found the curtain at", ip)
                        self.ip = ip
                        self._announce()
                elif message["cmd"] == "devStatus" and ip == self.ip:
                    self.last_seen = ms()
                    self._check_power(data["onOff"] == 1)
            except (ValueError, KeyError, TypeError):
                pass

    def _check_power(self, is_on):
        if ms() - self._asked_at < 3000:
            return
        if not self.wanted_on:
            if is_on and self._repeat_off:
                self._repeat_off -= 1
                self.send("turn", {"value": 0})
        elif is_on:
            self._seen_on, self.switched_off = True, False
        elif not self._seen_on:
            self._announce()
        else:
            self.switched_off = True  # somebody used the app; respect that

    async def watch(self):
        asked = None
        while True:
            self._receive()
            reachable = self.reachable()
            if asked is None or ms() - asked > (STATUS_EVERY if reachable else 3000):
                asked = ms()
                if not reachable:
                    self._seen_on = False
                    if not self.fixed_ip:
                        self._send_to(GROUP, SCAN_PORT, "scan", {"account_topic": "reserve"})
                self.send("devStatus", {})
            await asyncio.sleep_ms(100)

    async def stream(self):
        sent, sent_at, encoded = None, 0, None
        while True:
            await asyncio.sleep_ms(10)
            if not self.ip or not self.wanted_on or self.switched_off:
                sent = None
                continue
            picture, now = self.picture, ms()
            if picture is not sent and picture != sent:
                encoded = ['"%s"' % b2a_base64(p).decode().strip() for p in image.packets(picture)]
            elif now - sent_at < REPEAT:
                continue
            to = socket.getaddrinfo(self.ip, CONTROL_PORT)[0][-1]
            for i in range(0, len(encoded), PER_MESSAGE):
                if i:
                    await asyncio.sleep_ms(MESSAGE_GAP)
                try:
                    self._sock.sendto('{"msg":{"cmd":"ptReal","data":{"command":[%s]}}}'
                                      % ",".join(encoded[i:i + PER_MESSAGE]), to)
                except OSError:
                    pass
            sent, sent_at = picture, now
            await asyncio.sleep_ms(max(0, now + FRAME_GAP - ms()))
