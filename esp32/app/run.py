# Puts everything together.
import asyncio
import gc

from . import settings
from .arcade import Arcade
from .curtain import Curtain
from .relay import Relay
from .setup import Setup


async def main(host, token, secure, port, web):
    values = settings.load()
    relay = Relay(host, token, secure)
    curtain = Curtain(values["curtain_ip"], values["brightness"])
    arcade = relay.arcade = Arcade(values, curtain, relay)
    await asyncio.start_server(Setup(arcade, relay, web).handle, "0.0.0.0", port)
    gc.collect()
    # If one of these ends with an error, main.py starts the ESP32 again.
    await asyncio.gather(curtain.watch(), curtain.stream(), arcade.run(), relay.run())


def start(host, token, secure=True, port=80, web="web"):
    asyncio.run(main(host, token, secure, port, web))
