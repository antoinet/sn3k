# Two clocks: milliseconds since the start, and the local time, which the relay tells us.
import time

_last, _ms = time.ticks_ms(), 0
_base = None  # (ms, seconds, "+01:00")


def ms():
    # ticks_ms() starts again at 0 every 12 days; this does not.
    global _last, _ms
    ticks = time.ticks_ms()
    _ms += time.ticks_diff(ticks, _last)
    _last = ticks
    return _ms


def set_local(text):  # "2027-01-01T14:12:03+01:00"
    global _base
    numbers = [int(text[a:b]) for a, b in ((0, 4), (5, 7), (8, 10), (11, 13), (14, 16), (17, 19))]
    _base = ms(), time.mktime(tuple(numbers) + (0, 0)), text[19:]


def local():
    # "2027-01-01T14:12:03+01:00", or None if the time is not known yet
    if not _base:
        return None
    t = time.localtime(_base[1] + (ms() - _base[0]) // 1000)
    return "%04d-%02d-%02dT%02d:%02d:%02d%s" % (t[0], t[1], t[2], t[3], t[4], t[5], _base[2])
