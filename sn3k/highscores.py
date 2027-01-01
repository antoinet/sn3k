"""The public list of high scores: one entry per nickname, at most 30.

Nicknames come from strangers and are shown to strangers. Everything that is not on the short list of allowed
characters is refused here, when a name arrives and again when the file is read. The pages also insert names as
plain text only, never as HTML.
"""
import json
import logging
import re
from datetime import datetime

log = logging.getLogger("sn3k.highscores")
MAX_ENTRIES = 30
NAME = re.compile(r"[A-Za-z0-9_-]{1,12}")
LETTER_OR_DIGIT = re.compile(r"[A-Za-z0-9]")


def check_name(value):
    """Returns the nickname, or None for an empty one. Raises ValueError for everything else."""
    if value == "":
        return None
    if not isinstance(value, str) or not NAME.fullmatch(value) or not LETTER_OR_DIGIT.search(value):
        raise ValueError("Not a valid nickname.")
    return value


def check_entry(entry):
    """A clean copy of an entry from the file, or ValueError."""
    if not isinstance(entry, dict):
        raise ValueError("Not an entry.")
    name, score, time = check_name(entry.get("name")), entry.get("score"), entry.get("time")
    if name is None or type(score) is not int or not 1 <= score <= 400 or not isinstance(time, str):
        raise ValueError("Not an entry.")
    moment = datetime.fromisoformat(time)
    if moment.tzinfo is None:
        raise ValueError("No time zone.")
    return {"name": name, "score": score, "time": moment.isoformat(timespec="seconds")}


class Highscores:
    def __init__(self, path):
        self.path = path
        self.entries = []  # best first
        try:
            stored = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            log.error("Cannot read the high scores: %s", error)
            return
        for entry in reversed(stored if isinstance(stored, list) else []):  # the lowest first, so that ties keep their order
            try:
                self._insert(check_entry(entry))
            except ValueError:
                log.warning("Skipped an invalid high score")

    def _find(self, name):
        """Upper and lower case count as the same player."""
        return next((e for e in self.entries if e["name"].lower() == name.lower()), None)

    def _insert(self, entry):
        old = self._find(entry["name"])
        if old:
            if old["score"] > entry["score"]:
                return False
            self.entries.remove(old)
        # In a tie, the newer score goes first.
        place = next((i for i, e in enumerate(self.entries) if e["score"] <= entry["score"]), len(self.entries))
        self.entries.insert(place, entry)
        del self.entries[MAX_ENTRIES:]
        return place < MAX_ENTRIES

    def add(self, name, score):
        """Returns True if the list changed."""
        name = check_name(name)
        if name is None or score < 1:
            return False
        changed = self._insert({"name": name, "score": score, "time": datetime.now().astimezone().isoformat(timespec="seconds")})
        if changed:
            self._save()
        return changed

    def remove(self, name):
        entry = self._find(name) if isinstance(name, str) else None
        if entry:
            self.entries.remove(entry)
            self._save()
        return entry is not None

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.entries, indent=1), "utf-8")
            temporary.replace(self.path)
        except OSError as error:
            log.error("Cannot save the high scores: %s", error)
