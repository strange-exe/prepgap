"""Goals: what the user is preparing for -> {topic: (weight, target_solves)}.

PROVISIONAL. Every preset below is a hand-written starting point, NOT a
measured interview frequency for any role or company. We have no sourced
data on what companies ask, so we do not pretend to: the presets differ only
in rough emphasis, and company-specific emphasis comes solely from topics the
USER types in (see build_goal). Users can also replace a preset entirely with
their own JSON (--goal-file).

weight: importance 1-5.  target: solves at which we stop calling it a gap.
"""
import difflib
import json
from dataclasses import asdict, dataclass, field

Goal = dict[str, tuple[int, int]]  # topic -> (weight 1-5, target solves)

# Topic names match LeetCode's Skills-panel labels exactly, because
# report.gaps looks solved counts up by that label.
PRESETS: dict[str, Goal] = {
    "sde-general": {
        "Array": (5, 40), "String": (4, 30), "Hash Table": (5, 30),
        "Two Pointers": (4, 15), "Sliding Window": (4, 12), "Binary Search": (4, 15),
        "Linked List": (3, 12), "Stack": (3, 12), "Heap (Priority Queue)": (4, 10),
        "Tree": (5, 25), "Binary Tree": (5, 20), "Depth-First Search": (5, 20),
        "Breadth-First Search": (5, 15), "Graph": (5, 15), "Dynamic Programming": (5, 30),
        "Backtracking": (3, 10), "Greedy": (3, 15), "Trie": (2, 5),
        "Union Find": (2, 5), "Topological Sort": (2, 4), "Bit Manipulation": (1, 8),
    },
    # PROVISIONAL guess: backend rounds lean on core structures plus
    # design-flavoured questions (caches, queues) and some SQL.
    "backend": {
        "Array": (5, 35), "String": (4, 25), "Hash Table": (5, 30),
        "Two Pointers": (3, 12), "Sliding Window": (3, 10), "Binary Search": (4, 12),
        "Linked List": (4, 12), "Stack": (4, 12), "Queue": (3, 6),
        "Heap (Priority Queue)": (4, 10), "Design": (4, 8), "Database": (3, 10),
        "Tree": (4, 18), "Binary Tree": (4, 15), "Depth-First Search": (4, 15),
        "Breadth-First Search": (4, 12), "Graph": (4, 12), "Dynamic Programming": (3, 15),
        "Greedy": (3, 10), "Trie": (2, 4), "Union Find": (2, 4),
    },
    # PROVISIONAL guess: SQL and everyday data handling first; graph and DP
    # kept light rather than dropped, so they still show up low in the report.
    "data-analyst": {
        "Database": (5, 30), "Array": (5, 45), "String": (5, 35), "Hash Table": (5, 35),
        "Sorting": (4, 15), "Math": (3, 15), "Two Pointers": (3, 10),
        "Sliding Window": (2, 6), "Binary Search": (3, 8), "Stack": (2, 6),
        "Heap (Priority Queue)": (2, 5), "Tree": (2, 8),
        "Graph": (1, 4), "Dynamic Programming": (1, 6),
    },
    # PROVISIONAL guess: contest-style breadth, with maths and the heavier
    # algorithmic topics that general interview prep can skip.
    "competitive": {
        "Array": (4, 40), "String": (4, 25), "Math": (5, 30), "Greedy": (5, 30),
        "Dynamic Programming": (5, 45), "Graph": (5, 25), "Depth-First Search": (4, 20),
        "Breadth-First Search": (4, 15), "Binary Search": (5, 20), "Two Pointers": (4, 15),
        "Sorting": (4, 15), "Prefix Sum": (4, 12), "Bit Manipulation": (4, 12),
        "Number Theory": (4, 10), "Combinatorics": (3, 8), "Union Find": (4, 10),
        "Shortest Path": (4, 8), "Segment Tree": (3, 6), "Tree": (4, 15),
        "Heap (Priority Queue)": (3, 10), "Trie": (2, 5),
    },
}

# Lower-case -> canonical label, so "dynamic programming" typed by a user
# lands on the same key the Skills panel uses instead of creating a twin.
_CANON = {t.lower(): t for g in PRESETS.values() for t in g}

# Short names people actually type. Without these, "DP" under a company became
# a second goal topic next to "Dynamic Programming" that no pasted label could
# ever match, so it sat at a permanent 100% gap. Hand-written and incomplete on
# purpose: only spellings whose meaning is not in doubt.
ALIASES = {
    "dp": "Dynamic Programming", "heap": "Heap (Priority Queue)",
    "priority queue": "Heap (Priority Queue)", "heaps": "Heap (Priority Queue)",
    "bfs": "Breadth-First Search", "breadth first search": "Breadth-First Search",
    "dfs": "Depth-First Search", "depth first search": "Depth-First Search",
    "dsu": "Union Find", "union-find": "Union Find", "disjoint set": "Union Find",
    "disjoint set union": "Union Find",
    "hashmap": "Hash Table", "hash map": "Hash Table", "hashing": "Hash Table",
    "hash tables": "Hash Table", "hashtable": "Hash Table", "dictionary": "Hash Table",
    "arrays": "Array", "strings": "String", "graphs": "Graph", "graph theory": "Graph", "trees": "Tree",
    "tries": "Trie", "stacks": "Stack", "queues": "Queue", "linked lists": "Linked List",
    "linkedlist": "Linked List", "two pointer": "Two Pointers", "binary trees": "Binary Tree",
    "toposort": "Topological Sort", "topo sort": "Topological Sort",
    "bit manipulation": "Bit Manipulation", "bits": "Bit Manipulation", "bitmask": "Bit Manipulation",
    "sql": "Database", "prefix sums": "Prefix Sum", "sort": "Sorting",
    "maths": "Math", "system design": "Design", "dijkstra": "Shortest Path",
    "shortest paths": "Shortest Path",
}
_CANON.update({k: v for k, v in ALIASES.items() if k not in _CANON})


def known_topics() -> list[str]:
    """Every topic label a preset uses (these are LeetCode Skills-panel labels)."""
    return sorted(set(_CANON.values()))


def canonical(topic: str) -> str:
    """Map what a user typed to a known label; unknown text is kept as typed.

    Kept as typed (not rejected) because LeetCode has more labels than our
    presets list, e.g. "Monotonic Stack". The web layer tells the user when a
    topic is not one we know, since a typo would otherwise sit at 0 forever.
    """
    t = " ".join(topic.split())
    return _CANON.get(t.lower(), t)


def is_known(topic: str) -> bool:
    return canonical(topic) in _CANON.values()


SUGGEST_CUTOFF = 0.75   # PROVISIONAL: how alike two spellings must be (difflib ratio) to be offered


def suggest(topic: str) -> str | None:
    """The known label an unknown spelling most likely meant ("Grph" -> "Graph"),
    or None when nothing is close. Only ever an offer: the page asks, the user
    decides. Compared against labels and short names alike, lower-cased."""
    t = " ".join(topic.split()).lower()
    if not t or t in _CANON:
        return None
    close = difflib.get_close_matches(t, list(_CANON), n=1, cutoff=SUGGEST_CUTOFF)
    return _CANON[close[0]] if close else None


NEW_TOPIC = (3, 8)   # PROVISIONAL default for a user-listed topic the preset lacks
MIN_TARGET = 3       # below this a scaled estimate stops meaning anything
# A target the user typed in for one topic (Profile.targets). PROVISIONAL
# bounds: 1 is the least report.gaps can divide by, 500 is a guess at "more
# than anyone means"; the cap on how many are stored only bounds the row.
TARGET_MIN, TARGET_MAX = 1, 500
MAX_TARGET_OVERRIDES = 100


@dataclass
class Profile:
    """What one user told us about their aim. Nothing here is inferred."""
    role: str = "sde-general"
    weeks: int = 12
    # company name -> topics THE USER typed in for it. We never fill this in
    # ourselves: we hold no trustworthy data on what any company asks.
    companies: dict[str, list[str]] = field(default_factory=dict)
    # canonical topic label -> the target THE USER set for it, replacing our
    # estimate. Only topics of this profile's goal are ever stored (web.py).
    targets: dict[str, int] = field(default_factory=dict)


def _timeline_factor(weeks: int) -> float:
    # A short runway cannot reach full targets; shrinking them keeps the gap
    # numbers meaningful (not everything stuck at "100% gap"). Steps, not a
    # formula, because we have no evidence for anything finer. PROVISIONAL.
    if weeks <= 4:
        return 0.5
    if weeks <= 8:
        return 0.75
    return 1.0


def base_goal(profile: Profile) -> Goal:
    """The ESTIMATED goal: role preset, nudged by the user's own company
    notes, with targets scaled to the time available. Targets the user edited
    are not applied here (see build_goal), so this is what "reset" returns to."""
    if profile.role not in PRESETS:
        raise ValueError(f"unknown role {profile.role!r}; choose from {sorted(PRESETS)}")
    goal = dict(PRESETS[profile.role])  # copy: never mutate the shared preset

    for topics in profile.companies.values():
        # set(): a topic repeated inside ONE company's list is one signal;
        # the same topic under two companies is two.
        for topic in {canonical(t) for t in topics if t.strip()}:
            if topic in goal:
                weight, target = goal[topic]
                goal[topic] = (min(5, weight + 1), target)
            else:
                goal[topic] = NEW_TOPIC

    f = _timeline_factor(profile.weeks)
    # int(x + 0.5): round half up (Python's round() rounds halves to even).
    return {t: (w, max(MIN_TARGET, int(target * f + 0.5))) for t, (w, target) in goal.items()}


def build_goal(profile: Profile) -> Goal:
    """The goal the report scores against: base_goal, with each target the
    user edited put in place of our estimate.

    An edited target replaces the target only: the weight stays. It is the
    number the user typed, so it is neither scaled by the weeks left nor
    raised to MIN_TARGET. An entry for a topic the goal does not have is
    ignored, never added: editing a target cannot add a topic.
    """
    goal = base_goal(profile)
    for topic, target in profile.targets.items():
        if topic in goal:
            goal[topic] = (goal[topic][0], target)
    return goal


def valid_target(value) -> bool:
    """A whole number within the bounds. bool is refused: True is an int in Python."""
    return isinstance(value, int) and not isinstance(value, bool) and TARGET_MIN <= value <= TARGET_MAX


def profile_to_dict(profile: Profile) -> dict:
    return asdict(profile)


def profile_from_dict(d: dict) -> Profile:
    # Tolerates missing keys (older saved rows) by falling back to defaults.
    base = Profile()
    # Rows saved before targets could be edited have no "targets" key. An
    # entry that is not a label with a whole number in bounds is dropped
    # rather than trusted: report.gaps divides by the target.
    stored = d.get("targets")
    targets = {t: n for t, n in (stored.items() if isinstance(stored, dict) else ())
               if isinstance(t, str) and valid_target(n)}
    return Profile(role=d.get("role", base.role), weeks=int(d.get("weeks", base.weeks)),
                   companies={c: list(ts) for c, ts in (d.get("companies") or {}).items()},
                   targets=targets)


def validate_goal(goal: dict) -> Goal:
    """Check a goal that came from outside (a --goal-file) and return it as tuples.

    report.gaps divides by the target, so a target of 0 used to end in a
    ZeroDivisionError traceback. Failing here, naming the topic, tells the
    user what to fix.
    """
    if not isinstance(goal, dict) or not goal:
        raise ValueError('a goal must be a non-empty JSON object {"Topic": [weight, target]}')
    out: Goal = {}
    for topic, pair in goal.items():
        ok = (isinstance(pair, (list, tuple)) and len(pair) == 2
              and all(isinstance(x, int) and not isinstance(x, bool) for x in pair))
        if not ok:
            raise ValueError(f"goal topic {topic!r}: expected [weight, target] as two whole numbers, got {pair!r}")
        weight, target = pair
        if not 1 <= weight <= 5:
            raise ValueError(f"goal topic {topic!r}: weight must be 1-5, got {weight}")
        if target < 1:
            raise ValueError(f"goal topic {topic!r}: target must be at least 1, got {target}")
        out[topic] = (weight, target)
    return out


def load_goal(name: str | None = None, path: str | None = None) -> Goal:
    """A preset by name, or a user's own goal from a JSON file (validated)."""
    if path:
        with open(path) as f:
            try:
                data = json.load(f)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path} is not valid JSON: {e}") from e
        return validate_goal(data)
    name = name or "sde-general"
    if name not in PRESETS:
        raise ValueError(f"unknown goal {name!r}; choose from {sorted(PRESETS)}")
    return PRESETS[name]
