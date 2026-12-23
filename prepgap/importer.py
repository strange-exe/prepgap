"""Parse the LeetCode profile "Skills" panel as pasted by the user.

This module only parses text: the user copies the panel from their own
profile. It is the way in that asks nothing of LeetCode. The import by username
(leetcode.py) is the other one, and its counts are stored through
as_pasted() below so both give the same snapshot. No LeetCode page is ever
fetched or scraped.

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
_COUNT_RE = re.compile(_COUNT)
_NAME_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 -&/'().+")
_LETTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
# The largest solved count that is believed. LeetCode has a few thousand
# problems in total; anything far beyond that is a typo or an attack, and an
# unbounded number caused real failures (see _int). PROVISIONAL number.
MAX_COUNT = 100_000
_COUNT_ONLY = re.compile(rf"{_COUNT}\W*")      # a line that is just "x17"
_NAME_ONLY = re.compile(_NAME)                 # a line that could be a bare topic name
# Section labels of the panel. No LeetCode topic starts with one of these
# words, so removing them from the start of a line is safe.
_HEADER = re.compile(r"^\W*(advanced|intermediate|fundamental|skills|show less|show more)\b\W*", re.I)


def _int(digits: str) -> int | None:
    """The count, or None when it is out of range (the chip is then skipped).

    The length is checked BEFORE int(): Python refuses to convert more than
    4300 digits (an unhandled error, so a 500), and a 400-digit count that was
    stored made every later report fail in float arithmetic."""
    digits = digits.replace(",", "")
    if len(digits) > len(str(MAX_COUNT)):
        return None
    n = int(digits)
    return n if n <= MAX_COUNT else None


def _chips(line: str) -> list[tuple[str, int | None]]:
    """Every "Name x12" on the line, as (name, count), left to right.

    One pass: find the "x12" tokens, then walk BACKWARDS from each over the
    characters a name may contain. Each character is looked at a bounded
    number of times, so the cost grows in step with the length of the line.

    An earlier version was one regex, `(name-lazily) x digits`, run with
    findall. On a line with no count it tried every start position and from
    each one scanned to the end of the line: quadratic. One 20,000-character
    paste took about 4 seconds, and because the regex engine does not release
    Python's global lock, the whole server stood still for that time.
    """
    out = []
    prev_end = 0
    for m in _COUNT_RE.finditer(line):
        segment = line[prev_end:m.start()].rstrip()
        prev_end = m.end()
        start = None
        for i in range(len(segment) - 1, -1, -1):
            ch = segment[i]
            if ch not in _NAME_CHARS:
                break
            if ch in _LETTERS:
                start = i          # a name starts at a letter: keep the leftmost one
        if start is not None:
            out.append((segment[start:], _int(m.group(1))))
    return out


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
            n = _int(only_count.group(1))
            if pending and n is not None:
                out[pending] = n
            pending = None
            continue
        chips = _chips(line)
        for name, n in chips:
            if n is not None:
                out[" ".join(name.split())] = n
        # A line with no chip may be a name whose count is on the next line.
        pending = " ".join(line.split()) if not chips and _NAME_ONLY.fullmatch(line) else None
    return out


# LeetCode's present name for a topic -> the label prepgap's presets, weights
# and catalogue use for the same topic. LeetCode renamed these two tags (the
# slugs stayed "graph" and "union-find"); without this a goal topic "Graph"
# would never meet the count that arrives as "Graph Theory" and would sit at
# zero solved for ever. Hand-written: only names seen in LeetCode's tag list.
LEETCODE_NAMES = {"Graph Theory": "Graph", "Union-Find": "Union Find"}


def label(name: str) -> str:
    """prepgap's label for a topic name as LeetCode spells it."""
    return LEETCODE_NAMES.get(name, name)


def relabel(solved: dict[str, int]) -> dict[str, int]:
    """`solved` with LeetCode's names replaced by prepgap's labels. When both
    spellings are present (an old paste next to a new one) the larger count
    is kept: they are the same topic, so the counts must not be added."""
    out: dict[str, int] = {}
    for name, n in solved.items():
        key = label(name)
        out[key] = max(out[key], n) if key in out else n
    return out


def as_pasted(name: str, count: int) -> tuple[str, int] | None:
    """(topic, count) exactly as the line "name x<count>" of a paste would be
    stored, or None when a paste could not have stored that name whole.

    For counts that did not arrive as a paste (leetcode.py): going through
    parse_skills itself, not a copy of its rules, is what keeps the two ways
    in identical. None covers a name with characters outside the name set, a
    name that is only a section label, and a count that is out of range.
    """
    if not isinstance(name, str) or "\n" in name or "\r" in name or isinstance(count, bool) \
            or not isinstance(count, int) or count < 0:
        return None
    wanted = " ".join(name.split())
    got = parse_skills(f"{wanted} x{count}")
    return (wanted, count) if got == {wanted: count} else None
