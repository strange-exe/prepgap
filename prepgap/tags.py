"""LeetCode topic tags: the names and slugs prepgap knows.

A tag has a NAME (the label of the Skills panel, "Heap (Priority Queue)")
and a SLUG (what LeetCode's addresses and filters use, "heap-priority-queue").

Where the list comes from:
  - data/leetcode_tags.json is the SEED shipped with the code. It is not a
    copy of LeetCode's list: it holds the topic names prepgap already uses
    (the goal presets in goals.py and the catalogue's topics), each with the
    slug that report.topic_slug derives from the name. A test rebuilds it
    from those sources, so it cannot drift or gain an invented entry.
  - When LeetCode has answered the tag query, the server's cached copy of
    that answer (lccache.py, renewed about once a week) is used instead.

What the list is for: resolving what a person typed to one tag (for the
problems of a topic and the "All on LeetCode" link), and recognising a topic
name in the goal form that the presets do not have. It changes no weight and
no target.

This module never contacts LeetCode.
"""
import json
import pathlib
import re

from .goals import canonical
from .importer import label

SEED_FILE = pathlib.Path(__file__).parent.parent / "data" / "leetcode_tags.json"
MAX_TAGS = 200
MAX_NAME = 60
_SLUG = re.compile(r"[a-z0-9-]{1,60}")


def clean(tags) -> list[dict]:
    """[{"name", "slug"}] with everything that is not a tag left out: the
    list may come from a file or from the cache table, and is checked again
    here before a slug from it is used to build a link or a request."""
    out, seen = [], set()
    for tag in tags if isinstance(tags, list) else []:
        if not isinstance(tag, dict):
            continue
        name, slug = tag.get("name"), tag.get("slug")
        if (isinstance(name, str) and 0 < len(name) <= MAX_NAME and isinstance(slug, str)
                and _SLUG.fullmatch(slug) and slug not in seen and len(out) < MAX_TAGS):
            seen.add(slug)
            out.append({"name": name, "slug": slug})
    return out


def load_seed(path=None) -> list[dict]:
    """The shipped list. A missing or broken file is an empty list: every
    caller then falls back to deriving a slug from the name, as before."""
    try:
        with open(path or SEED_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return clean(data.get("tags") if isinstance(data, dict) else None)


class TagList:
    """A list of tags that can be asked "which tag is this text?"."""

    def __init__(self, tags: list[dict], from_leetcode: bool = False):
        self.tags = clean(tags)
        self.from_leetcode = from_leetcode       # False: the shipped seed
        # Both spellings find the tag: LeetCode's name and prepgap's label for it.
        self._by_name = {**{label(t["name"]).lower(): t for t in self.tags},
                         **{t["name"].lower(): t for t in self.tags}}
        self._by_slug = {t["slug"]: t for t in self.tags}

    def resolve(self, text) -> dict | None:
        """The tag a typed name, short name ("dp") or slug means, or None.
        Case and extra spaces are forgiven; nothing is guessed."""
        if not isinstance(text, str) or len(text) > MAX_NAME:
            return None
        typed = " ".join(text.split())
        return (self._by_name.get(canonical(typed).lower()) or self._by_name.get(typed.lower())
                or self._by_slug.get(typed.lower()))

    def name(self, text) -> str | None:
        """LeetCode's spelling of a typed NAME, or None. A slug is not a name."""
        if not isinstance(text, str):
            return None
        tag = self._by_name.get(" ".join(text.split()).lower())
        return label(tag["name"]) if tag else None

    def names(self) -> list[str]:
        return sorted(label(t["name"]) for t in self.tags)
