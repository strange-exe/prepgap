"""Web layer: a thin FastAPI app over the pure modules.

Design rule: no scoring logic lives here. Each endpoint reads from the Store,
calls the same functions the CLI and tests use (gaps, insights, problems_for,
cf.*) and shapes the result as JSON. That keeps the logic testable without a
server, and keeps this file about HTTP concerns only: validation and status codes.

LIMITS, stated up front:
- NO AUTHENTICATION. `user` in the URL is a plain label. Anyone who can reach
  the server can read or overwrite any label's rows. Run it on localhost only.
- LeetCode is never contacted. The app parses text the user pastes and builds
  links the user opens themselves. Codeforces is the only site we call, through
  its official public API.
- Weights, targets and thresholds are PROVISIONAL (see goals.py, insights.py);
  every report carries "provisional": true so a client cannot forget to say so.
"""
import os
import pathlib
import re
import threading
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import cf
from .catalog import load_catalog, problem_url, problems_for
from .goals import PRESETS, Profile, build_goal, is_known, known_topics, profile_from_dict, profile_to_dict
from .importer import parse_skills
from .insights import insights
from .report import gaps, leetcode_topic_url, practice_topics
from .store import STATUSES, Store

STATIC = pathlib.Path(__file__).parent / "static"
TOP_GAPS = 6          # how many gap topics get a practice list
PER_TOPIC = 3         # problems shown per topic: a short list is one a person finishes
# Codeforces call spacing (1 call / 2 s) is enforced process-wide in cf._get.
# The two limits below protect THIS server: a sync holds a worker thread for
# several seconds, and the endpoint has no login in front of it.
CF_COOLDOWN = 60.0    # seconds one user label must wait between syncs. PROVISIONAL.
CF_WEAK_SHOWN = 3     # weak tags that get suggestions (each costs one API call)

# The label ends up in URLs and as a database key, so keep it boring. This is
# input hygiene, NOT security: there is no login behind it.
_USER = re.compile(r"[A-Za-z0-9_-]{1,32}")
# Codeforces handles: letters, digits, underscore, hyphen, dot; 3-24 characters.
_HANDLE = re.compile(r"[A-Za-z0-9_.-]{3,24}")


# --- request bodies. The bounds exist so one request cannot store megabytes. ---
class ProfileIn(BaseModel):
    role: str = "sde-general"
    weeks: int = Field(12, ge=1, le=104)
    companies: dict[str, list[str]] = Field(default_factory=dict)


class SkillsIn(BaseModel):
    text: str = Field(max_length=20_000)
    difficulty: dict[str, int] | None = None


class ProgressIn(BaseModel):
    slug: str
    status: str


class HintIn(BaseModel):
    slug: str
    level: int


class CodeforcesIn(BaseModel):
    handle: str


def create_app(db_path: str | None = None) -> FastAPI:
    """Build the app. A factory (not a module-level `app`) so that importing
    this module never creates a database file, and each test gets its own DB."""
    app = FastAPI(title="prepgap")
    store = Store(db_path or os.environ.get("PREPGAP_DB", "prepgap.db"))
    catalog = load_catalog()            # read once: the shipped files do not change at runtime
    by_slug = {p["slug"]: p for p in catalog}
    # One Codeforces sync at a time for the whole process. Labels are free to
    # invent, so a per-label cooldown alone would not stop someone from tying
    # up every worker thread; this does. Busy callers get 429, they do not queue.
    app.state.store = store             # reachable for tests and for a clean shutdown
    cf_busy = threading.Lock()
    cf_last: dict[str, float] = {}      # user label -> time.monotonic() of last sync

    def check_user(user: str) -> str:
        if not _USER.fullmatch(user):
            raise HTTPException(422, "user must be 1-32 characters: letters, digits, _ or -")
        return user

    def known(slug: str) -> dict:
        # Only catalog problems can be tracked: otherwise progress rows could
        # be filled with arbitrary strings that no report ever shows.
        if slug not in by_slug:
            raise HTTPException(404, f"unknown problem {slug!r}")
        return by_slug[slug]

    def problem_view(p: dict, prog: dict) -> dict:
        row = prog.get(p["slug"], {})
        max_hint = row.get("max_hint", 0)
        return {"slug": p["slug"], "title": p["title"], "difficulty": p["difficulty"],
                "url": problem_url(p["slug"]), "status": row.get("status", "todo"),
                "max_hint": max_hint,
                # Hints the user ALREADY revealed are sent back so a page reload
                # does not hide them. Unrevealed hints never leave the server
                # except through /hint, which is what makes the log trustworthy.
                "hints": p["hints"][:max_hint]}

    def goal_for(user: str) -> tuple[Profile, dict]:
        profile = profile_from_dict(store.get_profile(user) or {})
        return profile, build_goal(profile)

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/roles")
    def roles():
        # `topics` are the labels the presets know, so the page can show the
        # user which spellings will match a pasted Skills panel.
        return {"roles": sorted(PRESETS), "topics": known_topics()}

    @app.post("/api/{user}/profile")
    def save_profile(user: str, body: ProfileIn):
        check_user(user)
        if body.role not in PRESETS:
            raise HTTPException(422, f"unknown role; choose from {sorted(PRESETS)}")
        if len(body.companies) > 20 or any(len(c) > 60 or len(ts) > 30 or any(len(t) > 60 for t in ts)
                                           for c, ts in body.companies.items()):
            raise HTTPException(422, "at most 20 companies, 30 topics each, 60 characters per name")
        profile = Profile(role=body.role, weeks=body.weeks, companies=body.companies)
        store.save_profile(user, profile_to_dict(profile))
        # Unknown topics are kept (LeetCode has more labels than our presets),
        # but reported: a typo would otherwise sit at a 100% gap forever.
        unknown = sorted({" ".join(t.split()) for ts in body.companies.values() for t in ts
                          if t.strip() and not is_known(t)})
        return {"profile": profile_to_dict(profile), "unknown_topics": unknown}

    @app.post("/api/{user}/skills")
    def save_skills(user: str, body: SkillsIn):
        check_user(user)
        solved = parse_skills(body.text)
        if not solved:
            # Storing an empty snapshot would silently turn every topic into a
            # 100% gap; better to tell the user the paste did not parse.
            raise HTTPException(422, "No 'Topic x12' entries found. Paste the Skills panel "
                                     "from your LeetCode profile page.")
        if body.difficulty:
            difficulty = {k: body.difficulty.get(k, 0) for k in ("Easy", "Medium", "Hard")}
            if min(difficulty.values()) < 0:
                raise HTTPException(422, "difficulty counts cannot be negative")
        else:
            # Not given this time: carry the last saved split forward. Storing
            # None would silently switch the difficulty-mix insight off just
            # because the user re-pasted their topics with the boxes empty.
            difficulty = store.get_skills(user)[1]
        store.save_skills(user, solved, difficulty)
        # Goal topics the paste does not mention are counted as 0. Returning
        # them makes a parse miss or a collapsed "Show more" visible at once.
        missing = sorted(t for t in goal_for(user)[1] if t not in solved)
        return {"parsed": len(solved), "solved": solved, "difficulty": difficulty,
                "difficulty_carried_forward": not body.difficulty and difficulty is not None,
                "missing_goal_topics": missing}

    @app.get("/api/{user}/report")
    def report(user: str):
        check_user(user)
        profile, goal = goal_for(user)
        solved, difficulty = store.get_skills(user)
        prog = store.progress(user)
        rows = gaps(solved, goal)
        done = {s for s, r in prog.items() if r["status"] == "solved"}
        practice = []
        shown = set(done)  # also skip problems already listed under an earlier topic:
        # one problem often carries several of the top-gap tags.
        # practice_topics drops topics whose target is met and lists only one
        # topic from each hand-chosen overlap group (see report.OVERLAP_GROUPS).
        for entry in practice_topics(rows, TOP_GAPS) if solved else []:
            r = entry["row"]
            picks = problems_for(r["topic"], shown, PER_TOPIC, solved.get(r["topic"], 0), catalog=catalog)
            shown |= {p["slug"] for p in picks}
            practice.append({"topic": r["topic"], "topic_url": leetcode_topic_url(r["topic"]),
                             "also_counts_toward": entry["also"],
                             "problems": [problem_view(p, prog) for p in picks]})
        return {
            "profile": profile_to_dict(profile),
            # Without a paste every gap is 100%, which is not a finding. The
            # flag lets the page show "paste first" instead of a fake ranking.
            "has_skills": bool(solved),
            "difficulty": difficulty,   # so the page can refill the three boxes after a reload
            "gaps": rows,
            "missing_goal_topics": sorted(r["topic"] for r in rows if not r["in_paste"]) if solved else [],
            "insights": insights(solved, goal, difficulty, prog, catalog) if solved else [],
            "practice": practice,
            # Solved problems drop out of `practice`; list them separately so a
            # mis-click can be undone and the user sees what they tracked.
            "solved_here": [problem_view(by_slug[s], prog) for s in sorted(done) if s in by_slug],
            "cf_handle": store.get_cf_handle(user),
            "provisional": True,
        }

    @app.post("/api/{user}/progress")
    def set_progress(user: str, body: ProgressIn):
        check_user(user)
        known(body.slug)
        if body.status not in STATUSES:
            raise HTTPException(422, f"status must be one of {list(STATUSES)}")
        store.set_progress(user, body.slug, body.status)
        return {"slug": body.slug, "status": body.status}

    @app.post("/api/{user}/hint")
    def reveal_hint(user: str, body: HintIn):
        check_user(user)
        p = known(body.slug)
        if body.level not in (1, 2, 3):
            raise HTTPException(422, "level must be 1, 2 or 3")
        row = store.progress(user).get(body.slug, {})
        seen = row.get("max_hint", 0)
        if body.level > seen + 1:
            # The ladder must be climbed in order: hint 3 is close to the
            # solution, and jumping to it would also make "deepest hint used"
            # meaningless as a measure of how much help was needed.
            raise HTTPException(409, f"reveal hint {seen + 1} first")
        if body.level > seen:
            # Log only a NEW level. Re-reading an old hint changes nothing that
            # is measured (max level per problem), and not logging it bounds
            # the table at 3 rows per problem per user.
            store.log_hint(user, body.slug, body.level)
        if row.get("status", "todo") == "todo":
            # Asking for a hint means working on it. Written as a real status
            # (not just implied) so an explicit "todo" set earlier does not
            # come back after a reload while the page shows "Attempting".
            store.set_progress(user, body.slug, "attempting")
        return {"slug": body.slug, "level": body.level, "hint": p["hints"][body.level - 1]}

    @app.post("/api/{user}/codeforces")
    def codeforces(user: str, body: CodeforcesIn):
        # A plain `def` endpoint: FastAPI runs it in a worker thread, so the
        # deliberate sleeps below do not freeze other requests.
        check_user(user)
        handle = body.handle.strip()
        if not _HANDLE.fullmatch(handle):
            raise HTTPException(422, "that does not look like a Codeforces handle")
        now = time.monotonic()
        last = cf_last.get(user)
        if last is not None and now - last < CF_COOLDOWN:
            raise HTTPException(429, f"Synced a moment ago. Try again in {int(CF_COOLDOWN - (now - last)) + 1} seconds.")
        if not cf_busy.acquire(blocking=False):
            raise HTTPException(429, "Another Codeforces sync is running. Try again in a few seconds.")
        try:
            cf_last[user] = now   # set before the calls: a failed attempt still used the upstream API
            if len(cf_last) > 10_000:   # labels are free to invent; do not let this dict grow forever
                cf_last.clear()
                cf_last[user] = now
            subs = cf.fetch_status(handle)
            level = cf.level(subs)
            # rank_weak, not the raw-rate baseline: it needs 8+ attempted
            # problems, ignores tags solved 100%, and ranks by an upper bound
            # so a 0-of-3 tag cannot outrank a 40-of-110 one.
            weak = cf.rank_weak(cf.tag_stats(subs))[:CF_WEAK_SHOWN]
            exclude = cf.solved_keys(subs)
            suggestions = []
            if weak:
                # Band: from the median rating of solved problems to 200 above
                # it, so the picks stretch a little. PROVISIONAL choice.
                for w in weak:
                    suggestions.append({"for": w["tag"], "cf_tag": w["tag"], "basis": "weak-tag",
                                        "lo": level, "hi": level + 200,
                                        "problems": cf.suggest_tag(w["tag"], level, level + 200, 3, exclude)})
            else:
                # No tag qualifies as weak: fall back to the user's top
                # LeetCode gaps at the entry band. Topics without a CF tag and
                # topics whose target is met are skipped. cf_tag is returned so
                # the page can show which (approximate) tag was really queried.
                solved, _ = store.get_skills(user)
                topics = [r["topic"] for r in gaps(solved, goal_for(user)[1])
                          if r["priority"] > 0 and r["topic"] in cf.TAG_MAP] if solved else []
                seen_tags = set()
                for topic in topics:
                    tag = cf.TAG_MAP[topic]
                    if tag in seen_tags:
                        continue  # Hash Table / Stack / Heap all map to "data structures": ask once
                    seen_tags.add(tag)
                    suggestions.append({"for": topic, "cf_tag": tag, "basis": "gap-topic", "lo": 800, "hi": 1200,
                                        "problems": cf.suggest(topic, 800, 1200, 3, exclude)})
                    if len(suggestions) == CF_WEAK_SHOWN:
                        break
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as e:
            # OSError covers URLError/HTTPError/timeouts; RuntimeError is the
            # API's own status=FAILED; the rest are an unexpected body shape.
            # 502 = "the upstream service failed", so the page can say whose fault it is.
            raise HTTPException(502, f"Codeforces request failed ({e}). Check the handle "
                                     "and try again in a minute.") from e
        finally:
            cf_busy.release()
        store.set_cf_handle(user, handle)   # saved only after a successful sync
        return {"handle": handle, "level": level, "weak_tags": weak, "suggestions": suggestions,
                "min_attempted": cf.RANK_MIN_ATTEMPTED,
                "note": "Ranked by the upper bound of a 95% interval on your solve rate, so a few "
                        "failed attempts on a tag do not count as evidence. Still confounded by the "
                        "difficulty of what you chose to attempt, and not validated against outcomes."}

    return app
