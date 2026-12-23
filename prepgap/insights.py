"""Rule-based insights: plain statements, each carrying the numbers behind it.

Why rules and not a model: with one user's data (a few dozen counts) there is
nothing to train on, and a rule can be read, checked and argued with.

Every threshold below is PROVISIONAL: a hand-picked starting point, not a
value fitted to interview outcomes. Each insight returns its `evidence` so
the reader can disagree with the threshold while still trusting the numbers.

Known limits of the input, which the texts state where relevant:
- LeetCode's skills panel counts accepted problems only, so nothing here
  measures failure rate. "Weak" can only mean "under-practised".
- A problem carries several tags, so tag counts overlap and their sum is
  larger than the number of problems solved.
- Hint data exists only for problems tracked inside this app.

This module takes plain dicts/lists and imports nothing from the rest of the
package, so it can be tested without a database, catalog files or network.
"""

Goal = dict[str, tuple[int, int]]  # topic -> (weight 1-5, target solves)

# PROVISIONAL thresholds (see module docstring).
CORE_WEIGHT = 4            # weight at or above which a topic counts as "core"
MAX_WEIGHT = 5             # the top of the weight scale (goals.py), for the wording only
MIN_HARDER_SHARE = 0.5     # Medium+Hard share of solved below this is flagged
DIFFICULTY_MIN_TOTAL = 20  # fewer solved problems than this: a difficulty share is noise
OFF_GOAL_MEDIUM = 0.4      # off-goal share at or above this is "medium", else "info"
OFF_GOAL_MIN_TOTAL = 20    # fewer tag-counts than this: an off-goal share is noise
HINT_MIN_SOLVED = 3        # fewer solved than this in a topic: say nothing
HINT_MIN_FOR_SHARE = 8     # below this, give the count only: no percentage, no "medium"
HINT_LEVEL = 2             # level 1 is a nudge; 2+ gives away part of the approach
HINT_SHARE_MEDIUM = 0.5
THIN_DATA_TOTAL = 30       # below this many goal-topic tag counts, conclusions are weak

_ORDER = {"high": 0, "medium": 1, "info": 2}
# Insights that are a share of a small count. When thin-data fires they are
# capped at "info": a caveat that says "weak evidence" must not be followed by
# amber findings built on that same weak evidence.
_SHARE_KINDS = {"difficulty-mix", "off-goal-effort", "hint-dependence"}


def _pct(x: float) -> str:
    return f"{round(100 * x)}%"


def _zero_core(solved: dict, goal: Goal, imported: bool = False) -> list[dict]:
    # Two different situations that both score as 0, kept apart in `evidence`:
    #   missing       - the topic is not in the paste at all. The Skills panel
    #                   hides topics behind "Show more", so this is missing
    #                   input, not a measured zero.
    #                   After an import by username (`imported`) the topic was
    #                   left out of LeetCode's answer instead: there is no
    #                   "Show more" to press, so the sentence does not say so.
    #   explicit_zero - the paste itself says "x0".
    core = sorted(t for t, (w, _) in goal.items() if w >= CORE_WEIGHT)
    missing = [t for t in core if t not in solved]
    explicit = [t for t in core if t in solved and solved[t] == 0]
    if not missing and not explicit:
        return []
    parts = []
    # "with weight 4 or 5": the weights themselves, not an operator.
    weights = [str(w) for w in range(CORE_WEIGHT, MAX_WEIGHT + 1)]
    core_words = "with weight " + (", ".join(weights[:-1]) + " or " + weights[-1] if len(weights) > 1 else weights[0])
    if missing and imported:
        parts.append(f"1 goal topic {core_words} is not listed by LeetCode for that username, so it is counted as 0: "
                     f"{missing[0]}." if len(missing) == 1
                     else f"{len(missing)} goal topics {core_words} are not listed by LeetCode for that username, "
                          f"so they are counted as 0: {', '.join(missing)}.")
    elif missing:
        parts.append((f"1 goal topic {core_words} is not in your paste, so it is counted as 0: "
                      f"{missing[0]}. If you have solved problems in it, " if len(missing) == 1
                      else f"{len(missing)} goal topics {core_words} are not in your paste, so they are counted as 0: "
                           f"{', '.join(missing)}. If you have solved any of them, ")
                     + "expand \u201cShow more\u201d in the Skills panel and paste again.")
    if explicit:
        parts.append((f"1 goal topic {core_words} is listed with 0 solved: " if len(explicit) == 1
                      else f"{len(explicit)} goal topics {core_words} are listed with 0 solved: ")
                     + f"{', '.join(explicit)}.")
    return [{"kind": "zero-core", "severity": "high", "text": " ".join(parts),
             "evidence": {"topics": missing + explicit, "missing": missing,
                          "explicit_zero": explicit, "min_weight": CORE_WEIGHT}}]


def _difficulty_mix(difficulty: dict | None) -> list[dict]:
    if not difficulty:
        return []  # user did not paste the difficulty split: say nothing rather than guess
    e, m, h = (int(difficulty.get(k, 0)) for k in ("Easy", "Medium", "Hard"))
    total = e + m + h
    if total < DIFFICULTY_MIN_TOTAL:
        return []  # "0 of 1 solved is 0%" is arithmetic, not a finding
    share = (m + h) / total
    if share >= MIN_HARDER_SHARE:
        return []
    return [{"kind": "difficulty-mix", "severity": "medium",
             "text": f"Medium and Hard are {m + h} of {total} solved ({_pct(share)}): "
                     f"Easy {e}, Medium {m}, Hard {h}. This is flagged because the share is under "
                     f"{_pct(MIN_HARDER_SHARE)}, a cut-off that is our estimate.",
             "evidence": {"easy": e, "medium": m, "hard": h, "total": total,
                          "medium_hard_share": round(share, 3), "threshold": MIN_HARDER_SHARE}}]


def _off_goal(solved: dict, goal: Goal) -> list[dict]:
    total = sum(solved.values())
    off = {t: n for t, n in solved.items() if t not in goal and n > 0}
    off_total = sum(off.values())
    if total < OFF_GOAL_MIN_TOTAL or off_total == 0:
        return []  # too few tag-counts for a share to mean anything
    share = off_total / total
    top = sorted(off.items(), key=lambda x: (-x[1], x[0]))[:3]
    return [{"kind": "off-goal-effort",
             "severity": "medium" if share >= OFF_GOAL_MEDIUM else "info",
             "text": f"{off_total} of your {total} topic counts ({_pct(share)}) are in topics outside this goal. "
                     f"The largest: {', '.join(f'{t} ({n})' for t, n in top)}. "
                     "One problem counts for several topics, so this is a share of topic counts, not of problems.",
             "evidence": {"off_goal_tag_counts": off_total, "total_tag_counts": total,
                          "share": round(share, 3), "top": top}}]


def _hint_dependence(progress: dict, catalog: list[dict]) -> list[dict]:
    # Group by `primary` only (not every tag) so each solved problem is counted
    # once; otherwise one hinted problem would inflate several topics.
    per: dict[str, list[int]] = {}  # topic -> [solved, solved with hint >= HINT_LEVEL]
    for p in catalog:
        row = progress.get(p["slug"])
        if not row or row.get("status") != "solved":
            continue
        counts = per.setdefault(p["primary"], [0, 0])
        counts[0] += 1
        counts[1] += row.get("max_hint", 0) >= HINT_LEVEL
    out = []
    for topic, (n, hinted) in sorted(per.items()):
        if n < HINT_MIN_SOLVED:
            continue
        share = hinted / n
        enough = n >= HINT_MIN_FOR_SHARE
        # Below HINT_MIN_FOR_SHARE the count is reported as a plain fact:
        # "2 of 3" is true, "67%" would dress it up as a rate.
        counted = (f"{hinted} of {n} problems you marked Solved here" if n != 1
                   else f"{hinted} of 1 problem you marked Solved here") + (f" ({_pct(share)})" if enough else "")
        opened = " or ".join(str(level) for level in range(HINT_LEVEL, 4))   # "2 or 3"
        out.append({"kind": "hint-dependence",
                    "severity": "medium" if enough and share >= HINT_SHARE_MEDIUM else "info",
                    "text": f"{topic}: {counted} had hint {opened} opened. "
                            "This covers only problems you marked in prepgap; nothing here is "
                            "checked against LeetCode."
                            + ("" if enough else f" Fewer than {HINT_MIN_FOR_SHARE} problems, so no percentage is shown."),
                    "evidence": {"topic": topic, "solved": n, "hinted": hinted,
                                 "share": round(share, 3), "hint_level": HINT_LEVEL,
                                 "enough_for_share": enough}})
    return out


def _thin_data(solved: dict, goal: Goal) -> list[dict]:
    total = sum(solved.get(t, 0) for t in goal)
    if total >= THIN_DATA_TOTAL:
        return []
    return [{"kind": "thin-data", "severity": "info",
             "text": f"Your goal topics have {total} solved in total, fewer than {THIN_DATA_TOTAL} "
                     "(a cut-off that is our estimate). With this little to go on, treat the "
                     "rankings and percentages here as rough.",
             "evidence": {"goal_topic_tag_counts": total, "threshold": THIN_DATA_TOTAL}}]


def insights(solved: dict[str, int], goal: Goal, difficulty: dict | None,
             progress: dict[str, dict], catalog: list[dict], imported: bool = False) -> list[dict]:
    """Return insights: the thin-data caveat first (if it fires), then
    high -> medium -> info.

    The caveat goes FIRST regardless of its "info" severity, because it
    weakens everything after it; a reader must meet it before the findings,
    not below them. When it fires, the share-based findings are also capped
    at "info" (see _SHARE_KINDS).

    `imported` says the counts came from an import by LeetCode username, not
    from a paste: only the wording about topics that are absent changes.
    """
    thin = _thin_data(solved, goal)
    found = (_zero_core(solved, goal, imported) + _difficulty_mix(difficulty)
             + _off_goal(solved, goal) + _hint_dependence(progress, catalog))
    if thin:
        for i in found:
            if i["kind"] in _SHARE_KINDS and i["severity"] == "medium":
                i["severity"] = "info"
                i["evidence"]["capped_by_thin_data"] = True
    return thin + sorted(found, key=lambda i: _ORDER[i["severity"]])
