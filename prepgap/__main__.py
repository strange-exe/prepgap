"""Command line entry point.

Two modes, kept in one file so `python3 -m prepgap` stays the only command:
  python3 -m prepgap <skills_file> [--goal ...]   the original text report
  python3 -m prepgap serve [--port 8000]          the web app
`serve` is detected by hand before argparse runs: adding it as an argparse
sub-command would force a sub-command word in front of the old usage and
break it. (Cost: a skills file literally named "serve" needs "./serve".)
"""
import argparse
import os
import sys


def serve(argv: list[str]) -> None:
    from . import config
    production = config.is_production(os.environ)
    ap = argparse.ArgumentParser(prog="prepgap serve", description="Run the prepgap web app")
    # Defaults (config.server_options): 127.0.0.1:8000 for development. With
    # PREPGAP_ENV=production: 0.0.0.0 and the port in $PORT, because the host's
    # HTTPS proxy connects from outside the container. The app itself speaks
    # plain HTTP either way; over a network that is only safe behind such a proxy.
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    a = ap.parse_args(argv)
    if production:
        # Checked before anything is imported or opened, so the host's deploy
        # log shows these few lines and not a traceback.
        problems = config.production_problems(os.environ)
        if problems:
            sys.exit(config.refusal(problems))
    options = config.server_options(os.environ, a.host, a.port)
    if options["host"] not in ("127.0.0.1", "localhost", "::1") and not production:
        print(f"NOTE: serving on {options['host']} without PREPGAP_ENV=production. Session cookies are not "
              "marked Secure and no HSTS header is sent. For anything public, put an HTTPS proxy "
              "in front and set PREPGAP_ENV=production.", file=sys.stderr)
    import logging

    import uvicorn  # imported here so the plain CLI works without web dependencies
    from .oauth import RedactQuery
    # The provider callback URL carries a one-time code: keep it out of the access log.
    logging.getLogger("uvicorn.access").addFilter(RedactQuery())
    uvicorn.run("prepgap.web:create_app", factory=True, **options)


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
