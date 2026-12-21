# prepgap

A small interview-preparation tool: you say what you are preparing for, paste
your LeetCode Skills panel, and it shows which topics are under-practised
relative to that goal, with a short list of problems and stepwise hints for
each. It is an education and portfolio project, not a product.

![Screenshot of the report page](docs/screenshot.png)

## What it does

1. **Goal.** Pick a role type and a timeline, and optionally list companies
   with the topics *you* believe they ask.
2. **Skills.** Paste the Skills panel from your own LeetCode profile
   (`Dynamic Programming x17 ...`), optionally with your Easy/Medium/Hard counts.
3. **Report.** A gap table, rule-based insights that state their numbers, and
   for the largest gaps (six topics at most) up to three problems each: a
   direct LeetCode link, a status selector and a three-step hint ladder
   (nudge, approach, key step). The insights are simple rules: most have a
   minimum sample (for example 20 problems before a difficulty share is
   reported), and a "thin data" caveat is shown first when the paste is small.
4. **Codeforces (optional).** Give a public handle; the official API is used to
   show the median rating of the problems you solved (not your Codeforces
   rating), list tags with a low solve rate, and suggest unsolved problems.

## Why LeetCode is paste-and-link only

LeetCode's terms forbid automated scraping, and it has no public API for user
data. So this project never sends a request to LeetCode: no login, no cookies,
no sync. It parses text you paste and builds links you open yourself.
The catalog (`data/catalog/*.json`) stores only titles, slugs, difficulty and
topic labels. Problem statements, editorials and official hints are not
copied; the hints are original wording written for this project.

## How the gap score works

```
gap      = 1 - min(1, solved / target)
priority = weight * gap
```

`weight` (1-5) and `target` come from the goal (`prepgap/goals.py`); `solved`
comes from your paste. Topics are sorted by priority.

**What this cannot tell you.** The Skills panel counts accepted problems only,
so "weak" here means *under-practised relative to the goal*, not "fails often".

**The naive baseline.** The simplest alternative is "sort topics by fewest
solved". The weighted score is only worth having if it orders topics more
usefully than that baseline, and this has **not been evaluated yet**. For
Codeforces the baseline is raw solve rate per tag (`cf.weak_tags`), which is
confounded by the difficulty of what you chose to attempt and dominated by
small samples: a tag with 0 of 3 solved outranks one with 40 of 110. The page
therefore shows `cf.rank_weak`: tags need 8+ attempted problems, tags solved
100% are left out, and the order uses the upper bound of a 95% Wilson interval
on the solve rate. This is a more cautious ranking, **not a validated one**.

## What is provisional

All of the following are hand-written starting points, not measured data:

- role presets (weights and targets) and the timeline scaling (x0.5 up to
  4 weeks, x0.75 up to 8 weeks);
- the +1 weight for a topic you list under a company. The app holds **no**
  data on what any company asks; company emphasis is only what you type;
- insight thresholds (for example "Medium+Hard below 50%") and their minimum
  sample sizes;
- the grouping of Tree, Binary Tree, Depth-First Search and Breadth-First
  Search into one practice slot (`report.OVERLAP_GROUPS`), chosen by hand;
- the Codeforces display rules (8 attempted problems, the rating band from the
  median up to 200 above it);
- the LeetCode-topic to Codeforces-tag mapping, which is approximate;
- catalog slugs and difficulty labels, written from memory and never checked
  against leetcode.com (by the no-request rule). Click through before relying on them.

To edit: list topics under a company, change the timeline, or pass your own
goal as JSON on the command line (`--goal-file`, `{"Topic": [weight, target]}`).

## Run

```
pip install -r requirements.txt
python3 -m prepgap serve              # http://127.0.0.1:8000
python3 -m prepgap serve --port 8765
python3 -m prepgap serve --host 0.0.0.0 --allow-remote   # refused without the flag: there is no login
PREPGAP_DB=/path/to/file.db python3 -m prepgap serve   # default ./prepgap.db
```

The original command-line report still works and needs no dependencies:

```
python3 -m prepgap data/skills_sample.txt
python3 -m prepgap data/skills_sample.txt --goal backend --top 4
```

Tests (standard library `unittest`; no network is used):

```
python3 -m unittest discover -s tests
```

## Layout

| File | Role |
| --- | --- |
| `prepgap/importer.py` | parses the pasted Skills panel |
| `prepgap/goals.py` | role presets, `Profile`, `build_goal` |
| `prepgap/report.py` | gap scoring |
| `prepgap/insights.py` | rule-based insights |
| `prepgap/catalog.py`, `data/catalog/` | curated problems and original hints |
| `prepgap/cf.py` | Codeforces official API and per-tag statistics |
| `prepgap/store.py` | SQLite persistence |
| `prepgap/web.py`, `prepgap/static/index.html` | FastAPI app and the single page |

## Limitations

- **No authentication.** The "user" field is a plain label. Anyone who can
  reach the server can read or overwrite any label's data. The server binds to
  127.0.0.1 by default and refuses another address unless `--allow-remote` is
  given. **Do not deploy it publicly before accounts exist** (roadmap item 1).
  The request limits that exist (one Codeforces sync at a time, one per label
  per minute, capped history per label) reduce accidents; they are not
  protection, because labels are free to invent.
- **A topic missing from your paste is scored as 0.** The Skills panel hides
  topics behind "Show more", so "missing" is not "never solved". The gap table
  marks such rows and the insight says "do not appear in your paste", but the
  gap and priority numbers still use 0.
- **Topic rows overlap.** One binary-tree problem counts toward Tree, Binary
  Tree and DFS or BFS, so those rows rise and fall together and the table
  overstates how much separate work is outstanding. The practice list gives
  those four topics a single slot (a hand-chosen grouping); the gap table
  itself is not corrected. For the same reason shares are shares of
  tag-counts, not of problems.
- **Insights are rules with hand-picked thresholds**, not statistics. Minimum
  sample sizes stop the worst cases (a share computed from one solve), but
  they are provisional too.
- **"Solved" and hint use are self-reported clicks.** Nothing checks that a
  problem marked solved here was accepted on LeetCode, or that a hint was read.
- **Hints are not shown to help learning.** Nothing here demonstrates that the
  hint ladder improves outcomes. Each new reveal is logged (`hint_log` table)
  and the deepest level per problem is kept, so this can be measured later.
- **The score is unvalidated** against the naive baseline (see above).
- **Codeforces numbers.** The "median rating of solved problems" is not a
  rating: it reflects which problems you chose. The weak-tag list is sensitive
  to small samples (hence the floor of 8 attempted problems and the interval
  bound), is confounded by difficulty, cannot see problems you never
  submitted to, and includes broad tags such as "implementation". When a
  LeetCode topic is used, the Codeforces tag queried is only the closest one
  (Backtracking is searched as "brute force").
- **Catalog data is unverified.** Slugs and difficulty labels were written
  from memory and never checked against leetcode.com (by the no-request rule).
  A link may fail and a label may be off; the Easy-first ordering depends on
  those labels. The owner should click through all 126 links before sharing.
- The practice list starts from Easy when the pasted count for a topic is
  below 5, even for someone experienced overall.
- Weights cannot yet be edited per topic in the web page, only through company
  topics, the timeline, or `--goal-file` in the CLI.
- The catalog has 126 problems whose primary topics are the 21 `sde-general`
  topics. Prefix Sum, Sorting, Shortest Path, Design and Queue are covered only
  by tags on those problems (one to five each). Math, Number Theory,
  Combinatorics, Segment Tree and Database have no curated problems: they get
  the LeetCode topic link only.
- The Codeforces sync downloads a handle's whole submission history in one
  request, with no paging, retry or caching.

## Roadmap

1. Accounts and login, so a label cannot be read or overwritten by others.
   Required before any public deployment.
2. Evaluate the priority score against the fewest-solved baseline. Plan,
   fixed before looking at results:
   - collect 5-10 real profiles (with consent), each with the owner's own
     ranking of "the five topics I most need to practise for my goal", written
     down before they see any report;
   - for each profile compute the top five by weighted priority and the top
     five by fewest solved (same goal topics), and count the overlap with the
     owner's list;
   - the weighted score counts as "better" only if its mean overlap is higher
     by at least one topic out of five and it is not worse on any more
     profiles than it is better on. Otherwise the simpler baseline stays.
   - known weakness: a self-ranking is an opinion, not an interview outcome,
     and 5-10 profiles can only show a large difference.
   The same comparison is needed for `cf.rank_weak` against `cf.weak_tags`.
3. Use the hint log: does hint depth on a topic fall over time?
4. Per-topic weight and target editing in the page.
5. Skills history view (snapshots are already stored on every paste).
6. Catalog entries for the topics the other presets add.
