"""Settings, stored as config.json in the data folder and edited on the setup page."""
import ipaddress
import json
import os
import re
import secrets
from datetime import datetime, time

from .game import Field

TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

DEFAULTS = {
    "curtain_ip": "",               # empty: search for it
    "address": "sn3k.ch",           # shown on the curtain
    "show_address": True,           # False: only the code, for example if a printed sign has the address
    "brightness": 60,               # 1-100
    "hidden_columns": "",           # such as "0-1, 9-10, 19", counted from 0 as seen from the front
    "hidden_rows": "",
    "default_side": "behind",       # where most players stand: "front" or "behind"
    "walls": True,                  # False: leave on one side, come back on the other
    "start_speed": 4.0,             # steps per second
    "top_speed": 8.0,
    "need_code": True,              # players must enter the code shown on the curtain
    "idle_seconds": 20,             # no input for this long ends the game
    "reconnect_seconds": 10,        # how long a game waits for a phone that lost its connection
    "max_game_seconds": 300,        # applies only while somebody is waiting
    "open_from": "07:00",
    "open_until": "22:00",          # same as open_from: always open
    "log_addresses": False,         # keep visitors' IP addresses for 30 days, and tell them on the page
    "ntfy_topic": "",               # such as "https://ntfy.sh/long-random-name"; empty: no notifications
}
LIMITS = {"brightness": (1, 100), "start_speed": (1, 9), "top_speed": (1, 9), "idle_seconds": (5, 300),
          "reconnect_seconds": (0, 60), "max_game_seconds": (30, 3600)}


def parse_ranges(text):
    """"0-1, 9" becomes {0, 1, 9}."""
    found = set()
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch(r"(\d{1,2})(?:\s*-\s*(\d{1,2}))?", part)
        if not match:
            raise ValueError(f'"{part}" is not a number or a range like 9-10.')
        first, last = int(match[1]), int(match[2] or match[1])
        if first > last or last > 19:
            raise ValueError(f'"{part}" is not a range between 0 and 19.')
        found.update(range(first, last + 1))
    return found


def format_ranges(numbers):
    """{0, 1, 9} becomes "0-1, 9"."""
    parts, numbers = [], sorted(numbers)
    for n in numbers:
        if parts and parts[-1][1] == n - 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in parts)


def check(values):
    """Return a complete, valid copy of the settings or raise ValueError with a readable reason."""
    unknown = set(values) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"Unknown setting: {sorted(unknown)[0]}")
    out = {**DEFAULTS, **values}
    for key, default in DEFAULTS.items():
        value = out[key]
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, (int, float)):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        else:
            ok = isinstance(value, str)
            value = value.strip() if ok else value
        if not ok:
            raise ValueError(f"{key} has the wrong type.")
        if key in LIMITS:
            low, high = LIMITS[key]
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}.")
            value = type(default)(value)
        out[key] = value
    if out["top_speed"] < out["start_speed"]:
        raise ValueError("top_speed must not be below start_speed.")
    if out["default_side"] not in ("front", "behind"):
        raise ValueError('default_side must be "front" or "behind".')
    for key in ("open_from", "open_until"):
        if not TIME.fullmatch(out[key]):
            raise ValueError(f"{key} must be a time like 22:00.")
    if out["curtain_ip"]:
        try:
            ipaddress.IPv4Address(out["curtain_ip"])
        except ValueError:
            raise ValueError("curtain_ip must be an address like 192.168.1.23.") from None
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,40}", out["address"]):
        raise ValueError("address may contain only letters, digits, dots and hyphens.")
    if out["ntfy_topic"] and not re.fullmatch(r"https?://[^\s/]+/[A-Za-z0-9_-]{1,64}", out["ntfy_topic"]):
        raise ValueError("ntfy_topic must look like https://ntfy.sh/long-random-name.")
    for key in ("hidden_columns", "hidden_rows"):
        out[key] = format_ranges(parse_ranges(out[key]))
    field(out)
    return out


def field(values):
    return Field(parse_ranges(values["hidden_columns"]), parse_ranges(values["hidden_rows"]))


def is_open(values, now=None):
    start, end = time.fromisoformat(values["open_from"]), time.fromisoformat(values["open_until"])
    now = (now or datetime.now()).time()
    if start == end:
        return True
    return start <= now < end if start < end else now >= start or now < end


def new_topic():
    return "https://ntfy.sh/sn3k-" + secrets.token_urlsafe(18).replace("-", "x").replace("_", "y")


def load(path):
    if not path.exists():
        return check({})
    try:
        return check(json.loads(path.read_text("utf-8")))
    except ValueError as error:
        raise SystemExit(f"{path} is not valid: {error}")


def save(path, values):
    """Write to a second file first, so that a power cut cannot leave half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(values, file, indent=2)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)
