# prepgap

[![CI](https://github.com/strange-exe/prepgap/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/strange-exe/prepgap/actions/workflows/ci.yml)

A small interview-preparation tool: you say what you are preparing for, type
your LeetCode username (or paste your Skills panel by hand), and it shows
which topics are under-practised relative to that goal, with a short list of
problems and stepwise hints for each.

It runs at https://prepgap.abhinesh.codes.

[![The prepgap intro video: "Find the gap." beside the example gap map. Opens the 35-second video.](docs/media/intro-poster.jpg)](docs/media/prepgap-intro.mp4?raw=true)

The screens below and in the video use the example Skills panel
(`data/skills_sample.txt`), not a real account.

<table>
  <tr>
    <td width="50%"><img src="docs/media/landing.jpg" alt="The landing page: the headline Find the gap., sign-in buttons for Google, GitHub and a username, and a 3D map of an example goal, one square per target problem."></td>
    <td width="50%"><img src="docs/media/overview.jpg" alt="Overview, Where do I stand?: 60% of target covered, 8 of 21 goal topics with nothing counted, a map of every goal topic and Today's problem."></td>
  </tr>
  <tr>
    <td><b>Landing page.</b> Sign in with Google, GitHub or a username.</td>
    <td><b>Overview.</b> Every goal topic, one square per target problem; magenta marks what was added since the first import.</td>
  </tr>
  <tr>
    <td><img src="docs/media/focus.jpg" alt="Focus, What should I fix first?: six topics ranked by weight in the goal and distance from target, each with a Practise button."></td>
    <td><img src="docs/media/practice.jpg" alt="Practice, What do I solve today?: Invert Binary Tree with the Nudge and Approach hints open and the Key step still closed."></td>
  </tr>
  <tr>
    <td><b>Focus.</b> The topics to fix first, ranked by the gap.</td>
    <td><b>Practice.</b> One problem, linked to LeetCode, with hints that open one at a time.</td>
  </tr>
</table>

## What it does

1. **Goal.** Pick a role type and a timeline, and optionally list companies
   with the topics *you* believe they ask. A topic name prepgap does not know
   is not saved silently: the page asks whether you meant a close known name
   (a spelling match, cut-off 0.75, an estimate) or want it kept as typed. A
   kept name is marked "custom" and has no LeetCode topic link.
2. **Skills.** Type your LeetCode username and press "Import from LeetCode":
   prepgap asks LeetCode once for two public things about that username: its
   solved counts, by topic and by difficulty, and its most recent accepted
   submissions, 20 at most (see "What prepgap asks LeetCode"). Problems found
   among those submissions are marked Solved here; the card names them and
   offers one Undo (see "The skills card"). If the
   import fails, is switched off, or you would rather not use it, paste the
   Skills panel from your own profile by hand (`Dynamic Programming x17 ...`),
   optionally with your Easy/Medium/Hard counts (see "The skills card").
3. **Report.** A gap table, rule-based insights that state their numbers, and
   for the largest gaps (six topics at most) up to three problems each: a
   direct LeetCode link, a status selector and a three-step hint ladder
   (nudge, approach, key step). The insights are simple rules: most have a
   minimum sample (for example 20 problems before a difficulty share is
   reported), and a "thin data" caveat is shown first when few counts are
   saved. Import or paste again on a later day and the Overview also shows whether the gap is
   closing (see "Progress over time"). Practice also has two things that are
   not prepgap's picks and have no hints: a card "LeetCode's daily problem",
   and under each topic a button "More" (more problems on this topic), a list of links that is
   loaded only when you press it (see "Practice: the daily problem and more
   problems").
4. **Codeforces (optional).** Give a public handle; the official API is used to
   show the median rating of the problems you solved (not your Codeforces
   rating), list tags with a low solve rate, and suggest unsolved problems.
   The last sync is stored with the account and shown again with its date.
5. **Your data.** "Download your data" (account menu, and the Account card in
   Your plan) saves one JSON file with everything stored under the account:
   `GET /api/me/export`. It holds no password hash and no session token.

The Overview says where the counts came from (an import, and for which
username, or a paste) and when, marks a report built on the example data,
has a "Refresh from LeetCode" button that reads the counts and the recent
accepted submissions again on one press (never by itself), and says so once the counts are 14 days old (an
estimate, `STALE_DAYS` in `app.js`).

## How prepgap uses LeetCode

In short: prepgap asks LeetCode for the public solved counts and the recent
accepted submissions of the username you type, when you press Import or
Refresh. Its server also keeps one shared copy of three public lists (today's
daily problem, the problems of a topic, the topic tags) and renews each about
once a day, less often while LeetCode does not answer. It never asks for your LeetCode
password, never signs in as you, reads nothing private and does nothing in
the background. LeetCode does not document or guarantee this, so it can stop
working; you can paste your Skills panel by hand instead, and a paste does
not depend on the import. Problems are links you open yourself; no
problem text is copied. prepgap is not affiliated
with LeetCode.

Until the import existed the app was paste-and-link only and never requested
leetcode.com at all. The four requests below are everything it asks now.

### What prepgap asks LeetCode

Every request is an HTTPS POST from the **server** to
`https://leetcode.com/graphql`, built in `prepgap/leetcode.py` and nowhere
else, with one of four fixed query texts (`QUERY_IMPORT`, `QUERY_DAILY`,
`QUERY_PROBLEMS`, `QUERY_TAGS`).

| What | When LeetCode is asked | Kept |
| --- | --- | --- |
| The solved counts of one username by topic and by difficulty, and the titles of its most recent accepted submissions (20 at most) | Once each time a signed-in person presses Import or Refresh for a username they typed (`POST /api/me/leetcode/import`) | The counts as a skills snapshot of that account; a "solved" mark for each listed problem prepgap knows |
| Today's daily problem: date, title, slug, difficulty, paid-only flag, tag names | Once per UTC day for the whole server while LeetCode answers, when a signed-in user's page asks for it and the stored copy names another day (`GET /api/me/leetcode/daily`). While LeetCode refuses or fails: see "After a failure" below | One shared copy |
| The first 50 problems of one topic tag: title, slug, number, difficulty, paid-only flag, tag names | Once a day per topic for the whole server while LeetCode answers, when a signed-in user asks for that topic and the copy is older (`GET /api/me/leetcode/problems`) | One shared copy per topic, paid-only problems left out |
| The names and slugs of the topic tags | Once a week for the whole server while LeetCode answers, on the same route | One shared copy; until it exists the seed `data/leetcode_tags.json` is used |

What all four are limited to, each point held by a test in
`tests/test_leetcode.py`, `tests/test_leetcode_lists.py`,
`tests/test_lccache.py`, `tests/test_lists.py` or `tests/test_guide.py`:

- Metadata only: titles, slugs, difficulty, the paid-only flag, tag names,
  dates. No query asks for a problem statement, LeetCode's hints, a solution,
  a code snippet, a company tag, like counts or anything about another user,
  and nothing of that kind is stored.
- Nothing typed reaches the address or a query text. A username is checked
  first (letters, digits, `_` and `-`, 1 to 40 characters) and a topic is
  resolved to a slug of the known tag list; each then travels only as a JSON
  variable.
- No LeetCode login of any kind: no password, cookie, session or CSRF token
  is asked for, sent or stored.
- A refusal is a refusal. On 403, 429 or a bot-check page the app says that
  LeetCode refused (or serves the copy it has); nothing tries to get round
  it. The `User-Agent` is `prepgap/1 (+https://prepgap.abhinesh.codes)`, not
  a browser's.
- Redirects are not followed, an answer is read up to 256 kB and every field
  is type- and range-checked before use: a slug must match
  `^[a-z0-9-]{1,120}$`, a title is at most 200 characters on one line, a
  difficulty is Easy, Medium or Hard, a list is no longer than what was
  asked for. Titles and tag names are data: the server sends them as JSON
  text and every link is built by code from a checked slug onto
  `https://leetcode.com/problems/<slug>/`.
- The whole exchange has a time limit of 12 seconds (`BUDGET` in
  `leetcode.py`), on top of the 8 seconds allowed for each single step. An
  answer that trickles in a byte at a time is given up on and reported as
  "LeetCode did not answer", so a slow upstream cannot hold the server's
  worker threads.
- One budget for everything: 30 requests a minute for the whole app, imports
  and list renewals together (`LC_MAX_GLOBAL` in `web.py`).
- The browser never contacts LeetCode: the Content-Security-Policy still
  says `connect-src 'self'`.
- `PREPGAP_LEETCODE_IMPORT=off` switches all four off without a new build.
  The three routes then answer `not_available`, nothing is fetched, and the
  report's `leetcode_import.enabled` is `false` so the page can hide them.
  It is on only when the variable is unset, empty or one of `on`, `1`,
  `true`, `yes`. Every other value switches it off, and a value that is not
  one of `off`, `0`, `false`, `no` is also reported in the log at start-up: a
  typing mistake must not leave the requests running.

#### The import

- Only on a button press. No schedule, no background sync, no retry.
- One request per press. The recent accepted submissions ride in the same
  query as the counts.
- Limits, taken before the request goes out, and a failed lookup counts too:
  one import a minute and 20 a day per account, 30 per 15 minutes per client
  address, and 30 a minute for the whole app. One exception: when LeetCode
  does not know the username, the one-a-minute wait is not started, so a
  mistyped name can be corrected at once; that lookup still counts towards
  the day, the address and the whole app. The address limit is 30 so that a
  class or hostel behind one address is not turned away. All four numbers
  are provisional, reasoned and not measured (`LC_*` in `web.py`).
- **Recent accepted submissions mark problems solved.** For each listed
  submission whose problem prepgap knows (its catalogue, or a problem a cached
  list has named), the problem is marked solved for that account if it is not
  already. Nothing is ever unmarked or downgraded. A problem you set back
  yourself is not marked again by the same submission: a mark is made only
  when the submission is newer than your own last change to that problem
  and is not one an earlier import already acted on
  (`Store.mark_solved_from_import`; the second half matters when LeetCode's
  clock is ahead of this server's). The answer of the import names what was
  newly marked and the status each problem had before, so the page can
  offer Undo and put that status back; Undo is the ordinary status change
  (`POST /api/me/progress`). Which marks an import made, and for which
  submission, is noted in the table `lc_marked`. When you change the status
  yourself the note is kept, flagged as no longer the import's doing
  (migration 7). It is part of the data export and of account deletion.
- **The list is often empty.** LeetCode lets a profile hide its recent
  submissions and then sends an empty list (seen for the owner's own profile
  when the query was tried by hand). It also holds only about the last 20.
  So an empty list never means "nothing solved": the import says so
  (`recent.status` is `empty`) and changes no mark. If that part of the
  answer is malformed it is dropped (`dropped`) and the counts are saved all
  the same.

#### The shared copies

The daily problem, a topic's problems and the tag list are the same for every
user, so the server stores one copy of each (tables `lc_cache` and
`lc_problem`, migration 4; no user column) and serves everyone from it
(`prepgap/lccache.py`). The page asks its own server for them, never
LeetCode (see "Practice: the daily problem and more problems").

- **No background work.** There is no timer, job or scheduled fetch. A copy
  is renewed inside the request of a signed-in user that needs it, and only
  when it is old: the daily problem when its date is not today's UTC date, a
  topic's list after 24 hours, the tags after 7 days. Opening the app,
  loading the report or saving a goal sends LeetCode nothing; only the two
  list routes can cause a renewal.
- **One request for everybody.** In a process one lock covers every renewal;
  in the database the attempt is recorded before the request goes out
  (`Store.cache_claim`), so a second worker that finds the same copy old does
  not ask as well. Checked with two threads and with two caches on one
  database.
- **After a failure LeetCode is left alone, longer each time.** The waits
  are kept in the database (migration 6), so they hold across restarts and
  worker processes. After an attempt that got no usable answer, no item is
  asked for during 10 minutes; after a refusal (403, 429, a bot-check page)
  during 2 hours. Each further failure in a row doubles that pause, up to
  12 hours; the first answer of any kind ends the doubling. The item that
  was asked for waits twice the pause (24 hours at most), so the first try
  after a pause goes to another list that is wanted and one failing item
  does not hold the others back. Counted over a day of constant page views
  (`BackOffTest` in `tests/test_lccache.py`, `ADayWithoutAnAnswerTest` in
  `tests/test_lists.py`): while LeetCode refuses, the whole server sends at
  most 4 requests in the first 24 hours and at most 2 a day after that;
  while it fails in another way, at most 8 in the first 24 hours and then
  at most 2 a day. If LeetCode answers but names another day's daily
  problem, it is asked again after an hour, twice, and then after 2, 4, 8
  hours and so on (an answer about one UTC day does not hold back the
  question about the next).
- **A stale copy is served while a renewal fails**, marked `"stale": true`.
  With no copy at all the route answers `"available": false` with a fixed
  sentence and the page leaves the section out.
- **Bounds.** One item is at most 128 kB of JSON, the cache at most 400 items
  (the daily problem, the tags, one list per tag; when a new tag would pass
  the bound, the topic list asked for longest ago is dropped), and
  at most 10,000 problems are known by slug.
- **A topic's list** is one request of 50 problems; there is no paging.
  Paid-only problems are dropped before storing. The route sends at most 20,
  marks the ones prepgap's catalogue has (those have prepgap's own hints) and
  adds your status for each. `?difficulty=` narrows what is shown from the
  stored 50; it is not sent to LeetCode, so a topic costs one request a day
  whatever is asked. A problem from such a list (or the daily problem) can be
  given a status like a catalogue problem: the slug must match the slug form
  and be one a cached answer has named. It then counts in "Solved here", and
  is in the export and deleted with the account like any other status.
- **The tag list** also extends the names the goal form recognises: a topic
  that LeetCode has as a tag is not asked about and is saved in LeetCode's
  spelling. No weight or target of a preset topic changes. Its slugs are
  used for the "All on LeetCode" links; without one the slug is derived from
  the name as before. Which names that adds depends on what the server
  holds, so the report lists them (`lc_topic_names`, empty while only the
  seed is held) and the goal form shows them under "Topic names prepgap
  recognises"; after a save the topic box shows the saved spelling.
- **The seed** `data/leetcode_tags.json` is not a copy of LeetCode's list:
  it holds the topic names prepgap already used, each with the slug derived
  from the name, and a test rebuilds it from those sources.

What is not known: this address is the one LeetCode's own pages use,
not a documented public API, and LeetCode publishes no terms for it that this
project has read as permitting the calls. It may change shape, refuse
requests from a hosting provider, or stop answering; the paste is the
fallback for the counts, and the lists are simply left out. Nobody has
checked whether LeetCode answers the production host. The owner tried the
queries by hand once; the import query exactly as `leetcode.py` writes it
(the counts and the submissions in one text, with `$limit: Int!`) was
assembled for this code and has not been sent to LeetCode by it. An unknown username is assumed to come back as
`"matchedUser": null`; that shape was not checked either. The slugs in the
seed are derived, not read from LeetCode.

Everything else is text you paste and links you open yourself. The
phrase "the no-request rule" further down means that: no LeetCode page,
problem statement, hint or solution is ever requested, so nothing written
here about LeetCode's pages or colours was checked against the site by this
project.

### Practice: the daily problem and more problems

Both come from the shared copies above, through prepgap's own server. The
browser never contacts leetcode.com; a title or a tag name from LeetCode is
put on the page as text, and every problem link is built by the page from a
slug that matches `^[a-z0-9-]{1,120}$` onto `https://leetcode.com/problems/<slug>/`
(a problem whose slug does not match is left out).

- **How the screen is laid out.** Today's problem is the one inverted block
  (the "plate"): its title, its three hints stepping down, then "Open on
  LeetCode" and the status control. Beside it, in this order in the markup,
  are LeetCode's daily problem and "Solved here" (its first six rows and
  "Show all N" when there are more than eight); below are the queue, one
  group per topic and two groups side by side on a wide screen, and
  Codeforces. The grid only sets widths: nothing is reordered, so the
  keyboard meets things in the order they are read. A queue row shows the
  title, "Attempting" where that is its status, marks for opened hints only
  when one was opened (with the count in words for a screen reader), and the
  difficulty. Sentences that explain rather than instruct are behind
  labelled disclosures ("Why this one", "What prepgap records", "Not picked
  for you", "Not everything you solved", "About these picks"); none was
  removed. A topic that was not in the counts says "not listed by LeetCode"
  (or "not in your paste") beside its 0, in the heading of its group.
  Codeforces is one more disclosure at the foot ("Codeforces picks") until
  it is opened or holds a synced result.
  The sizes and counts are pure functions in `app.js`, run under node in
  `tests/practice_harness.js`; the markup guards are in
  `tests/test_practice.py`.
- **"Today's problem" and "LeetCode's daily problem" are different things**
  and the page says so in each block's disclosure: the first is picked by prepgap from its
  own list for the first topic in Fix first that it has a problem for
  (Fix first is ordered by priority, weight times the share still missing,
  not by the number of problems missing), and stays the first card; the second is the one problem LeetCode picks a day for
  everyone. Its card shows the date (UTC), the difficulty mark, the title as
  a link, the tags, a status control, and one sentence that relates it to
  your goal from numbers the report already has ("One of your gaps: Graph is
  in your goal and under target (0 of 15 solved)." or "Not one of your gaps,
  but good practice: ..."). Where the sentence names gaps, the same topics
  and counts are drawn as a short list ("In 2 of your gaps", "Graph 0 / 15")
  and the sentence is kept for screen readers only, so nothing is said
  twice. It is asked for once per UTC day per open page
  (`GET /api/me/leetcode/daily`) and the card is absent, with no message,
  when the server has no copy, the request fails or the switch is off. A
  copy that still names an earlier day says so.
- **"More"** (named "More problems on this topic: <topic>" for a screen
  reader) is a button under each topic group whose
  name is a known one (not a custom topic). Nothing is requested until it is pressed
  (`GET /api/me/leetcode/problems?topic=...`); then up to 20 rows appear,
  each with difficulty mark, title link, tags and the usual To do /
  Attempting / Solved control, under the line "Links only: prepgap has
  hints only where a row says so. Problems that need a paid LeetCode
  subscription are left out." A problem that is already in your queue is not repeated: its row has
  "Go to its hints", which moves to that row. A Difficulty select (All, Easy,
  Medium, Hard) asks the server again; LeetCode is not asked again for it.
  The result is announced in the page's status region and focus moves to the
  list's heading. After the last row "Close this list" closes it and puts
  focus back on the button; at 560 px and narrower a list of more than ten
  rows shows its first eight and "Show the other N" (no request for either).
  A list that is empty without a filter shows one sentence and no Difficulty
  select. When there is no list: "LeetCode's list is not available
  right now. The link above still opens the topic on LeetCode." with "Try
  again".
- **Switched off** (`PREPGAP_LEETCODE_IMPORT=off`), neither the card nor the
  buttons are drawn and neither route is called; a page that was open when
  the switch went off removes them on the first answer that says so.
- **Where it is tested.** The rules (the link, what an import says, what
  its Undo sets back, the sentence of the daily card) are pure functions in
  `app.js` and run under node in `tests/lists_harness.js`; the markup guards
  are in `tests/test_practice_lists.py`. The page itself is not executed by
  a test.
- **Gap rows carry `topic_url`** in the report: the "All on LeetCode" link
  with the slug LeetCode's tag list has for the topic (derived from the name
  when the list has none, `null` for a custom topic).

### The skills card

The card "Bring in your LeetCode skills" in Your plan has two ways in, in this
order:

- **Import by username, first.** One field, "Your LeetCode username", and one
  button, "Import from LeetCode" ("Refresh from LeetCode" once counts of your
  own are saved). The button on Overview is named the same way: "Refresh from
  LeetCode" only when a username is known and the counts on screen are your
  own, otherwise "Import from LeetCode". A pasted `leetcode.com/u/<name>/` address is reduced to the
  username; any other address is refused. The button shows that it is working,
  says so if the wait gets long, and then says how many topics were read and
  for which username. The Easy, Medium and Hard totals come with the answer.
  The username is not a password. It is sent to prepgap's server, which sends
  it to LeetCode; after an import that worked the server keeps it with the
  account as "the username of the last import" (it is in "Download your data"
  and is deleted with the account). This browser also keeps it in
  `localStorage` (`prepgap-lc-user`) next to the name of the prepgap account
  that typed it, shown to that account only, and removed on sign-out, on
  account deletion, and as soon as a different prepgap account signs in on
  the same browser. If a session ends without a sign-out (the tab is closed,
  the session runs out), the entry, account name included, stays in the
  browser's storage until one of those happens.
- **Paste by hand, second.** "Paste it by hand instead" opens the paste box,
  the optional Easy / Medium / Hard boxes and "Save paste". It is closed by
  default. Where the server has the import switched off, the import is not
  shown and the paste is open from the start; the sentences of the app that
  speak of an import or of the username box are left out there too. The
  landing page is served before sign-in and describes the default
  configuration, with the import on: it is not changed by the switch.
- **The steps appear when an import fails.** The six numbered steps (open your
  profile, look for the heading Skills, press every "Show more", select all
  three groups, copy, paste), the phone case and the cropped screenshot of the
  Skills panel sit behind "Show me where to find it" and are closed by
  default for everyone. When an import fails the card shows the server's
  reason and what to do next (an unknown username: check the spelling, with a
  link to LeetCode; refused, no answer or an answer the app cannot read: the
  steps for pasting; a limit: how long until the next import), opens the paste
  by hand and the steps, and moves the keyboard there. A wait is not a failed
  import and opens nothing: the minute between two imports, and any limit
  reached while counts of your own are already saved, are said in one line
  where you are (the card's status line, or a toast on Overview) with how
  long is left. A person who opens the
  paste by hand on their own can open the steps too; that is their choice.
  The screenshot shows the owner's own LeetCode profile; prepgap is not
  affiliated with LeetCode.
- **What an import marked, and one Undo.** After an import the card says
  which problems it marked: "3 problems marked Solved from your recent
  LeetCode submissions: A, B, C." (five titles at most, then "and N more"),
  with one Undo button and a note that prepgap sees only the recent accepted
  submissions the profile shows, 20 at most, and only problems it has in its
  own lists. On Overview the same sentence is in the toast, with the same
  Undo. Undo sets back exactly the problems that import marked and that are
  still marked by it (to Attempting if that is what they were, or if a hint
  was opened; otherwise To do); a problem you changed yourself in between is
  left alone. It is the ordinary status change, one `POST /api/me/progress`
  per problem; if some fail the card says how many were set back. Practice
  and "Solved here" are redrawn at once, and a row there says "marked by an
  import". An import that marks nothing new says nothing more. When the
  profile shows no recent submissions the card says so in one quiet line,
  once per account in a browser: "No recent submissions were visible on your
  LeetCode profile, so nothing was marked. LeetCode lets you hide them; you
  can still mark problems here." That it was said is kept in `localStorage`
  (`prepgap-lc-empty-said`, the prepgap account name only) and removed on
  sign-out and on account deletion; with storage blocked the line is shown
  once per page load instead.
- **A link out.** "Open LeetCode" goes to `https://leetcode.com/`; with a
  username in the box it becomes "Open my LeetCode profile",
  `https://leetcode.com/u/<username>/`. It is an ordinary link you open in a
  new tab; the page itself never contacts leetcode.com.
- **A note after a paste that may be incomplete.** This is about pastes only:
  an import lists every topic LeetCode has for the username, so the note is
  never shown after one. The paste is always saved
  as it is first. If the text still contains the words "Show more", a group
  was probably not expanded: the note says so, the guide opens again and the
  confirmation mentions it. If it only lacks one of the three group names, or
  fewer than 6 topics were read, that is just as often an honest small
  profile, so a quieter note under the box says that this is fine if it is
  all you have solved and points at the step to repeat if it is not; the
  guide stays closed. A group name in the middle of a line (line breaks lost
  on the way) gets the same quiet note, because the importer would keep such
  a topic with the group name in front of it.

What this rests on: the steps come from a description of the profile page by
someone who uses it. No LeetCode page is ever requested, so nobody checked them against
leetcode.com from this project, so they are worded loosely on purpose ("look
for the heading Skills") and may go stale if LeetCode changes its page. The
username rule (letters, digits, `_` and `-`, at most 40 characters) and the
limit of 6 topics are provisional guesses (`LC_NAME` and `FEW_TOPICS` in
`app.js`); a real username outside the rule is refused, and the plain "Open
LeetCode" link still works for it. Nobody here knows whether LeetCode shows
a group's heading when you have solved nothing in that group, which is one
reason a missing group name only gets the quiet note. The rules, and where
the username is kept, run under node in `tests/guide_harness.js`.
The catalog (`data/catalog/*.json`) stores only titles, slugs, difficulty and
topic labels. Problem statements, editorials and official hints are not
copied; the hints are original wording written for this project.

### Difficulty colours

Easy, Medium and Hard are shown in the colour family people know from
LeetCode: a green-teal, an amber and a red-pink. The values were chosen for
this project and tuned for contrast; they were not read from LeetCode's site
(the no-request rule) and are not claimed to match it.

- **Where.** The difficulty mark on a problem (today's problem, the hint
  cards, the Practice rows, Solved here, and the example problem on the
  landing page) and the three Difficulty rows on Overview (one bar per level,
  the longest for the largest count). Nowhere else: no coloured rows,
  headings or numbers.
- **Never colour alone.** A mark is a small round dot plus the word. Each
  Overview row has the word and the count next to its bar, and a sentence
  for screen readers. A count above 0 always gets a bar wide
  enough to see (`levelBars` and `barSegments` in `app.js`), so a very small
  count is drawn a little wider than its true proportion; the numbers are exact.
  The three colours do not reach 3:1 against
  each other, and Easy and Hard are close for some red-green colour
  blindness, so the words and the gap carry the meaning.
- **Tokens.** `--diff-easy`, `--diff-medium`, `--diff-hard` fill a dot or a
  bar segment (3:1 or more on every ground they sit on);
  `--diff-easy-ink`, `--diff-medium-ink`, `--diff-hard-ink` are for the word
  (4.5:1 or more). Both sets are darker in the light theme, where a bright
  amber cannot reach 3:1 on white. `tests/test_levels.py` works the ratios
  out from `tokens.css` and fails if an edit breaks one.
- **One helper.** `levelMark` in `app.js` draws every difficulty; the landing
  page's fixed example uses the same `lvl-*` classes. A difficulty that is
  not one of the three is shown as its word in the neutral colour.
- **Not errors.** Hard's red-pink is close to the red used for error
  messages. The two never share a shape: a difficulty is a dot and one word,
  an error is a sentence.

## How the gap score works

```
gap      = 1 - min(1, solved / target)
priority = weight * gap
```

`weight` (1-5) and `target` come from the goal (`prepgap/goals.py`); `solved`
comes from your last import or paste. Topics are sorted by priority.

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
- the paste guide's steps, its username rule and its "few topics" limit
  (see "The skills card");
- catalog slugs and difficulty labels, written from memory and never checked
  against leetcode.com (by the no-request rule). Click through before relying on them.

To edit: list topics under a company, change the timeline, set your own
target for a topic (below), or pass your own goal as JSON on the command line
(`--goal-file`, `{"Topic": [weight, target]}`).

### Your own target for a topic

In **Your plan**, the Targets card has one number box per goal topic. Type a
number and press Enter (or leave the box): it is saved at once and replaces
the estimate for that topic. Reset, or an empty box, returns the topic to the
estimate; "Reset all to estimates" does so for every topic. What happened to a
row (saved, refused, not confirmed) is written under that row. A number whose
save failed stays in its box, marked, until that row is saved (Enter tries
again), reset or left with Escape; saving another row does not touch it.

- The number you set replaces the **target only**. The weight stays, so a
  company topic still gains its point.
- It is used as typed: not scaled by the weeks left and not raised to the
  floor of 3 that scaled estimates have. Changing the weeks moves the
  estimates and leaves your numbers alone.
- Only a topic that is in your goal can be edited (a preset topic, or one you
  listed under a company). When a topic leaves the goal, because the role
  changed or the company topic was removed, its edited target is removed with
  it and the "Goal saved" message names it. It does not come back if the
  topic does.
- Lowering a target raises "of target covered" without any new solve. That is
  what the number means, but it is not progress.
- A whole number from 1 to 500, and at most 100 edited targets per account.
  Both limits are provisional guesses (`goals.TARGET_MAX`,
  `goals.MAX_TARGET_OVERRIDES`).
- Stored inside the profile row (`"targets": {"Graph": 20}`), so it needs no
  schema change and is deleted with the account. Routes:
  `POST /api/me/targets` with `{"topic": "Graph", "target": 20}` (or
  `"target": null` to reset one) and `POST /api/me/targets/reset` with `{}`.
  In the report each gap row carries `estimate` and `edited`.

Not built: editing a **weight**, and removing a topic from the goal (a target
of 0 is refused).

### Progress over time

Every import and every paste is kept as one saved set of counts (the newest
200 per account; "paste" below means either). The Overview compares the
first saved day with the latest one in three places: the part of the
0-to-target scale that was added since the first day, the squares of the gap
map that were covered since then (both in the one signal colour, and both in
words next to the drawing), and the section "Since <date>", which splits the
added topic counts into what filled a gap, what went to topics already past
target and what went to topics outside the goal. There is no line chart.

- **Scored against the goal as it is today.** The goal a paste was saved
  under is not stored, so every day is re-scored with the current role,
  weeks, company topics and edited targets, by the same function as the
  report. Changing the goal changes every day's number together; it never
  shows as progress. The cost is that the page does not show what the report
  said on that day.
- **One reading per UTC day.** Several pastes on a day count as the last one,
  so a paste that was corrected a few minutes later is not a drop. A paste
  late in the evening east or west of UTC can land on the neighbouring day.
- **Counts can go down.** A paste with a collapsed "Show more" has fewer
  topics, and a missing goal topic counts as 0. The table of saved days says
  how many goal topics a day was missing, and when the first and last day did
  not include the same goal topics the section says that part of the change
  may be the paste, not solving.
- **Topic counts, not problems.** One problem counts toward several topics,
  and the split says so with its numbers.
- **One square is not always one problem.** The gap map draws at most 40
  squares in a row. When a target is larger, one square stands for 2, 5, 10
  or 20 problems, the page says which, and a part-covered square stays empty
  so nothing is overstated. The counts beside each row are exact.
- **No forecast.** The plan stores the weeks but no start date, so there is no
  deadline to draw a pace against, and none is drawn.
- With one day of data the section is not shown and a sentence under the
  scale says a change shows once you import or paste on a later day (one
  reading is kept per UTC day). At most the newest 90 days with a
  paste are returned and at most 30 changed topics listed; both are
  provisional guesses (`history.MAX_POINTS`, `history.MAX_MOVED`).
- The saved days are also a table, and so are the goal topics whose count
  changed (first day, last day, target), in the disclosure under the gap map
  ("What stands out, saved days and how this is scored").
- The split bar has three parts over one total, the topic counts added: what
  filled a gap, what went past target, and what went outside the goal. The
  sentence above it names that total and leads with the largest part.

Route: `GET /api/me/history` (no parameters; the user comes from the session).
It needs no schema change.

## Run

```
pip install -r requirements.txt
python3 -m prepgap serve              # http://127.0.0.1:8000
python3 -m prepgap serve --port 8765
PREPGAP_DB=/path/to/file.db python3 -m prepgap serve   # default ./prepgap.db
PREPGAP_ENV=production python3 -m prepgap serve        # only behind an HTTPS proxy, see below
DATABASE_URL=postgresql://... python3 -m prepgap serve # Postgres instead of the SQLite file
```

It is deployed as a Render web service (`render.yaml`) with a Neon Postgres
database; `.env.example` lists every setting.

Open the page, choose "Create account", and pick a username and a password.
The server still binds to 127.0.0.1 by default. For anything reachable by
other people, put a reverse proxy that terminates HTTPS in front of it and set
`PREPGAP_ENV=production`: session cookies are then marked `Secure` (and named
with the `__Host-` prefix) and a `Strict-Transport-Security` header is sent.
Without HTTPS, passwords and session cookies cross the network in clear text.
No secret is needed for password accounts: there is no signing key, because
sessions are random tokens looked up in the database. The only secrets are the
optional provider client secrets (see "Sign-in providers").

The original command-line report still works and needs no dependencies:

```
python3 -m prepgap data/skills_sample.txt
python3 -m prepgap data/skills_sample.txt --goal backend --top 4
```

Tests (standard library `unittest`; no network is used; SQLite):

```
python3 -m unittest discover -s tests
```

One test (`tests/test_net_js.py`) runs the page's request layer under `node`
with a fake clock. Without `node` it is skipped; when the `CI` variable is set,
a missing `node` is a failure instead, so a pipeline cannot skip it unnoticed.

The same command runs on GitHub Actions for every pull request and every push
to `main` (`.github/workflows/ci.yml`; the badge at the top shows the result
for `main`). That run uses SQLite only, so Postgres is still checked by hand as
described next. A red run does not stop a deploy by itself: Render deploys what
is pushed to `main` unless it is set to wait for checks.

The same suite can be pointed at a Postgres server you run yourself (each test
gets its own schema and drops it afterwards; use a throwaway database):

```
PREPGAP_TEST_DATABASE_URL=postgresql://user@127.0.0.1:5432/prepgap_test python3 -m unittest discover -s tests
```

## Why the first load can be slow

The live service runs on Render's free plan, which stops a service that has
had no visitors for a while (said to be 15 minutes; not checked against
Render's documentation) and starts it
again on the next request. The database (Neon) suspends in a similar way. The
first request after such a pause takes far longer than usual, or is answered
by Render's proxy before the app is up. No code in the page can remove this:
only a paid instance or an outside request that keeps the service awake can,
and neither is set up (see "Limitations").

What the page does instead (`prepgap/static/net.js`, used by `app.js`):

- **Every request has a time limit.** An attempt that is retried may take 20
  seconds; one that is sent once may take 75.
- **Reads are retried, writes are not.** A GET is asked again after 1, 2, 4,
  8, 8, ... seconds (the server's `Retry-After` is used when it sends one, up
  to 10 seconds) for at most 75 seconds in all. A POST is sent once, because a
  repeat could create a second account or save twice. The one exception is
  starting a Google or GitHub sign-in, which changes nothing when repeated.
- **A wait is explained after 4 seconds**, in a status line that screen
  readers announce once: "The server is slow to answer. It sleeps when nobody
  has used it for a while, and waking it can take up to a minute." There is no
  progress percentage, because nobody knows how long a wake takes.
- **A failure is a sentence.** The proxy's "Bad Gateway" is never shown. The
  page says whether you are offline, whether the server did not answer, or
  what our own server gave as the reason.
- **A lost reply is not called a failure.** If the answer to a sign-in or
  sign-up never arrives, the page asks the server who is signed in before it
  says anything. A save whose answer was lost is reported as "could not
  confirm", and what you typed stays in the form.
- **The landing page is never replaced by an error.** Only a browser that was
  signed in last time waits behind the loader.
- **The database is woken early.** A first visit sends one request to
  `/healthz`, and so does the first key press or pointer press in a tab that
  has had no answer from the server for ten minutes.
- **Offline is shown as a state**: a line that stays until the connection is
  back. Reads wait for the connection; writes fail at once, unsent.

All of these numbers are provisional: they were chosen from one description of
the host's behaviour, not measured on the live service. The very first visit
to a sleeping service still shows a blank browser tab until the page itself
arrives, because the page comes from the same service.

## Layout

| File | Role |
| --- | --- |
| `prepgap/importer.py` | parses the pasted Skills panel |
| `prepgap/goals.py` | role presets, `Profile`, `base_goal` (the estimates), `build_goal` (with the targets a user set) |
| `prepgap/report.py` | gap scoring |
| `prepgap/history.py` | the saved pastes as a timeline: one point per day, scored against the current goal |
| `prepgap/insights.py` | rule-based insights |
| `prepgap/catalog.py`, `data/catalog/` | curated problems and original hints |
| `prepgap/cf.py` | Codeforces official API and per-tag statistics |
| `prepgap/leetcode.py` | everything asked of LeetCode: the four fixed requests and the checks on their answers (see "What prepgap asks LeetCode") |
| `prepgap/lccache.py` | the shared copy of the daily problem, topic lists and tags: when a copy is old, who may renew it, what happens after a failure |
| `prepgap/tags.py`, `data/leetcode_tags.json` | topic tag names and slugs: the shipped seed and the lookup from a typed name to a tag |
| `prepgap/store.py` | every query, written once (data, users, sessions, login-attempt log) |
| `prepgap/db.py` | the two engines behind the store: SQLite and Postgres (placeholders, ids, connections, errors) |
| `prepgap/migrations.py` | the numbered schema migrations and the runner that applies them at start-up |
| `prepgap/config.py` | production rules: required settings, host and port, proxy headers |
| `render.yaml` | Render Blueprint for the web service |
| `prepgap/auth.py` | password hashing, session tokens, username and password rules, throttle limits |
| `prepgap/oauth.py` | optional sign-in with Google or GitHub: configuration, state and PKCE, the token and userinfo calls |
| `.env.example` | the list of environment variables, with empty values |
| `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md` | terms of use, how to suggest or contribute, how to report a security problem |
| `CODE_OF_CONDUCT.md`, `SUPPORT.md`, `.github/` | expected behaviour, where to get help, issue and pull request forms, and the workflow that runs the tests on every pull request |
| `prepgap/web.py` | FastAPI app: routes, the session dependency, CSRF check, security headers |
| `prepgap/static/net.js` | the page's request layer: time limits, retries for reads, one attempt for writes, and the wording of failures (see "Why the first load can be slow") |
| `prepgap/static/index.html`, `app.js`, `landing.js`, `theme.js`, `tokens.css`, `ui.css`, `landing.css`, `app.css` | the single page: a landing page when signed out and the app (Overview, Focus, Practice, Your plan) when signed in; script and style are separate files so the Content-Security-Policy needs no `'unsafe-inline'` |
| `prepgap/static/fonts/` | the self-hosted typeface (Archivo, for the whole page, SIL OFL 1.1) and its licence |

## Accounts and security

**The model.** An account is a username (3-32 characters of `a-z 0-9 _ -`,
stored lowercased) and a password (10-256 characters, no composition rules).
Nothing else is collected. Every data route is `/api/me/...` and takes the
user from the session cookie only; rows are keyed by the numeric account id,
which never appears in a URL or request body, so one account has no way to
name another's rows.

| Concern | What the code does | Where |
| --- | --- | --- |
| Password storage | scrypt, N=2^15, r=8, p=3, 16-byte salt per user, stored as `scrypt$N$r$p$salt$hash` so parameters can be raised later; constant-time comparison | `auth.py` |
| Username probing | the login answer and its hashing cost are the same for an unknown user and a wrong password | `auth.py`, `web.py` |
| Guessing | per 15 minutes: 5 failures per username from one client address, 50 per username from all addresses together, 30 per address across usernames, then 429 with `Retry-After`. Each attempt is recorded BEFORE the password hash, in the same transaction as the check, so a parallel burst cannot outrun the count. Counters live in the database | `web.py` `login`, `reserve`; `store.py` `reserve_events` |
| Cost of a request | request bodies over 64 kB are refused (413) before they are read; every login attempt, right or wrong, counts toward 60 per address per 15 minutes; at most 12 password hashes run or wait at once (others get 503); at most 10 live sessions per account | `web.py` `BodyLimit`, `auth.py` |
| Error replies | a 422 names the field and the problem but never repeats the input; an unhandled error is a fixed 500 with the same security headers, logged by type and code path without its message | `web.py` `invalid_body`, `guard` |
| Sessions | 256-bit random token in a cookie (`HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` in production); only its SHA-256 is stored; fixed 14-day life; a new token at every sign-in; sign-out deletes the row | `web.py`, `store.py` |
| CSRF | `SameSite=Lax`, plus an Origin/Referer check against the request host, plus a required `application/json` content type on every write | `web.py` `csrf_problem` |
| XSS | no `innerHTML` with user or server text; CSP `script-src 'self'` with no inline script or style | `app.js`, `web.py` `CSP` |
| Other headers | `frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, HSTS in production, `Cache-Control: no-store` on `/api` | `web.py` `guard` |
| Deleting data | "Delete account" asks for the password again (or, for an account with no password, the typed username) and removes the user, every data row, every session and every provider link in one transaction | `store.py` `delete_user` |
| Provider sign-in | off until configured; started only by a same-origin POST from the page; random `state` in a 10-minute `HttpOnly` cookie (`__Host-` prefix in production, so no other host can plant it), compared in constant time, single use; PKCE S256 for Google; callback URL from `PREPGAP_BASE_URL`, never from `Host`; accounts found by (provider, provider user id) only, never by email; fixed redirect targets | `oauth.py`, `web.py` `oauth_callback` |

**Limits, stated plainly.**

- **No password reset.** There is no email address on an account, so a
  forgotten password cannot be recovered; the account and its data are lost.
  The sign-in form says so. Use a password manager.
- **The username lock can still be used against you, with more effort.** Five
  failures lock a username only for the address they came from, so one
  stranger no longer locks you out (and cannot block "Delete account", which
  has its own counter). But 50 failures from several addresses together lock
  the username for everyone for 15 minutes; about ten cooperating addresses
  can do that. The other side of the same trade: guessing spread over many
  addresses gets up to 50 tries per 15 minutes instead of 5. That is the
  accepted price of stopping unlimited guessing without CAPTCHAs or email.
- **Limits can refuse honest people.** A login that is still being hashed
  holds its failure slots, the hash queue answers 503 when full, signing in
  on an eleventh device ends the oldest session, and attempts that end in
  "username taken" count toward the signup limit.
- **Signup shows whether a username is taken** (a clear 409). Without email
  there is no way to hide that; the login form stays generic.
- **Address-based limits are coarse.** People behind one NAT share a limit,
  and one person with many addresses (an IPv6 range, a botnet) has many
  limits. Behind a reverse proxy the address comes from `X-Forwarded-For`,
  read from the right (see "Limitations"). The numbers (5, 50, 30, 60 logins,
  20 signups per hour, 10 Codeforces syncs) are provisional.
- **Not built:** email verification, two-factor login, a check of passwords
  against breach lists, changing a password or username, a "sign out
  everywhere" button, an audit log, encryption of the SQLite file at rest.
- **On `http://localhost` cookies are not separated by port.** A page served
  from another local port can set this app's cookies, including the `state`
  cookie of a provider sign-in. The `__Host-` prefix that prevents this needs
  HTTPS, so it applies in production only. Do not run untrusted local web
  servers next to a development copy.
- **TLS is not provided by the app.** See "Run".
- **Not reviewed by a security professional.** The tests in
  `tests/test_auth.py` and `tests/test_hardening.py` (one class per audit finding) check the behaviours listed above; they do not prove
  the absence of other flaws.
- **Data from before accounts existed is not migrated.** Rows saved under the
  old free-text labels stay in the file but no account can reach them. Start
  with a fresh database file, or delete the old one.

## Sign-in providers

"Continue with Google" and "Continue with GitHub" are **off by default**. The
buttons appear only when the server has the settings below; without them the
page shows the username-and-password form alone.

> **Not tested against the real providers.** No Google or GitHub credentials
> exist for this project yet, so the real round trip has **not** been run. The
> tests in `tests/test_oauth.py` use an in-process fake provider. Expect to
> fix something on the first real attempt, and try it with a throwaway account.

**1. Decide the base URL.** This is the public address of the app, scheme and
host only: `https://prepgap.onrender.com` when deployed, or
`http://localhost:8000` on your own machine. It must be `https` except for
`localhost` / `127.0.0.1`. The two callback URLs are built from it:

```
<base>/api/auth/google/callback
<base>/api/auth/github/callback
```

They must match what you register character for character (scheme, host,
port, no trailing slash). Open the app at that same address: the sign-in
cookie is tied to the host, so starting at `127.0.0.1` with a base URL of
`localhost` ends in "that sign-in attempt expired".

**2. Register with Google.** Google Cloud console > APIs & Services >
Credentials > Create credentials > OAuth client ID. (A new project is first
asked to fill in the OAuth consent screen.) Application type: **Web
application**. Under "Authorized redirect URIs" add
`<base>/api/auth/google/callback`. Copy the client ID and the client secret.

**3. Register with GitHub.** GitHub > Settings > Developer settings > OAuth
Apps > New OAuth App. "Homepage URL": `<base>`. "Authorization callback URL":
`<base>/api/auth/github/callback`. Create it, then "Generate a new client
secret". Copy the client ID and the secret. (An OAuth App, not a GitHub App.)

**4. Set the environment variables.** The app reads them from the process
environment only. It does not load `.env` files (no extra dependency), so
either export them in the shell that starts the server:

```
export PREPGAP_BASE_URL=http://localhost:8000
export GOOGLE_CLIENT_ID=...        # from step 2
export GOOGLE_CLIENT_SECRET=...
export GITHUB_CLIENT_ID=...        # from step 3
export GITHUB_CLIENT_SECRET=...
python3 -m prepgap serve
```

or enter the same names in your host's settings page (on Render: the
service's "Environment" tab), together with `PREPGAP_ENV=production`.
`.env.example` lists every variable with empty values. The two
`*_CLIENT_SECRET` values are secrets: never commit them (`.env` is in
`.gitignore`), never paste them into an issue or a chat.

A provider is switched on only when **both** of its values **and**
`PREPGAP_BASE_URL` are set. You can configure one provider and leave the
other off. If the base URL is missing or malformed, the server logs one
warning at start-up (provider names only) and keeps both off.
`GET /api/auth/providers` shows what the server decided.

**What happens on sign-in.** The first sign-in with a provider account
creates a prepgap account with a username made from your provider login or
display name (`Asha Rao` becomes `asha-rao`; a number is added if the name is
taken) and no password. Later sign-ins with the same provider account reach
the same prepgap account. What is stored: the provider's name, its numeric
id for you and the address of your profile picture (it is shown as the account
icon, is part of the data download and is deleted with the account). Not
stored: your email, your provider access token (used once to ask "who is
this?", then dropped), anything else from your profile.

**Limits of this part.**

- **Accounts are never joined.** Google and GitHub sign-ins are two separate
  prepgap accounts even with the same email, and neither is joined to a
  password account. This is deliberate: matching by email would let anyone
  who can get that email shown at a provider take over the account. The cost:
  there is no "link another sign-in method" yet, and no way to add a password
  to a provider account.
- **Losing the provider account loses the prepgap account.** There is no
  other way in.
- **Deleting a provider account** asks you to type the username. That guards
  against a stray click; it is not a second proof of identity the way the
  password is.
- **Google's ID token is not read.** The user id comes from Google's userinfo
  endpoint over TLS, which avoids hand-written token validation.
- **PKCE is sent to Google only**, as specified for this project. The client
  secret and `state` protect the GitHub flow.
- **The limits are provisional:** 30 callbacks per client address per 15
  minutes (only callbacks that pass the `state` check are counted, so another
  website cannot use the budget up), and new provider accounts count toward
  the 20-signups-per-hour limit.
- **A sign-in is started by a POST from the page**, not by a link, so another
  site cannot send a visitor into the flow. If the callback arrives while a
  different account is signed in, the session is still replaced without a
  question; that case is not handled specially.
- **Signing out here does not sign you out of Google or GitHub**, and revoking
  the app at the provider does not end an existing prepgap session (14 days at most).

## Database

**Two engines, one set of queries.** With `DATABASE_URL` set the app uses
Postgres through psycopg 3; without it, a SQLite file (`PREPGAP_DB`, default
`./prepgap.db`). SQLite stays the default because local use and the tests then
need no server. Postgres is for deployment: a free web host wipes its disk on
every restart, so a SQLite file there would lose every account.

`store.py` holds each query once. `db.py` holds only what differs:

| Difference | SQLite | Postgres | Where it is handled |
| --- | --- | --- | --- |
| Placeholders | `?` | `%s` | queries are written with `?`; `db.to_format_style` rewrites them |
| Auto ids | `INTEGER PRIMARY KEY AUTOINCREMENT` | `BIGINT GENERATED ALWAYS AS IDENTITY` | `{autoid}` in a migration |
| Schema changes | one transaction after `BEGIN IMMEDIATE` | one transaction under `pg_advisory_xact_lock` | `schema_change` on each adapter |
| Connections | one, behind a lock | a few short-lived ones, replaced when dropped | `db.Sqlite`, `db.Postgres` |
| Errors | `sqlite3.IntegrityError` | `psycopg.IntegrityError`, `OperationalError` | both become `db.IntegrityError` / `db.Unavailable` |
| Upsert | `ON CONFLICT ... DO UPDATE` | the same text | nothing to do |
| Id of a new row | `RETURNING id` | the same text | nothing to do |
| Timestamps | text or integer made in Python | the same | nothing to do: no engine date functions are used |

Two details that are easy to trip over:

- `user` is a reserved word in Postgres (a bare `user` means "the role I am
  connected as", so `WHERE user = ...` runs without error and matches nothing).
  Every query writes the column as `"user"`.
- Values are always passed as parameters, on both engines. The placeholder
  rewrite changes the markers only.

**The schema is built by numbered migrations** (`prepgap/migrations.py`), applied
at every start before the app serves a request:

- A table, `schema_migrations`, records which versions a database has had.
  The app compares it with the list in the code and runs what is missing,
  oldest first. On a database that is up to date this is a handful of
  statements and changes nothing.
- Each migration runs in one transaction together with the row that records
  it. If a statement fails, the whole migration is undone, its version is not
  recorded, and the app does not start; the next start tries again from a
  clean state.
- The transaction holds a lock (`BEGIN IMMEDIATE` on SQLite, an advisory lock
  on Postgres), and the recorded versions are read inside it. Two processes
  starting together therefore take turns: one applies the migration, the other
  finds it done.
- Version 1, "baseline", is the set of tables the app used to create at every
  start with `CREATE TABLE IF NOT EXISTS`. On a database from before
  migrations existed it finds every table already there, creates nothing, and
  is recorded. No existing row is read, changed or deleted by it.
- A database that records a version the code does not know is **refused**:
  the app stops with "This database is at schema version N; this code knows
  versions up to M" and changes nothing. So after a migration has run,
  **rolling the code back to a build that has this check but not that
  migration does not work**; the fix has to be a newer build. (A refused start
  never answers `/healthz`, so a host that waits for the health check before
  switching traffic, as Render's deploys are documented to, should keep the
  previous instance serving. That has not been tried on the live service.)
- **Builds from before migrations existed have no such check.** The check
  arrived with the migration runner (commit `76dba25`); a build older than
  that does not look at the version at all. Tried on SQLite only, with the
  store of commit `8927379` (a build without migrations): it opened a
  version-2 database without an error and deleted an account. Its account
  deletion does not know the `cf_sync` table, so **an account deleted by that
  build leaves its stored Codeforces sync row behind** (the user row was gone,
  the `cf_sync` row was still there). This can happen after a rollback to such
  a build, or while it is still serving during the deploy that first brings
  migration 2. The row is not shown to anyone (account ids are never reused),
  but it is not deleted either, and nothing cleans it up at start-up yet:
  remove such rows by hand (`cf_sync` rows whose `user` is no longer an id in
  `users`). This is a known gap.

Migrations must be additive (a new table, a nullable column, or a `NOT NULL`
column with a constant default), because during a deploy the old build keeps
serving after the new one has migrated. For the same reason every `INSERT` in
`store.py` names its columns. The rules for writing one, and the SQL that both
engines accept, are in the docstring of `prepgap/migrations.py`; a test pins
the baseline so that it is never edited after the fact.

What this does **not** do:

- **No backups.** Nothing exports or backs up the data, and there is no "down"
  migration. Before deploying a migration that touches existing tables, take a
  backup by hand (on Neon: a branch or a snapshot).
- Only version numbers are tracked. A change made to a database by hand is
  not detected.
- Migration 2 (`cf-sync`, a new table for the last Codeforces sync) is the
  first one after the baseline. It creates a table and alters none. Once it
  has run, a build that has the version check but not this migration refuses
  to start on that database; the build from before migrations existed still
  starts, and does not delete `cf_sync` rows with an account (see above). So
  take the backup first.
- Migration 3 (`lc-import`, a new table noting the last import by LeetCode
  username: the username, the time, and which skills row it stored) is the
  same kind: it creates a table and alters none, and the same two cautions
  apply (an older build with the version check refuses to start after it; a
  build from before migrations existed would leave an `lc_import` row behind
  when it deletes an account). No migration that alters an existing table
  has been run against the deployed database. Adding a column to a table that
  holds rows is covered by tests (always on SQLite; on Postgres when the suite
  is pointed at a server, see "Run").
- Migration 4 (`lc-cache`) adds two tables that hold nobody's data: `lc_cache`
  (the shared copy of the daily problem, each topic's list and the tags) and
  `lc_problem` (every problem those lists named, by slug). Neither has a user
  column, so neither is part of the export or of account deletion. Migration
  5 (`lc-marked`) adds the per-user table of "solved" marks an import made.
  Both create tables and alter none, and the same two cautions apply: an
  older build with the version check refuses to start after them, and a build
  from before migrations existed would leave `lc_marked` rows behind when it
  deletes an account.
- Migrations 6 (`lc-backoff`) and 7 (`lc-marked-undone`) are the first that
  alter tables which may hold rows: 6 adds `failures` and `hold` to
  `lc_cache` (how long LeetCode is left alone after a failure), 7 adds
  `undone` to `lc_marked` (a mark you changed yourself is kept, flagged).
  Each is `ADD COLUMN ... NOT NULL DEFAULT 0`, so existing rows keep their
  values and a build from before them keeps reading and writing its own
  columns. Tested on SQLite with rows in both tables
  (`tests/test_migrations.py`). Not verified: these two on Postgres and
  against the deployed database; take the backup first.

**Connections to a hosted Postgres drop.** Neon suspends an idle database
after 5 minutes, and every open connection dies with it. So `db.Postgres` keeps
at most 2 idle connections for at most 4 minutes, holds at most 5 at once, and
when the first statement of a transaction fails with a connection error it
opens a new connection and runs the transaction once more. A failure later in
a transaction is not retried, because it cannot know what was applied; the
request gets a 503 with a "try again" message. These numbers are provisional.
`psycopg_pool` is the maintained library for this and the better choice under
real traffic.

- Use Neon's **pooled** connection string (the host name contains `-pooler`).
  It goes through PgBouncer, which lets many short connections share a few
  database connections. Server-side prepared statements are switched off
  (`prepare_threshold=None`) because they do not survive that sharing.
- With `PREPGAP_ENV=production` the connection must use TLS: `sslmode=require`
  is added if the URL does not already ask for it or for something stricter.
  `require` encrypts but does not check the server's certificate;
  `sslmode=verify-full` in the URL does, and is kept if you set it.
- The database must use UTF8 encoding (Neon's default). Anything else is
  refused at start-up.

**What was tested.** The whole suite passes on SQLite (`python3 -m unittest
discover -s tests` prints the count). The suite as it stood when Postgres
support was added (251 tests then) also passed against a real local PostgreSQL
16.15 through the opt-in run above, including a TLS connection and a reconnect
after the server side was killed. The suite has grown since, and no Postgres
run of the later tests is recorded here: treat them as checked on SQLite only
until the opt-in run is repeated. Nothing has been run against Neon itself or
through PgBouncer.

`GET /healthz` answers `{"ok": true}` after one `SELECT 1`, or 503
`{"ok": false}`. It needs no session and gives no other information.

## Limitations

- **The client address in production.** On Render the login limits count by
  Cloudflare's `CF-Connecting-IP` header (`PREPGAP_CLIENT_IP_HEADER`), which
  Cloudflare refuses to let a client set. Checked on the live service on
  2026-12-22: a made-up address was ignored and two networks were counted
  separately. On another host the address comes from `X-Forwarded-For`,
  counted `PREPGAP_TRUSTED_PROXY_HOPS` entries from the right; that number
  must be checked there. Outside production the header is ignored.
- **No backups, and migrations only go forward.** Nothing backs up the
  database; "Download your data" is one user's own copy, and nothing reads
  such a file back in. Schema changes are applied by numbered migrations at start-up (see
  "Database" above); there is no way to undo one except a newer build or a
  backup taken by hand beforehand.

- **The first load after a quiet period is slow, and nothing keeps the server
  awake.** See "Why the first load can be slow". The page explains the wait
  and retries; it does not shorten it. A request from outside every few
  minutes would, but it would also use up the free plan's monthly hours and
  keep the database running around the clock, so it is left for the owner to
  decide. The waiting behaviour was tried in a browser against simulated
  delays and failures, never against the real host.
- **Accounts are deliberately minimal.** See "Accounts and security" below:
  no email, so **no password reset**; no second factor; no admin tools.
  Provider sign-in is untested against the real Google and GitHub.
- **A topic missing from your paste is scored as 0.** The Skills panel hides
  topics behind "Show more", so "missing" is not "never solved". The gap table
  marks such rows and the insight says they "are not in your paste, so they
  are counted as 0", but the gap and priority numbers still use 0. After an
  import the same rows read "not listed by LeetCode": the answer did not hold
  that topic, and whether LeetCode leaves out topics with nothing solved was
  not checked.
- **Topic rows overlap.** One binary-tree problem counts toward Tree, Binary
  Tree and DFS or BFS, so those rows rise and fall together and the table
  overstates how much separate work is outstanding. The practice list gives
  those four topics a single slot (a hand-chosen grouping); the gap table
  itself is not corrected. For the same reason shares are shares of
  topic counts, not of problems.
- **Insights are rules with hand-picked thresholds**, not statistics. Minimum
  sample sizes stop the worst cases (a share computed from one solve), but
  they are provisional too.
- **"Solved" is a click or an import's mark, and hint use is a click.**
  Nothing checks that a problem you marked solved here was accepted on
  LeetCode, or that a hint was read. An import marks only what it finds among
  the recent accepted submissions a profile shows (20 at most, none when they
  are hidden), so "Solved here" is never the full list of what you solved.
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
- A target can be set per topic in the web page (see "Your own target for a
  topic"); a weight cannot, only through company topics or `--goal-file` in
  the CLI. A topic cannot be removed from a goal.
- Two saves of the same profile are made one after another by the database
  only on Postgres and inside one server process on SQLite. Two processes
  sharing one SQLite file could still overwrite each other's change.
- The catalog has 126 problems whose primary topics are the 21 `sde-general`
  topics. Prefix Sum, Sorting, Shortest Path, Design and Queue are covered only
  by tags on those problems (one to five each). Math, Number Theory,
  Combinatorics, Segment Tree and Database have no curated problems: they get
  the LeetCode topic link only.
- The Codeforces sync downloads a handle's whole submission history in one
  request, with no paging, retry or caching.

## Roadmap

1. Accounts: done (username and password, see "Accounts and security").
   Sign-in with Google or GitHub is written but **untested against the real
   providers** (see "Sign-in providers"). Next: run that round trip with real
   credentials, linking a second sign-in method, and changing a password.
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
4. Per-topic target editing: done (see "Your own target for a topic").
   Next: editing a weight, and removing a topic from the goal.
5. Skills history view: done (see "Progress over time"). Next: store the
   goal with each paste, so a day can also be shown as it was scored then, and
   a start date for the plan, without which no pace can be drawn.
6. Catalog entries for the topics the other presets add.
7. Backups: a scheduled export, and a backup step before each schema migration
   (migrations themselves exist, see "Database").

## Licence and contributing

Copyright 2026 Abhinesh Gangwar.

prepgap is free to use, and feature suggestions and contributions are welcome
(see [CONTRIBUTING.md](CONTRIBUTING.md)). It is not open source. The code is
licensed under the [PolyForm Strict License 1.0.0](LICENSE): non-commercial
use is allowed; redistributing it or publishing modified versions is not.
`CONTRIBUTING.md` adds the permission needed to prepare a contribution.

The Archivo typeface in `prepgap/static/fonts/` is under the SIL Open Font
License 1.1 (see `OFL-Archivo.txt` in that folder). prepgap is not affiliated
with LeetCode or Codeforces.

To report a security problem, see [SECURITY.md](SECURITY.md). For help, see
[SUPPORT.md](SUPPORT.md). Everyone taking part is expected to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).
