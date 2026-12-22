"""Progress over time: the saved Skills-panel pastes, re-scored as a timeline.

The question this answers is "am I closing the gap?". Every paste the user
saved is scored with report.gaps, the same function as the report, against the
goal as it is TODAY. The goal a paste was saved under is not stored, and
re-scoring keeps one yardstick: changing the role, the weeks or a target moves
every point, so a goal edit never looks like practice.

Pure: no database and no HTTP. The store hands in the snapshots, web.py the goal.

What the numbers are, and are not:
- Counts are TAG-COUNTS from the paste. One problem counts toward several
  topics, so a change of 30 is not 30 problems.
- A goal topic missing from a paste is counted as 0 (LeetCode hides topics
  behind "Show more"). A point says how many were missing, and `comparable`
  says whether the first and last point missed the same ones; when they did not,
  part of the change is a fuller or shorter paste, not solving.
- A day is the UTC day of the timestamp. A paste late in the evening east or
  west of UTC can land on the neighbouring day.
- No forecast: the profile stores weeks but no start date, so there is no
  deadline to draw a pace against.
"""
from datetime import date

from .report import gaps

Goal = dict[str, tuple[int, int]]

MAX_POINTS = 90   # PROVISIONAL: days with a paste that are returned (the newest ones)
MAX_MOVED = 30    # PROVISIONAL: goal topics whose count changed that are listed


def _point(day: str, snap: dict, pastes: int, goal: Goal) -> dict:
    solved = snap["solved"]
    rows = gaps(solved, goal)
    split = snap.get("difficulty")
    return {
        "day": day, "ts": snap["ts"], "pastes": pastes,
        # Integers only. min() on the integers, like report.gaps: an old row
        # with an absurd count must not overflow a float. The page turns
        # covered / target_total into a percentage that never rounds up to 100.
        "covered": sum(min(r["solved"], r["target"]) for r in rows),
        "topics_met": sum(1 for r in rows if r["solved"] >= r["target"]),
        "topics_zero": sum(1 for r in rows if r["solved"] == 0),
        "missing_goal_topics": sum(1 for r in rows if not r["in_paste"]),
        "tag_counts": sum(solved.values()),
        # Only when a difficulty split was stored with the paste. save_skills
        # carries the last split forward when the boxes are left empty, so this
        # can be older than the paste: a secondary figure, not the trend.
        "problems": sum(split.get(k, 0) for k in ("Easy", "Medium", "Hard")) if split else None,
    }


def _days_between(first: str, last: str) -> int | None:
    try:
        return (date.fromisoformat(last) - date.fromisoformat(first)).days
    except ValueError:   # a timestamp that is not an ISO date: say nothing rather than guess
        return None


def timeline(snapshots: list[dict], goal: Goal) -> dict:
    """snapshots: Store.skills_history, oldest first, each {"ts", "solved", "difficulty"}.

    Returns one point per UTC day that has a paste, oldest first, the change
    between the first and last returned point, and the goal topics that moved.
    """
    # Several pastes on one day: the last one stands for the day. A paste with
    # a typo that is corrected five minutes later is then not drawn as a dip.
    last_of: dict[str, dict] = {}
    count: dict[str, int] = {}
    for snap in snapshots:            # oldest first, so a later paste replaces an earlier one
        day = snap["ts"][:10]
        last_of[day] = snap
        count[day] = count.get(day, 0) + 1
    days = sorted(last_of)            # ISO days sort as dates
    truncated = len(days) > MAX_POINTS
    days = days[-MAX_POINTS:]

    points = [_point(d, last_of[d], count[d], goal) for d in days]
    out = {
        "points": points,
        "goal_topics": len(goal),
        "target_total": sum(target for _, target in goal.values()),
        "change": None, "topics": [], "topics_more": 0,
        "snapshots": len(snapshots), "days": len(points), "truncated": truncated,
        "max_points": MAX_POINTS,
        # Every point is scored against the goal as it is now; see the module docstring.
        "scored_against": "current-goal",
    }
    if len(points) < 2:
        return out

    first, last = last_of[days[0]]["solved"], last_of[days[-1]]["solved"]
    moved, closing, past_target = [], 0, 0
    for topic, (weight, target) in goal.items():
        a, b = first.get(topic, 0), last.get(topic, 0)
        closed = min(b, target) - min(a, target)
        closing += closed
        past_target += (b - a) - closed
        if a != b:
            moved.append({"topic": topic, "weight": weight, "target": target, "first": a, "last": b,
                          "delta": b - a, "closed": closed,
                          "in_first_paste": topic in first, "in_last_paste": topic in last,
                          "counts": [last_of[d]["solved"].get(topic, 0) for d in days]})
    moved.sort(key=lambda m: (-m["closed"], -m["delta"], m["topic"]))
    outside = sum(n for t, n in last.items() if t not in goal) - sum(n for t, n in first.items() if t not in goal)
    out["change"] = {
        "from": days[0], "to": days[-1], "days": _days_between(days[0], days[-1]),
        "covered": points[-1]["covered"] - points[0]["covered"],
        "tag_counts": points[-1]["tag_counts"] - points[0]["tag_counts"],
        # The three parts add up to tag_counts: what closed the gap, what went
        # to goal topics beyond their target, and what went outside the goal.
        "closing": closing, "past_target": past_target, "off_goal": outside,
        # False when the two pastes did not hide the same goal topics: part of
        # the change may then be a fuller (or shorter) paste, not solving.
        "comparable": {t for t in goal if t not in first} == {t for t in goal if t not in last},
    }
    out["topics"] = moved[:MAX_MOVED]
    out["topics_more"] = max(0, len(moved) - MAX_MOVED)
    return out
