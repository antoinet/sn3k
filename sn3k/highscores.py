"""The public list of the 30 highest scores. A nickname can appear several times.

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
    """Returns the nickname if it is valid, otherwise raises ValueError."""
    if not isinstance(value, str) or not NAME.fullmatch(value) or not LETTER_OR_DIGIT.search(value):
        raise ValueError("Not a valid nickname.")
    return value


def check_entry(entry):
    """A clean copy of an entry from the file, or ValueError."""
    if not isinstance(entry, dict):
        raise ValueError("Not an entry.")
    name, score, time = check_name(entry.get("name")), entry.get("score"), entry.get("time")
    if type(score) is not int or not 1 <= score <= 400 or not isinstance(time, str):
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

    def _insert(self, entry):
        # In a tie, the newer score goes first.
        place = next((i for i, e in enumerate(self.entries) if e["score"] <= entry["score"]), len(self.entries))
        self.entries.insert(place, entry)
        del self.entries[MAX_ENTRIES:]
        return place < MAX_ENTRIES

    def add(self, name, score):
        """Returns the new entry, or None if the score did not make it into the list."""
        name = check_name(name)
        if score < 1:
            return None
        entry = {"name": name, "score": score, "time": datetime.now().astimezone().isoformat(timespec="seconds")}
        if not self._insert(entry):
            return None
        self._save()
        return entry

    def remove(self, entry):
        """Takes an entry as in the list, because a nickname can appear several times."""
        if entry not in self.entries:
            return False
        self.entries.remove(entry)
        self._save()
        return True

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.entries, indent=1), "utf-8")
            temporary.replace(self.path)
        except OSError as error:
            log.error("Cannot save the high scores: %s", error)
