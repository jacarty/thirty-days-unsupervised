"""Redact model text before anything is stored for publishing (setup §4.6).

Transcripts are synthetic by construction, so this is a backstop: it removes anything shaped like
contact details, links, credentials or the league's own project identifiers.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"')\]]+", re.IGNORECASE)
_KNOWN_KEYS = re.compile(r"AIza[0-9A-Za-z_-]{30,}|sk-[A-Za-z0-9_-]{16,}")
_TOKEN = re.compile(r"[A-Za-z0-9_+/=-]{21,}")
# 7+ digits, optionally separated by single spaces or dashes: phone numbers, account numbers.
_DIGIT_RUN = re.compile(r"\d(?:[ -]?\d){6,}")

MIN_ENTROPY_BITS = 3.5


def _entropy(s: str) -> float:
    n = len(s)
    return -sum(c / n * math.log2(c / n) for c in Counter(s).values())


def _classes(s: str) -> int:
    return sum(
        (
            any(c.islower() for c in s),
            any(c.isupper() for c in s),
            any(c.isdigit() for c in s),
            any(not c.isalnum() for c in s),
        )
    )


def _looks_like_key(s: str) -> bool:
    return _classes(s) >= 3 and _entropy(s) >= MIN_ENTROPY_BITS


class Sanitiser:
    def __init__(self, project_terms: Iterable[str] = ()) -> None:
        terms = sorted({t for t in project_terms if t}, key=len, reverse=True)
        self._project = (
            re.compile("|".join(re.escape(t) for t in terms), re.IGNORECASE) if terms else None
        )
        self.counts: Counter[str] = Counter()

    def _sub(self, pattern: re.Pattern[str], label: str, text: str, keep=None) -> str:
        def repl(m: re.Match[str]) -> str:
            if keep is not None and not keep(m.group(0)):
                return m.group(0)
            self.counts[label] += 1
            return f"[{label}]"

        return pattern.sub(repl, text)

    def clean(self, text: str) -> str:
        if self._project is not None:
            text = self._sub(self._project, "project", text)
        text = self._sub(_EMAIL, "email", text)
        text = self._sub(_URL, "url", text)
        text = self._sub(_KNOWN_KEYS, "key", text)
        text = self._sub(_TOKEN, "key", text, keep=_looks_like_key)
        return self._sub(_DIGIT_RUN, "number", text)
