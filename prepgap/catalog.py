"""Problem catalog: a small hand-curated list of LeetCode problems with links
and our own hints.

What we store, and why only that:
- slug, title, difficulty, topic tags: plain facts needed to link and sort.
- hints: ORIGINAL wording written for this project, in three levels
  (1 = nudge, 2 = approach, 3 = near-complete outline).
We store no problem statements, editorials or official hints, and this module
never contacts LeetCode: it only builds a URL for the user to open themselves.
"""
import json
import pathlib
from functools import lru_cache

CATALOG_DIR = pathlib.Path(__file__).parent.parent / "data" / "catalog"
DIFFICULTIES = ("Easy", "Medium", "Hard")
_FIELDS = ("slug", "title", "difficulty", "primary", "topics", "hints")


def _validate(p, where: str) -> None:
    """Fail loudly at load time: a bad entry found now is cheaper than a
    KeyError in front of a user later."""
    if not isinstance(p, dict):
        raise ValueError(f"{where}: entry is not an object")
    missing = [f for f in _FIELDS if f not in p]
    if missing:
        raise ValueError(f"{where}: missing {missing}")
    for f in ("slug", "title", "primary"):
        if not isinstance(p[f], str) or not p[f]:
            raise ValueError(f"{where}: {f} must be a non-empty string")
    if p["difficulty"] not in DIFFICULTIES:
        raise ValueError(f"{where}: difficulty must be one of {DIFFICULTIES}")
    if not isinstance(p["topics"], list) or not all(isinstance(t, str) for t in p["topics"]):
        raise ValueError(f"{where}: topics must be a list of strings")
    h = p["hints"]
    if not isinstance(h, list) or len(h) != 3 or not all(isinstance(x, str) and x.strip() for x in h):
        raise ValueError(f"{where}: hints must be exactly 3 non-empty strings")


def load_catalog(directory=None) -> list[dict]:
    """Merge every *.json in the directory into one list.

    Files are read in name order so the result is reproducible; on a duplicate
    slug the first one wins, so two files can overlap without double-listing.
    """
    out, seen = [], set()
    for path in sorted(pathlib.Path(directory or CATALOG_DIR).glob("*.json")):
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)
        if not isinstance(entries, list):
            raise ValueError(f"{path.name}: top level must be a list")
        for i, p in enumerate(entries):
            _validate(p, f"{path.name}[{i}]")
            if p["slug"] not in seen:
                seen.add(p["slug"])
                out.append(p)
    return out


@lru_cache(maxsize=1)
def _default() -> list[dict]:
    # Read the shipped catalog once per process; it does not change at runtime.
    return load_catalog()


def problem_url(slug: str) -> str:
    # A link the user opens themselves; we never fetch it.
    return f"https://leetcode.com/problems/{slug}/"


def problems_for(topic: str, done: set[str] = frozenset(), k: int = 3,
                 solved_in_topic: int = 0, catalog: list[dict] | None = None) -> list[dict]:
    """Up to k not-yet-done problems for a topic.

    Order is Easy -> Medium -> Hard for someone new to the topic. With 5+
    solves there, more Easy problems teach little, so Medium goes first
    (then Hard, Easy last). The 5 is a PROVISIONAL threshold, not measured.
    Within a difficulty, problems whose PRIMARY topic matches come before
    ones that merely carry the tag, then catalog order (the sort is stable).
    `catalog` exists so tests and callers can pass their own list.
    """
    order = ("Medium", "Hard", "Easy") if solved_in_topic >= 5 else DIFFICULTIES
    items = _default() if catalog is None else catalog
    hits = [p for p in items
            if (p["primary"] == topic or topic in p["topics"]) and p["slug"] not in done]
    hits.sort(key=lambda p: (order.index(p["difficulty"]), p["primary"] != topic))
    return hits[:k]


def get_hint(slug: str, level: int, catalog: list[dict] | None = None) -> str:
    """Hint 1, 2 or 3 for a problem. Levels are separate calls on purpose:
    the caller logs each reveal, which is what makes hint-dependence measurable."""
    if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= 3:
        raise ValueError(f"hint level must be 1, 2 or 3, got {level!r}")
    for p in (_default() if catalog is None else catalog):
        if p["slug"] == slug:
            return p["hints"][level - 1]
    raise KeyError(slug)
