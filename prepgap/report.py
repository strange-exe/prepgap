"""Coverage-gap scoring.

Why coverage and not failure rate: LeetCode's skills panel only counts
accepted problems, so 'weak' can only mean 'under-practised relative to the
goal'. priority = weight * gap, gap = 1 - min(1, solved / target).
The naive baseline this must be compared against is 'sort topics by solved'.
"""
from urllib.parse import quote


def gaps(solved: dict[str, int], goal: dict[str, tuple[int, int]]) -> list[dict]:
    rows = []
    for topic, (weight, target) in goal.items():
        n = solved.get(topic, 0)
        gap = 1 - min(1.0, n / target)
        rows.append({"topic": topic, "solved": n, "target": target, "weight": weight,
                     "gap": round(gap, 2), "priority": round(weight * gap, 2)})
    return sorted(rows, key=lambda r: (-r["priority"], r["topic"]))


def off_goal(solved: dict[str, int], goal) -> list[tuple[str, int]]:
    """Where effort went that the goal does not ask for."""
    return sorted(((t, n) for t, n in solved.items() if t not in goal), key=lambda x: -x[1])


def leetcode_topic_url(topic: str) -> str:
    # A plain link to LeetCode's own topic page: we copy none of their content.
    slug = topic.lower().replace("(", "").replace(")", "").replace(" ", "-")
    return f"https://leetcode.com/tag/{quote(slug)}/"
