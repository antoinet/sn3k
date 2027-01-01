# Settings, stored as config.json on the ESP32. Names and meaning are explained in ../../sn3k/config.py.
import json
import os

from .rules import Field

FILE = "config.json"
DEFAULTS = {
    "curtain_ip": "", "address": "sn3k.ch", "brightness": 60, "hidden_columns": "", "hidden_rows": "",
    "default_side": "behind", "walls": True, "start_speed": 4.0, "top_speed": 8.0, "need_code": True,
    "idle_seconds": 20, "reconnect_seconds": 10, "max_game_seconds": 300,
    "open_from": "07:00", "open_until": "22:00", "ntfy_topic": "",
}
LIMITS = {"brightness": (1, 100), "start_speed": (1, 9), "top_speed": (1, 9), "idle_seconds": (5, 300),
          "reconnect_seconds": (0, 60), "max_game_seconds": (30, 3600)}
LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def number(text, low, high):
    if not text or len(text) > 3 or not all(c in "0123456789" for c in text) or not low <= int(text) <= high:
        raise ValueError('"%s" is not a number from %d to %d.' % (text, low, high))
    return int(text)


def parse_ranges(text):
    found = set()
    for part in text.split(","):
        part = part.strip()
        if part:
            ends = part.split("-")
            first, last = number(ends[0].strip(), 0, 19), number(ends[-1].strip(), 0, 19)
            if len(ends) > 2 or first > last:
                raise ValueError('"%s" is not a number or a range like 9-10.' % part)
            found.update(range(first, last + 1))
    return found


def format_ranges(numbers):
    parts = []
    for n in sorted(numbers):
        if parts and parts[-1][1] == n - 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    return ", ".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in parts)


def check(values):
    for key in values:
        if key not in DEFAULTS:
            raise ValueError("Unknown setting: %s" % key)
    out = {}
    for key, default in DEFAULTS.items():
        value = values.get(key, default)
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, str):
            ok = isinstance(value, str)
            value = value.strip() if ok else value
        else:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not ok:
            raise ValueError("%s has the wrong type." % key)
        if key in LIMITS:
            low, high = LIMITS[key]
            if not low <= value <= high:
                raise ValueError("%s must be between %s and %s." % (key, low, high))
            value = type(default)(value)
        out[key] = value
    if out["top_speed"] < out["start_speed"]:
        raise ValueError("top_speed must not be below start_speed.")
    if out["default_side"] not in ("front", "behind"):
        raise ValueError('default_side must be "front" or "behind".')
    for key in ("open_from", "open_until"):
        t = out[key]
        if len(t) != 5 or t[2] != ":":
            raise ValueError("%s must be a time like 22:00." % key)
        number(t[:2], 0, 23), number(t[3:], 0, 59)
    if out["curtain_ip"]:
        parts = out["curtain_ip"].split(".")
        if len(parts) != 4:
            raise ValueError("curtain_ip must be an address like 192.168.1.23.")
        for part in parts:
            number(part, 0, 255)
    if not 1 <= len(out["address"]) <= 40 or not all(c in LETTERS + ".-" for c in out["address"]):
        raise ValueError("address may contain only letters, digits, dots and hyphens.")
    topic = out["ntfy_topic"]
    if topic:
        parts = topic.split("/")
        if len(parts) != 4 or parts[0] != "https:" or parts[1] or not parts[2] or not parts[3] or len(topic) > 120 \
                or not all(c in LETTERS + "_-" for c in parts[3]) or not all(c in LETTERS + ".-:" for c in parts[2]):
            raise ValueError("ntfy_topic must look like https://ntfy.sh/long-random-name.")
    for key in ("hidden_columns", "hidden_rows"):
        out[key] = format_ranges(parse_ranges(out[key]))
    field(out)
    return out


def field(values):
    return Field(parse_ranges(values["hidden_columns"]), parse_ranges(values["hidden_rows"]))


def is_open(values, clock):  # clock: "14:12"
    start, end = values["open_from"], values["open_until"]
    if start == end:
        return True
    return start <= clock < end if start < end else clock >= start or clock < end


def load():
    try:
        with open(FILE) as file:
            return check(json.load(file))
    except OSError:
        return check({})
    except ValueError as error:
        print("config.json is not valid, using the defaults:", error)
        return check({})


def save(values):
    with open("config.tmp", "w") as file:  # a power cut must not leave half a file
        json.dump(values, file)
    os.rename("config.tmp", FILE)
