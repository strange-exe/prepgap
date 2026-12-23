"""Coverage-gap scoring.

Why coverage and not failure rate: LeetCode's skills panel only counts
accepted problems, so 'weak' can only mean 'under-practised relative to the
goal'. priority = weight * gap, gap = 1 - min(1, solved / target).
The naive baseline this must be compared against is 'sort topics by solved'.
"""
from urllib.parse import quote


def gaps(solved: dict[str, int], goal: dict[str, tuple[int, int]]) -> list[dict]:
    """One row per goal topic, largest priority first.

    `in_paste` records whether the topic appeared in the user's paste at all.
    A missing topic is COUNTED as 0, but it was not MEASURED as 0: the Skills
    panel hides topics behind "Show more". The flag lets every caller say
    "not in your paste" instead of asserting "0 solved".

    LIMITATION: rows are scored independently although topics overlap (one
    binary-tree problem counts toward Tree, Binary Tree and DFS or BFS). See
    practice_topics for the provisional mitigation.
    """
    rows = []
    for topic, (weight, target) in goal.items():
        if target < 1:  # goals.validate_goal catches this for files; guard for direct callers
            raise ValueError(f"goal topic {topic!r}: target must be at least 1, got {target}")
        n = solved.get(topic, 0)
        # min() on the INTEGERS first. `n / target` overflows a float once n
        # has a few hundred digits, and one such stored count made the whole
        # report answer 500. The importer now bounds counts; this keeps rows
        # that were saved before that from breaking the report.
        gap = 1 - min(n, target) / target
        rows.append({"topic": topic, "solved": n, "target": target, "weight": weight,
                     "gap": round(gap, 2), "priority": round(weight * gap, 2),
                     "in_paste": topic in solved})
    return sorted(rows, key=lambda r: (-r["priority"], r["topic"]))


# PROVISIONAL, HAND-CHOSEN grouping, not derived from data. On LeetCode nearly
# every binary-tree problem carries Tree + Binary Tree + DFS or BFS, so these
# four rows mostly measure one area. Without grouping, one under-practised area
# took four of the six practice slots and pushed out different weak topics.
# Graph is left out: graph problems are a distinct body of practice.
OVERLAP_GROUPS = [
    {"Tree", "Binary Tree", "Depth-First Search", "Breadth-First Search"},
]


def practice_topics(rows: list[dict], n: int) -> list[dict]:
    """Pick up to n topics to practise from ranked gap rows.

    Two rules on top of the ranking:
    - a topic whose target is already met (priority 0) is not a gap, so it is
      never listed;
    - from each OVERLAP_GROUPS set only the highest-ranked topic is listed.
      The others are returned in its `also` list so the page can say that the
      same problems count toward them too.
    Returns [{"row": gap_row, "also": [topic, ...]}].
    """
    out: list[dict] = []
    taken: dict[int, dict] = {}   # index of group -> the entry that represents it
    for r in rows:
        if r["priority"] <= 0:
            continue
        group = next((i for i, g in enumerate(OVERLAP_GROUPS) if r["topic"] in g), None)
        if group is not None and group in taken:
            taken[group]["also"].append(r["topic"])
            continue
        if len(out) >= n:
            continue  # keep scanning only to fill `also` lists of entries already chosen
        entry = {"row": r, "also": []}
        out.append(entry)
        if group is not None:
            taken[group] = entry
    return out


def off_goal(solved: dict[str, int], goal) -> list[tuple[str, int]]:
    """Where effort went that the goal does not ask for."""
    return sorted(((t, n) for t, n in solved.items() if t not in goal), key=lambda x: -x[1])


def topic_slug(topic: str) -> str:
    """The slug LeetCode's tag pages use for a Skills-panel label, DERIVED
    from the label ("Heap (Priority Queue)" -> "heap-priority-queue"). A
    guess that holds for the labels prepgap ships; tags.py prefers the slug
    LeetCode itself listed when the server has one."""
    return topic.lower().replace("(", "").replace(")", "").replace(" ", "-")


def leetcode_topic_url(topic: str, slug: str | None = None) -> str:
    # A plain link to LeetCode's own topic page: we copy none of their content.
    # `slug` is a tag slug the caller looked up (tags.py); without one it is derived.
    return f"https://leetcode.com/tag/{quote(slug or topic_slug(topic))}/"
