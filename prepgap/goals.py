"""Goal presets: goal -> {topic: (weight, target_solves)}.

PROVISIONAL. These weights are a hand-written starting point, not measured
interview frequencies. They are meant to be replaced by sourced values and
are editable per user (pass your own JSON with --goal-file).
weight: importance 1-5.  target: solves at which we stop calling it a gap.
"""
import json

PRESETS = {
    "sde-general": {
        "Array": (5, 40), "String": (4, 30), "Hash Table": (5, 30),
        "Two Pointers": (4, 15), "Sliding Window": (4, 12), "Binary Search": (4, 15),
        "Linked List": (3, 12), "Stack": (3, 12), "Heap (Priority Queue)": (4, 10),
        "Tree": (5, 25), "Binary Tree": (5, 20), "Depth-First Search": (5, 20),
        "Breadth-First Search": (5, 15), "Graph": (5, 15), "Dynamic Programming": (5, 30),
        "Backtracking": (3, 10), "Greedy": (3, 15), "Trie": (2, 5),
        "Union Find": (2, 5), "Topological Sort": (2, 4), "Bit Manipulation": (1, 8),
    },
}


def load_goal(name: str | None = None, path: str | None = None) -> dict[str, tuple[int, int]]:
    if path:
        with open(path) as f:
            return {k: tuple(v) for k, v in json.load(f).items()}
    return PRESETS[name or "sde-general"]
