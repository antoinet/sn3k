"""Start everything: python3 -m sn3k --help"""
import argparse
import asyncio
import logging
import signal
from pathlib import Path

from aiohttp import web

from . import config
from .arcade import Arcade
from .curtain import REPLY_PORT, Curtain
from .highscores import Highscores
from .server import Site
from .visits import Visits

log = logging.getLogger("sn3k")


def arguments():
    p = argparse.ArgumentParser(prog="python3 -m sn3k", description="Snake on a Govee H70BC LED curtain.")
    p.add_argument("--data", type=Path, default=Path("data"), help="folder for settings and the log (default: data)")
    p.add_argument("--public-port", type=int, default=8000, help="the game, for the tunnel (default: 8000)")
    p.add_argument("--setup-port", type=int, default=8001, help="game and setup, for your network (default: 8001)")
    p.add_argument("--simulate", action="store_true", help="run without a curtain; see the picture on the setup page")
    return p.parse_args()


async def serve(args):
    settings = config.load(args.data / "config.json")
    curtain = Curtain(settings["curtain_ip"], settings["brightness"], args.simulate)
    visits = Visits(args.data / "visits.jsonl", settings["log_addresses"])
    arcade = Arcade(settings, curtain, args.data / "games.jsonl", visits=visits,
                    highscores=Highscores(args.data / "highscores.json"))
    site = Site(arcade, args.data / "config.json")
    arcade.notify = site.notify
    try:
        await curtain.open()
    except OSError as error:
        raise SystemExit(f"Cannot use UDP port {REPLY_PORT}: {error}. Is another Govee program running?")

    stop = asyncio.Event()
    try:
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    except NotImplementedError:  # Windows
        pass

    runners = []
    tasks = [asyncio.ensure_future(job()) for job in (curtain.watch, curtain.stream, arcade.run)]
    try:
        for app, host, port in ((site.public(), "127.0.0.1", args.public_port),
                                (site.private(), "0.0.0.0", args.setup_port)):
            runner = web.AppRunner(app, access_log=None)  # an access log would contain visitors' addresses
            await runner.setup()
            runners.append(runner)
            try:
                await web.TCPSite(runner, host, port).start()
            except OSError as error:
                raise SystemExit(f"Cannot use port {port}: {error}")
        log.info("Game for the tunnel: http://127.0.0.1:%s", args.public_port)
        log.info("Setup page: http://<this computer's address>:%s/setup", args.setup_port)
        waiting = asyncio.ensure_future(stop.wait())
        done, _ = await asyncio.wait([waiting, *tasks], return_when=asyncio.FIRST_COMPLETED)
        for task in done - {waiting}:
            task.result()  # a background job ended, which only happens with an error
    finally:
        for task in tasks:
            task.cancel()
        curtain.close()
        await site.say_goodbye()
        for runner in runners:
            await runner.cleanup()
        await site.close()


def main():
    args = arguments()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(serve(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
