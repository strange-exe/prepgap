"""Codeforces practice suggestions via the official public API (no key needed)."""
import json
import urllib.parse
import urllib.request

API = "https://codeforces.com/api/"
# LeetCode topic -> Codeforces tag. Approximate: CF tags are coarser.
TAG_MAP = {
    "Dynamic Programming": "dp", "Tree": "trees", "Binary Tree": "trees", "Graph": "graphs",
    "Depth-First Search": "dfs and similar", "Breadth-First Search": "shortest paths",
    "Binary Search": "binary search", "Greedy": "greedy", "Two Pointers": "two pointers",
    "Union Find": "dsu", "String": "strings", "Hash Table": "hashing",
    "Heap (Priority Queue)": "data structures", "Stack": "data structures",
    "Bit Manipulation": "bitmasks", "Sliding Window": "two pointers",
    "Backtracking": "brute force", "Topological Sort": "graphs",
}


def _get(method: str, **params):
    url = API + method + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        body = json.load(r)
    if body.get("status") != "OK":
        raise RuntimeError(body.get("comment", "Codeforces API error"))
    return body["result"]


def pick(result: dict, lo: int, hi: int, k: int) -> list[dict]:
    """Most-solved problems in a rating band: popular problems are the gentlest entry."""
    solved = {(s["contestId"], s["index"]): s["solvedCount"] for s in result["problemStatistics"]}
    ps = [p for p in result["problems"] if lo <= p.get("rating", 0) <= hi]
    ps.sort(key=lambda p: -solved.get((p["contestId"], p["index"]), 0))
    return [{"name": p["name"], "rating": p["rating"],
             "url": f"https://codeforces.com/problemset/problem/{p['contestId']}/{p['index']}"}
            for p in ps[:k]]


def suggest(topic: str, lo=800, hi=1200, k=3) -> list[dict]:
    tag = TAG_MAP.get(topic)
    return pick(_get("problemset.problems", tags=tag), lo, hi, k) if tag else []
