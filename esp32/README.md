# ESP32 version (unfinished)

**This has never run on a real ESP32.** It is kept here as a starting point. Use the Raspberry Pi version on the `main` branch.

The idea: a classic ESP32 (WROOM) with MicroPython runs the game and the setup page. It cannot run the Cloudflare tunnel, so a small relay at Cloudflare serves the
game page and passes messages between the phones and the ESP32, which connects out to it.

```
phone ── relay at Cloudflare (relay/) ── ESP32 (esp32/) ── your network ── curtain
```

## State

Tested only in simulation: MicroPython 1.30 on a computer, the relay in Wrangler's local mode, and a fake curtain.

- Whole games, codes, queue, reconnecting, night mode and the setup page work there.
- Pictures and rules are the same as in the Raspberry Pi version.
- A run of 150 seconds over TLS with a 160 KB heap passed. The other tests passed with 120 KB. These are 64-bit figures; a 32-bit ESP32 should need less.

Open:

- **One end-to-end test failed once in about ten runs.** The cause is unknown.
- Speed, memory and Wi-Fi on a real ESP32 are unknown.
- The relay has never been deployed to Cloudflare.
- There are no installation instructions or install script. The ESP32 needs `main.py`, `secrets.py` (see `secrets.example.py`), the folder `app`, and `setup.html`, `setup.js` and `style.css`
  from `sn3k/web` in a folder `web`. The relay needs a secret `DEVICE_TOKEN` of at least 20 characters, the same as in `secrets.py`.
- **The ESP32 does not check the relay's certificate.** The token itself is never sent, only a proof of it, but somebody who controls the network in between could
  read and change the messages.

## Tests

```
MICROPYTHON=/path/to/micropython WRANGLER=/path/to/wrangler python3 -m unittest tests.test_esp32
```

Without the two variables, only the comparison with the Raspberry Pi version runs.
