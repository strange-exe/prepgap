"""Command line entry point.

Two modes, kept in one file so `python3 -m prepgap` stays the only command:
  python3 -m prepgap <skills_file> [--goal ...]   the original text report
  python3 -m prepgap serve [--port 8000]          the web app
`serve` is detected by hand before argparse runs: adding it as an argparse
sub-command would force a sub-command word in front of the old usage and
break it. (Cost: a skills file literally named "serve" needs "./serve".)
"""
import argparse
import ipaddress
import sys


def serve(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="prepgap serve", description="Run the prepgap web app")
    # 127.0.0.1 by default: the app has no login, so it must not be reachable
    # from other machines unless the user explicitly asks for that.
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--allow-remote", action="store_true",
                    help="required to bind a non-loopback address; the app has NO authentication")
    a = ap.parse_args(argv)
    if not _is_loopback(a.host):
        # The app has no accounts: anyone who can reach it can read or
        # overwrite any user's rows and trigger Codeforces calls. So a public
        # bind must be a deliberate, typed-out decision, never an accident.
        if not a.allow_remote:
            ap.error(f"--host {a.host} would expose the app to other machines, and it has no "
                     "authentication. Add --allow-remote only if you accept that.")
        print(f"WARNING: serving on {a.host} WITHOUT authentication. Anyone who can reach this "
              "address can read or overwrite every user's data.", file=sys.stderr)
    import uvicorn  # imported here so the plain CLI works without web dependencies
    uvicorn.run("prepgap.web:create_app", factory=True, host=a.host, port=a.port)


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # some other hostname: assume it is reachable from outside


def report(argv: list[str]) -> None:
    from . import cf
    from .goals import PRESETS, load_goal
    from .importer import parse_skills
    from .report import gaps, leetcode_topic_url, off_goal, practice_topics

    ap = argparse.ArgumentParser(prog="prepgap", description="Coverage-gap report from a pasted LeetCode Skills panel")
    ap.add_argument("skills_file", help="text file with the pasted Skills panel ('-' for stdin)")
    ap.add_argument("--goal", default="sde-general", choices=sorted(PRESETS))
    ap.add_argument("--goal-file", help="JSON {topic: [weight, target]} overriding the preset")
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--codeforces", action="store_true", help="add Codeforces practice picks for top gaps")
    a = ap.parse_args(argv)

    text = sys.stdin.read() if a.skills_file == "-" else open(a.skills_file).read()
    solved = parse_skills(text)
    try:
        goal = load_goal(a.goal, a.goal_file)
    except (ValueError, OSError) as e:
        ap.error(str(e))   # a one-line explanation instead of a traceback
    rows = gaps(solved, goal)

    # The label goes in the output itself: this table gets pasted into
    # write-ups, where a bare "weight" column reads like a measured fact.
    print("Weights and targets are provisional hand-written values, not measured interview frequencies.")
    print("'solved' is what your paste says; a topic missing from the paste is counted as 0 (marked *).")
    print("Rows overlap: one problem can count toward several topics.\n")
    print(f"{'topic':24}{'solved':>7}{'target':>7}{'weight':>7}{'priority':>9}")
    for r in rows:
        n = f"{r['solved']}{'' if r['in_paste'] else '*'}"
        print(f"{r['topic']:24}{n:>7}{r['target']:>7}{r['weight']:>7}{r['priority']:>9}")
    print("\nOutside this goal (most-practised first):",
          ", ".join(f"{t} x{n}" for t, n in off_goal(solved, goal)[:6]))
    print("\nPractise next (largest gaps; overlapping tree/DFS/BFS topics are grouped by a hand-chosen rule):")
    if a.codeforces:
        print("Codeforces picks use an approximate topic-to-tag mapping; the tag queried is shown.")
    for entry in practice_topics(rows, a.top):
        r = entry["row"]
        also = f"  (also counts toward: {', '.join(entry['also'])})" if entry["also"] else ""
        print(f"- {r['topic']}: {leetcode_topic_url(r['topic'])}{also}")
        if a.codeforces:
            # No sleep needed here: cf._get spaces every API call itself.
            for p in cf.suggest(r["topic"]):
                print(f"    CF {p['rating']} [{cf.TAG_MAP[r['topic']]}]: {p['name']}  {p['url']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    serve(args[1:]) if args[:1] == ["serve"] else report(args)
