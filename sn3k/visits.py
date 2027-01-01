"""An optional log of visitors' addresses, one JSON object per line. Off unless switched on in the settings.

Addresses are personal data, so they are kept apart from the log of games and deleted after KEEP_DAYS.
"""
import json
import logging
from collections import deque
from datetime import datetime, timedelta

log = logging.getLogger("sn3k.visits")
KEEP_DAYS = 30
MAX_BYTES = 5_000_000  # a flood of visits must not fill the disk


class Visits:
    def __init__(self, path, enabled=False):
        self.path, self.enabled = path, enabled
        self.last = deque(maxlen=20)
        self.cleaned = None
        self.clean()

    def clean(self):
        """Remove old entries, and the older half if the file is too large."""
        self.cleaned = datetime.now().date()
        try:
            lines = self.path.read_text("utf-8").splitlines()
        except FileNotFoundError:
            return
        except OSError as error:
            log.error("Cannot read the visits: %s", error)
            return
        oldest, kept = datetime.now().astimezone() - timedelta(days=KEEP_DAYS), []
        for line in lines:
            try:
                entry = json.loads(line)
                if datetime.fromisoformat(entry["time"]) >= oldest:
                    kept.append((line, entry))
            except (ValueError, KeyError, TypeError):  # half a line after a power cut
                continue
        if sum(len(line) + 1 for line, _ in kept) > MAX_BYTES:
            kept = kept[len(kept) // 2:]
        self.last.clear()
        self.last.extend(entry for _, entry in kept)
        if len(kept) != len(lines):
            try:
                temporary = self.path.with_suffix(".tmp")
                temporary.write_text("".join(line + "\n" for line, _ in kept), "utf-8")
                temporary.replace(self.path)
            except OSError as error:
                log.error("Cannot clean the visits: %s", error)

    def daily(self):
        if self.cleaned != datetime.now().date():
            self.clean()

    def add(self, event, address, **more):
        if not self.enabled or not address:
            return
        entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "address": address, "event": event, **more}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as file:
                file.write(json.dumps(entry) + "\n")
                size = file.tell()
        except OSError as error:
            log.error("Cannot write the visits: %s", error)
            return
        self.last.append(entry)
        if size > MAX_BYTES:
            self.clean()
