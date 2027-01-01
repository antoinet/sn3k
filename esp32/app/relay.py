# The connection to the relay: a small WebSocket client that reconnects by itself.
# The messages are described in ../../relay/src/index.js.
import asyncio
import hashlib
import json
import os
from binascii import b2a_base64, hexlify

from . import clock
from .clock import ms

PING_EVERY, SILENT_AFTER = 15000, 40000
MAX_WAITING, MAX_FRAME = 60, 2048


def hmac_sha256(key, message):
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + bytes(64 - len(key))
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key) + message).digest()
    return hexlify(hashlib.sha256(bytes(b ^ 0x5C for b in key) + inner).digest()).decode()


class Relay:
    def __init__(self, host, token, secure=True):
        self.secure, self.token = secure, token.encode()
        self.host, _, port = host.partition(":")
        self.port = int(port or (443 if secure else 80))
        self.arcade = None
        self.online = False
        self.lost_at = ms()
        self.waiting, self.wake = [], asyncio.Event()
        self.addresses = {}
        self.notified = None  # [problem or None] after an answer

    def offline_for(self):
        return 0 if self.online else ms() - self.lost_at

    # -------------------------------------------------------- outgoing
    def send(self, phone, message):
        if not self.online:
            return
        if message["t"] == "board":  # only the newest live view matters
            self.waiting = [w for w in self.waiting if not (w[0] == "send" and w[1] == phone and w[2]["t"] == "board")]
        self._post(["send", phone, message])

    def drop(self, phone):
        self._post(["drop", phone])

    def notify(self, url, text):
        self.notified = None
        self._post(["notify", url, text])

    def _post(self, message):
        if self.online and len(self.waiting) < MAX_WAITING:
            self.waiting.append(message)
            self.wake.set()

    async def _frame(self, writer, data, opcode=1):
        data, mask, size = bytearray(data), os.urandom(4), len(data)
        for i in range(size):
            data[i] ^= mask[i & 3]
        head = bytes((0x80 | opcode, 0x80 | size)) if size < 126 else bytes((0x80 | opcode, 0xFE)) + size.to_bytes(2, "big")
        writer.write(head + mask + data)
        await writer.drain()

    async def _sender(self, writer):
        pinged = asked = ms()
        while True:
            while self.waiting:
                await self._frame(writer, json.dumps(self.waiting.pop(0)).encode())
            now = ms()
            if now - pinged > PING_EVERY:
                pinged = now
                await self._frame(writer, b"ping")
            if now - asked > 1800000:
                asked = now
                await self._frame(writer, b'["time"]')
            if now - self.heard > SILENT_AFTER:
                raise OSError("the relay is silent")
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), 1)
            except asyncio.TimeoutError:
                pass

    # -------------------------------------------------------- incoming
    async def _connect(self):
        reader, writer = await asyncio.open_connection(self.host, self.port, ssl=self._ssl())
        key = b2a_base64(os.urandom(16)).decode().strip()
        writer.write(("GET /device HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (self.host, key)).encode())
        await writer.drain()
        status = await reader.readline()
        while (await reader.readline()).strip():
            pass
        if b" 101 " not in status:
            writer.close()
            await writer.wait_closed()
            raise OSError("the relay answered " + status.decode().strip())
        return reader, writer

    def _ssl(self):
        if not self.secure:
            return None
        import ssl
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.verify_mode = ssl.CERT_NONE  # see "Security" in the README
        return context

    async def _read(self, reader, writer):
        # One text message, or None at the end
        while True:
            a, b = await reader.readexactly(2)
            size = b & 127
            if size == 126:
                size = int.from_bytes(await reader.readexactly(2), "big")
            if size > MAX_FRAME or not a & 0x80:
                return None
            data = await reader.readexactly(size) if size else b""
            self.heard = ms()
            if a & 15 == 9:
                await self._frame(writer, data, 10)
            elif a & 15 == 8:
                return None
            elif a & 15 == 1 and data != b"pong":
                return data

    async def _session(self):
        reader, writer = await self._connect()
        self.heard = ms()
        try:
            while True:
                data = await self._read(reader, writer)
                if data is None:
                    return
                m = json.loads(data)
                if m[0] == "nonce":
                    await self._frame(writer, json.dumps(["auth", hmac_sha256(self.token, m[1].encode())]).encode())
                elif m[0] == "ok":
                    clock.set_local(m[1])
                    print("Connected to the relay")
                    self.online, self.waiting = True, []
                    self.addresses.clear()
                    self.arcade.disconnect_all()  # the relay makes all phones connect again
                    self.sender = asyncio.create_task(self._guard(self._sender(writer), writer))
                elif m[0] == "open":
                    self.addresses[m[1]] = m[2]
                elif m[0] == "msg":
                    if m[1] in self.addresses and isinstance(m[2], dict):
                        self.arcade.message(m[1], m[2], self.addresses[m[1]])
                elif m[0] == "close":
                    self.addresses.pop(m[1], None)
                    self.arcade.disconnect(m[1])
                elif m[0] == "time":
                    clock.set_local(m[1])
                elif m[0] == "notified":
                    self.notified = [m[1]]
        finally:
            if self.sender:
                self.sender.cancel()
                self.sender = None
            if self.online:
                self.online, self.lost_at = False, ms()
                self.arcade.disconnect_all()
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    sender = None

    async def _guard(self, job, writer):
        # If sending fails, close the socket, which also ends the reading side.
        try:
            await job
        except OSError as error:
            print("Relay:", error)
            writer.close()
            await writer.wait_closed()

    async def run(self):
        pause = 1
        while True:
            try:
                await self._session()
                if self.lost_at > ms() - 1000:
                    pause = 1
                print("The relay closed the connection. Is DEVICE_TOKEN right?" if pause > 1 else "Connection to the relay lost")
            except (OSError, EOFError, ValueError, IndexError, TypeError) as error:
                print("No connection to the relay:", repr(error))
            await asyncio.sleep(pause)
            pause = min(pause * 2, 60)
