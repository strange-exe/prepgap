"""Parse the LeetCode profile "Skills" panel as pasted by the user.

Deliberately paste-based: LeetCode's terms forbid scraping, so the user
copies their own data and we only parse text.

The parser works LINE BY LINE. An earlier version joined all lines with
spaces first, which glued any stray line (a heading, "320 problems solved")
onto the next topic name and stored the count under a nonsense key. Lines are
the one piece of structure a paste reliably has, so we keep them.
"""
import re

# Characters a topic label may contain. Parentheses are needed for
# "Heap (Priority Queue)"; digits, "." and "+" are allowed after the first
# letter so an unusual label is kept rather than silently dropped.
_NAME = r"[A-Za-z][A-Za-z0-9 \-&/'().+]*"
# The count: lower/upper-case x or the multiplication sign, then digits with
# optional thousands separators ("x 1,024").
_COUNT = r"[xX×]\s*(\d[\d,]*)"
# One chip, e.g. "Dynamic Programming x17". The name is matched lazily so
# several chips on one line ("Backtracking x6 Quickselect x2") split correctly.
_CHIP = re.compile(rf"({_NAME}?)\s*{_COUNT}")
_COUNT_ONLY = re.compile(rf"{_COUNT}\W*")      # a line that is just "x17"
_NAME_ONLY = re.compile(_NAME)                 # a line that could be a bare topic name
# Section labels of the panel. No LeetCode topic starts with one of these
# words, so removing them from the start of a line is safe.
_HEADER = re.compile(r"^\W*(advanced|intermediate|fundamental|skills|show less|show more)\b\W*", re.I)


def _int(digits: str) -> int:
    return int(digits.replace(",", ""))


def parse_skills(text: str) -> dict[str, int]:
    """Return {topic: solved_count}.

    Topics missing from the paste are simply absent from the result. Absent
    is NOT the same as "0 solved": the panel hides topics behind "Show more",
    so callers must word a missing topic as "not in the paste".
    """
    out: dict[str, int] = {}
    pending = None  # previous line, if it could be a topic name waiting for its "x17" line
    for raw in text.splitlines():
        line = _HEADER.sub("", raw.strip())   # also handles "Advanced Dynamic Programming x17"
        if not line:
            continue                          # blank lines keep `pending`: "Trie\n\nx2" still pairs up
        only_count = _COUNT_ONLY.fullmatch(line)
        if only_count:
            if pending:
                out[pending] = _int(only_count.group(1))
            pending = None
            continue
        chips = _CHIP.findall(line)
        for name, n in chips:
            out[" ".join(name.split())] = _int(n)
        # A line with no chip may be a name whose count is on the next line.
        pending = " ".join(line.split()) if not chips and _NAME_ONLY.fullmatch(line) else None
    return out
