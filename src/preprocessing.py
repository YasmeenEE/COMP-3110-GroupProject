"""
Step 1: Preprocessing; cleaning up lines before comparing them.

Make everything lowercase, replace extra whitespace with a single space,
and remove spaces at the start and end. This keeps changes in case or
indentation from getting in the way.

For example:
    "    FileReader fr = new FileReader(path);" -> "filereader fr = new filereader(path);"
"""

from __future__ import annotations

import re

_WS_RE = re.compile(r"\s+")
# spaces touching punctuation / operators (not between words)
_SPACE_AROUND_PUNCT_RE = re.compile(r"\s*([^\w\s])\s*")


def normalize(line: str) -> str:
    """Normalise a single line (Step 1)."""
    line = line.lower()
    line = _WS_RE.sub(" ", line).strip()
    line = _SPACE_AROUND_PUNCT_RE.sub(r"\1", line)  # ") ;" -> ");", "+ " -> "+"
    return line


def preprocess(lines: list[str]) -> list[str]:
    """Apply Step 1 to every line of a file (given as a list of raw lines)."""
    return [normalize(line) for line in lines]
