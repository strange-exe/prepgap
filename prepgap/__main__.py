import argparse
import sys
import time

from . import cf
from .goals import load_goal
from .importer import parse_skills
from .report import gaps, leetcode_topic_url, off_goal

ap = argparse.ArgumentParser(prog="prepgap", description="Coverage-gap report from a pasted LeetCode Skills panel")
ap.add_argument("skills_file", help="text file with the pasted Skills panel ('-' for stdin)")
ap.add_argument("--goal", default="sde-general")
ap.add_argument("--goal-file", help="JSON {topic: [weight, target]} overriding the preset")
ap.add_argument("--top", type=int, default=6)
ap.add_argument("--codeforces", action="store_true", help="add Codeforces practice picks for top gaps")
a = ap.parse_args()

text = sys.stdin.read() if a.skills_file == "-" else open(a.skills_file).read()
solved = parse_skills(text)
goal = load_goal(a.goal, a.goal_file)
rows = gaps(solved, goal)

print(f"{'topic':24}{'solved':>7}{'target':>7}{'weight':>7}{'priority':>9}")
for r in rows:
    print(f"{r['topic']:24}{r['solved']:>7}{r['target']:>7}{r['weight']:>7}{r['priority']:>9}")
print("\nOutside this goal (most-practised first):",
      ", ".join(f"{t} x{n}" for t, n in off_goal(solved, goal)[:6]))
print("\nPractise next:")
for r in rows[: a.top]:
    print(f"- {r['topic']}: {leetcode_topic_url(r['topic'])}")
    if a.codeforces:
        for p in cf.suggest(r["topic"]):
            print(f"    CF {p['rating']}: {p['name']}  {p['url']}")
        time.sleep(2)  # stay well inside the API's rate limit
