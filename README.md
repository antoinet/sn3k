# sn3k

Snake on a [Govee H70BC LED curtain](https://github.com/antoinet/H70BC), for people walking past. The curtain in the window shows a web address and a code.
Anyone who sees it can open the page on a phone and steer the snake.

![The curtain behind a window with four panes: address, code, a game and the score](docs/images/game.gif)

![The page on a phone: entering the code, steering, and the score](docs/images/phone.png)

## What it does

- **Advertises** the address and a four-digit code until somebody plays, and again when they leave. If a printed sign has the
  address, the curtain can show just the code.
- **Plays around the window frame.** You mark the columns and rows that are hidden. Targets never appear there. The snake can pass behind the bars in the middle, but not
  behind the frame at the edge.
- **Works from both sides.** You choose where most players stand. A player on the other side can swap left and right.
- **Queues** players and lets a phone return to its game after a lost connection.
- **Keeps high scores** of the 30 best players. Everybody can see them on the page, also without a code.
- **Logs** every game and, if you like, sends a **notification** to your phone when one starts.
- **Sleeps** at night.

On a laptop, the page shows a live view of the game, and the arrow keys steer. Phones show only the controls, because the curtain is the screen.

The page is available in English, German and French, depending on the phone.

## How it works

```
phone ── internet ── Cloudflare ══ tunnel ══ Raspberry Pi ── your network ── curtain
                                             the game runs here
```

The Raspberry Pi opens the tunnel from the inside, so the router needs no open port. Phones send only turns, and laptops also receive the live view. The game itself runs on the Raspberry Pi, which sends up to
ten pictures a second to the curtain.

| Port | What | Who can reach it |
| --- | --- | --- |
| 8000 | the game | only programs on the Raspberry Pi, which includes the tunnel |
| 8001 | the game and the setup page | your home network |

## Try it without a curtain

Needs Python 3.9 or newer. With [uv](https://docs.astral.sh/uv/), on any computer:

```
git clone https://github.com/antoinet/sn3k
cd sn3k
uv run --with aiohttp python -m sn3k --simulate
```

Open <http://localhost:8001/setup> to see the curtain and <http://localhost:8001/> to play.

## Install on a Raspberry Pi

You need a Raspberry Pi in the same network as the curtain, with Raspberry Pi OS 12 (Bookworm) or newer. In the Govee app, **LAN Control** must be on for the curtain.

```
sudo apt update
sudo apt install -y git python3-aiohttp
sudo git clone https://github.com/antoinet/sn3k /opt/sn3k
sudo cp /opt/sn3k/deploy/sn3k.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sn3k
```

The curtain should show the address after a few seconds. If not, look at the messages with `journalctl -u sn3k -f`.

Check that the time zone is right, because the opening hours depend on it: `timedatectl`. To change it: `sudo timedatectl set-timezone Europe/Zurich`.

### Set it up

On a phone or computer in your network, open `http://raspberrypi.local:8001/setup`, with the name or address of your Raspberry Pi. It is easiest with a phone, standing where
your players will stand.

1. Choose where most players stand, then tap **Show text on the curtain**. If the text is mirrored, choose the other side.
2. Tap **Show zones on the curtain**. Hide columns and rows until you see no red LEDs, and the white border is just inside the window frame.
3. Set the brightness and the hours, and save.

You can already play in your own network, at `http://raspberrypi.local:8001/`.

### Notifications

1. Install the [ntfy](https://ntfy.sh) app. It needs no account.
2. On the setup page, tap **Create a topic** and save.
3. In the app, subscribe to the same topic: the part after `https://ntfy.sh/`.
4. Tap **Send a test**.

Anyone who knows the topic can read the messages and send their own, so keep it to yourself. The messages say that a game has started and give the player's nickname.

### Put it on the internet

1. Register a domain and add it to a free [Cloudflare](https://dash.cloudflare.com) account. Cloudflare names two name servers; enter them at your registrar. It can take some
   hours until the domain is active.
2. In the Cloudflare dashboard, go to **Networking > Tunnels** and create a tunnel. Choose the operating system of your Raspberry Pi and run the commands it shows there. They install the
   tunnel as a service, so it also starts after a power cut. They contain a secret token: do not publish them.
3. Open the tunnel, go to **Routes**, and choose **Add route > Published application**. Leave the subdomain empty, choose your domain, and enter the service URL
   **`http://localhost:8000`**.
4. In the settings of your domain, turn on **Always Use HTTPS** (under SSL/TLS > Edge Certificates).

> **Use port 8000, not 8001.** Port 8001 has the setup page. It refuses visitors who come through the tunnel, but do not rely on that alone.

Then test it with a phone that is **not** in your Wi-Fi.

### Update

```
sudo git -C /opt/sn3k pull
sudo systemctl restart sn3k
```

Settings and the log are in `/var/lib/sn3k` and stay as they are.

## Details

**Codes.** A new code appears every five minutes, and the previous one stays valid for another five. After a game, the same phone can play again for ten minutes without a code.
Five wrong codes block an address for up to a minute. The code keeps out people who cannot see the curtain. It cannot stop somebody from passing it on.

**When a game ends.** After a crash, a shock wave runs over the curtain, the snake falls apart, and a sad face appears. A place in the high scores gets fireworks instead. Games end with a crash, 20 seconds without input, or 10 seconds without a connection. While others wait, a game lasts five minutes at most. Most of these times are on the setup page.

**Turning the curtain off by hand.** If you turn it off in the Govee app, the game pauses and the page says so. Turn it on in the app to go on. Otherwise, it comes back at the next opening time.

**Pictures from the Govee app** are replaced as long as this program runs. Stop it with `sudo systemctl stop sn3k`, which also turns the curtain off.

**High scores.** One entry per nickname, with the best result; upper and lower case count as the same. In a tie, the newer score is ahead. Nicknames may have up to 12 letters
from A to Z, digits, `-` and `_`; the server refuses anything else. Nobody checks who is behind a nickname. Remove unsuitable ones on the setup page. The list is in
`/var/lib/sn3k/highscores.json`.

**Log.** One line per game in `/var/lib/sn3k/games.jsonl`:

```json
{"start": "2027-01-01T18:04:11+01:00", "seconds": 73, "score": 12, "end": "crash", "side": "behind", "name": "Ada_1"}
```

**Privacy.** By default, the program stores no addresses or cookies, and only the nicknames that players enter. They appear in the
high scores, in the log of games and in your notifications. It keeps visitors' addresses in memory only to limit wrong codes and connections. Cloudflare carries the traffic and sees
the addresses.

**Log of visitors' addresses.** Off by default; switch it on under *Visitors* on the setup page. Visits, wrong codes and finished games then go to
`/var/lib/sn3k/visits.jsonl` with the full IP address. Entries are deleted after 30 days, and the game page tells visitors about it. IP addresses are personal data in many
countries, so check which rules apply to you.

```json
{"time": "2027-01-01T18:04:11+01:00", "address": "203.0.113.9", "event": "game", "name": "Ada_1", "score": 12, "seconds": 73}
```

**Security.** The program runs as a user without rights who can write only to its own folder. Still, it takes data from strangers on a device in your network. Keep the
Raspberry Pi updated, and use the guest network for it only if the curtain is in there as well.

## The code

| File | What |
| --- | --- |
| `sn3k/game.py` | rules, and the field with its hidden places |
| `sn3k/arcade.py` | codes, queue, timeouts, and what the curtain shows when |
| `sn3k/draw.py` | text and pictures for the curtain |
| `sn3k/curtain.py` | the curtain's network protocol ([explained here](https://github.com/antoinet/H70BC/blob/main/docs/pictures-and-animations.md)) |
| `sn3k/server.py` | the two websites and the notifications |
| `sn3k/config.py` | settings |
| `sn3k/highscores.py` | the high scores and the check of nicknames |
| `sn3k/visits.py` | the optional log of addresses |
| `sn3k/web/` | the pages |

The tests play whole games against a simulated curtain: `python3 -m unittest`. They use the curtain's UDP ports, so stop the service first.

The curtain protocol is unofficial. A firmware update could change it.
