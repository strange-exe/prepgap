"""Codeforces side of prepgap: practice suggestions and per-tag statistics.

Everything here uses the official public Codeforces API (no key needed):
https://codeforces.com/apiHelp . The functions are split on purpose into
"fetch" (network: _get, fetch_status, suggest) and "compute" (pure functions
over plain dicts: tag_stats, level, weak_tags, solved_keys, pick). The pure
ones are what the tests cover, so the tests never touch the network.
"""
import json
import math
import statistics
import threading
import time
import urllib.parse
import urllib.request

API = "https://codeforces.com/api/"

# LeetCode topic -> Codeforces tag. APPROXIMATE: the two sites tag differently
# and CF tags are coarser, so each entry is "the closest CF tag", not an
# equivalence. Known loose spots, so nobody reads more into them than is there:
#   - Breadth-First Search -> "graphs": CF has no BFS tag. It used to map to
#     "shortest paths", which is wrong: that tag is mostly Dijkstra/Floyd.
#     "graphs" is broader than BFS but does not claim something false.
#   - Hash Table -> "data structures": CF "hashing" means string/polynomial
#     hashing, a different skill from using a dict/set.
#   - Heap, Stack -> "data structures": no finer CF tag exists.
#   - Sliding Window -> "two pointers": CF files windows under two pointers.
#   - Backtracking -> "brute force": superset; many results are plain loops.
#   - Topological Sort -> "graphs": no dedicated CF tag.
# Topics with no reasonable CF tag (e.g. Linked List) are left out on purpose:
# suggest() returns [] for them rather than guessing.
TAG_MAP = {
    "Dynamic Programming": "dp", "Tree": "trees", "Binary Tree": "trees", "Graph": "graphs",
    "Depth-First Search": "dfs and similar", "Breadth-First Search": "graphs",
    "Binary Search": "binary search", "Greedy": "greedy", "Two Pointers": "two pointers",
    "Union Find": "dsu", "String": "strings", "Hash Table": "data structures",
    "Heap (Priority Queue)": "data structures", "Stack": "data structures",
    "Bit Manipulation": "bitmasks", "Sliding Window": "two pointers",
    "Backtracking": "brute force", "Topological Sort": "graphs",
}

# Verdicts that say nothing about whether the user could solve the problem:
# still being judged, did not compile, or thrown out by the judges. Counting
# them would make "first try" fail because of a missing semicolon. (Codeforces
# itself gives no penalty for compilation errors.)
_NOT_AN_ATTEMPT = {None, "TESTING", "COMPILATION_ERROR", "SKIPPED"}


# Codeforces asks for at most one API call every 2 seconds. The spacing lives
# HERE, around the single function that touches the network, and is shared by
# the whole process: a pause inside one web request (the earlier design) does
# nothing when two requests run at the same time.
MIN_INTERVAL = 2.0
_call_lock = threading.Lock()
_last_call = None  # time.monotonic() of the previous API call, None before the first


def _throttle(now=time.monotonic, sleep=time.sleep) -> None:
    """Wait until MIN_INTERVAL has passed since the previous call.

    The lock is held while sleeping on purpose: callers queue up one behind
    the other, so N threads produce N calls spaced MIN_INTERVAL apart.
    `now` and `sleep` are parameters so the test can use a fake clock.
    """
    global _last_call
    with _call_lock:
        if _last_call is not None:
            wait = MIN_INTERVAL - (now() - _last_call)
            if wait > 0:
                sleep(wait)
        _last_call = now()


def _get(method: str, **params):
    _throttle()
    url = API + method + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        body = json.load(r)
    if body.get("status") != "OK":
        raise RuntimeError(body.get("comment", "Codeforces API error"))
    return body["result"]


def fetch_status(handle: str) -> list[dict]:
    """All submissions of a user (public data, newest first). One request."""
    return _get("user.status", handle=handle)


def _key(problem: dict) -> str:
    """Stable id for a problem: "contestId/index", e.g. "1352/C".

    A few old problems (the acmsguru archive) have no contestId, only a
    problemsetName, so we fall back to that instead of crashing or merging
    them all under "None/...".
    LIMITATION: a problem shared by a Div.1 and a Div.2 round has two different
    contestIds and is counted twice. Rare enough to accept for now.
    """
    return f"{problem.get('contestId') or problem.get('problemsetName', '?')}/{problem.get('index', '?')}"


def _by_problem(submissions: list[dict]) -> dict[str, dict]:
    """Collapse submissions into one record per problem.

    Stats must count PROBLEMS, not submissions: ten wrong answers on one
    problem are one unsolved problem, not ten failures.
    """
    out: dict[str, dict] = {}
    # Sort oldest first ourselves (the API returns newest first) so that
    # "first submission" does not depend on the order we were given.
    for s in sorted(submissions, key=lambda s: (s.get("creationTimeSeconds", 0), s.get("id", 0))):
        verdict = s.get("verdict")
        if verdict in _NOT_AN_ATTEMPT:
            continue
        p = s.get("problem")
        if not isinstance(p, dict):
            continue  # malformed entry: skip it rather than crash the whole sync
        rec = out.get(_key(p))
        if rec is None:
            rec = out[_key(p)] = {"tags": p.get("tags", []), "rating": p.get("rating"),
                                  "solved": False, "first_try": verdict == "OK"}
        rec["solved"] = rec["solved"] or verdict == "OK"
    return out


def solved_keys(submissions: list[dict]) -> set[str]:
    """Keys ("contestId/index") of every problem with at least one accepted submission."""
    return {k for k, rec in _by_problem(submissions).items() if rec["solved"]}


def tag_stats(submissions: list[dict]) -> dict[str, dict]:
    """Per Codeforces tag: attempted / solved / first_try problem counts and solved ratings.

    A problem with several tags counts once under EACH tag, so the per-tag
    numbers overlap and must not be summed into a total. Problems without a
    rating (very new or special ones) still count as attempted/solved but are
    left out of the rating figures instead of being treated as rating 0.
    """
    stats: dict[str, dict] = {}
    ratings: dict[str, list[int]] = {}
    for rec in _by_problem(submissions).values():
        for tag in rec["tags"]:
            st = stats.setdefault(tag, {"attempted": 0, "solved": 0, "first_try": 0})
            st["attempted"] += 1
            if rec["solved"]:
                st["solved"] += 1
                st["first_try"] += rec["first_try"]
                if rec["rating"] is not None:
                    ratings.setdefault(tag, []).append(rec["rating"])
    for tag, st in stats.items():
        rs = ratings.get(tag)
        st["avg_solved_rating"] = sum(rs) / len(rs) if rs else None
        st["max_solved_rating"] = max(rs) if rs else None
    return stats


def level(submissions: list[dict]) -> int:
    """The user's working rating: median rating of the problems they solved.

    NOT the user's Codeforces rating (that comes from contest results). It
    describes the problems the user CHOSE to solve, so it is biased by that
    choice: someone who only practises 800s gets 800 whatever their skill.
    Any UI must label it as "median rating of solved problems".

    Median rather than max or mean because one lucky hard solve (or a pile of
    800s) should not move the estimate much. Rounded to 100 because CF ratings
    come in steps of 100. With nothing to go on we return 800, the lowest CF
    rating, so a newcomer is offered the easiest problems.
    """
    rs = [rec["rating"] for rec in _by_problem(submissions).values()
          if rec["solved"] and rec["rating"] is not None]
    if not rs:
        return 800
    # int(x + 0.5) instead of round(): Python's round() uses banker's rounding
    # (round(8.5) == 8), which would make 850 -> 800 but 950 -> 1000.
    return int(statistics.median(rs) / 100 + 0.5) * 100


def weak_tags(stats: dict[str, dict], min_attempted: int = 3) -> list[dict]:
    """Tags ranked weakest first by raw solve rate = solved / attempted.

    THIS IS THE BASELINE, and it is confounded by difficulty: a user who only
    attempts 800-rated greedy problems but 1600-rated dp problems will show dp
    as "weak" even if they are equally good at both. Unsolved problems the user
    never submitted to are also invisible. Any smarter ranking (e.g. comparing
    against the user's level()) has to beat this one to be worth its complexity;
    avg_solved_rating in tag_stats() is there so a reader can check for the
    confound by eye.

    min_attempted drops tags with too few problems: 0 of 1 solved is a 0% solve
    rate but is not evidence of anything. Even at the default of 3 the ranking
    is dominated by small samples (0 of 3 outranks 40 of 110), so this function
    is kept as the baseline only; what the app shows comes from rank_weak().
    """
    rows = [{"tag": tag, "attempted": st["attempted"], "solved": st["solved"],
             "solve_rate": st["solved"] / st["attempted"]}
            for tag, st in stats.items() if st["attempted"] >= max(min_attempted, 1)]
    # Ties: more attempts first (more evidence behind the same rate), then by
    # name so the order is deterministic.
    rows.sort(key=lambda r: (r["solve_rate"], -r["attempted"], r["tag"]))
    return rows


# PROVISIONAL display settings for rank_weak, hand-picked.
RANK_MIN_ATTEMPTED = 8   # below this a tag is not shown as "weak" at all
_Z = 1.96                # 95% two-sided normal quantile used by the Wilson interval


def wilson_upper(solved: int, attempted: int, z: float = _Z) -> float:
    """Upper end of the Wilson score interval for solved/attempted.

    Read it as "the solve rate is plausibly no higher than this". With few
    attempts the interval is wide, so the bound stays high: 0 of 3 gives 0.56,
    while 40 of 110 gives 0.46. That is the point: little evidence of weakness
    must not outrank a lot of evidence.
    """
    if attempted <= 0:
        return 1.0
    p = solved / attempted
    centre = p + z * z / (2 * attempted)
    spread = z * math.sqrt(p * (1 - p) / attempted + z * z / (4 * attempted * attempted))
    return min(1.0, (centre + spread) / (1 + z * z / attempted))


def rank_weak(stats: dict[str, dict], min_attempted: int = RANK_MIN_ATTEMPTED) -> list[dict]:
    """Weak tags for DISPLAY: weak_tags() rows re-ranked to respect sample size.

    weak_tags() stays the documented baseline (raw rate). Raw rate alone
    mostly surfaces the tags with the fewest attempts: 0 of 3 always "beats"
    40 of 110. So here we
      - rank by wilson_upper (ascending) instead of the raw rate,
      - require more attempts before a tag is shown (min_attempted),
      - drop tags the user solved 100% of: a perfect record is not a weakness,
      - drop Codeforces bookkeeping tags such as "*special", which describe
        the problem's origin, not a skill.
    Still confounded by difficulty exactly like the baseline, and still
    UNVALIDATED: nobody has checked that this ranking predicts anything.
    Each row is a weak_tags() row plus "rate_upper".
    """
    rows = [dict(r, rate_upper=wilson_upper(r["solved"], r["attempted"]))
            for r in weak_tags(stats, min_attempted)
            if r["solve_rate"] < 1.0 and not r["tag"].startswith("*")]
    rows.sort(key=lambda r: (r["rate_upper"], -r["attempted"], r["tag"]))
    return rows


def pick(result: dict, lo: int, hi: int, k: int, exclude: set[str] = frozenset()) -> list[dict]:
    """Most-solved problems in a rating band: popular problems are the gentlest entry.

    exclude holds "contestId/index" keys (see solved_keys) so we never suggest
    something the user has already solved. Unrated problems are skipped: we
    cannot tell whether they fit the band.
    """
    solved = {(s["contestId"], s["index"]): s["solvedCount"] for s in result["problemStatistics"]}
    ps = [p for p in result["problems"]
          if lo <= p.get("rating", 0) <= hi and _key(p) not in exclude]
    ps.sort(key=lambda p: -solved.get((p["contestId"], p["index"]), 0))
    return [{"name": p["name"], "rating": p["rating"],
             "url": f"https://codeforces.com/problemset/problem/{p['contestId']}/{p['index']}"}
            for p in ps[:k]]


def suggest_tag(tag: str, lo=800, hi=1200, k=3, exclude: set[str] = frozenset()) -> list[dict]:
    """Up to k problems for a CODEFORCES tag (used for the user's weak CF tags). One request."""
    return pick(_get("problemset.problems", tags=tag), lo, hi, k, exclude)


def suggest(topic: str, lo=800, hi=1200, k=3, exclude: set[str] = frozenset()) -> list[dict]:
    """Up to k CF problems for a LeetCode topic name; [] if the topic has no CF tag."""
    tag = TAG_MAP.get(topic)
    return suggest_tag(tag, lo, hi, k, exclude) if tag else []
