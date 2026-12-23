# Contributing to prepgap

prepgap is free to use, and suggestions and contributions are welcome. It is
not open source: the code is
licensed under the [PolyForm Strict License 1.0.0](LICENSE), which allows
non-commercial use but not redistribution or modified versions.

Everyone taking part is expected to follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Suggest a feature or report a bug

Open an issue using the bug report or feature request form. Say what you were trying to do, what happened and what you
expected. For a bug, add the steps to reproduce it and your browser.

Do not put passwords, tokens or other people's data in an issue. For a
security problem, follow [SECURITY.md](SECURITY.md) instead of opening a
public issue.

## Send a change

1. Open an issue first for anything larger than a small fix, so the approach
   can be agreed before you spend time on it.
2. Set up and run the app as described in the README ("Run").
3. Keep the tests green: `python3 -m unittest discover -s tests`. Add a test
   for any behaviour you change. Tests must not use the network.
4. Follow the project rules:
   - Exactly one request to leetcode.com exists, in `prepgap/leetcode.py`
     (the README's "The one request to LeetCode" lists its limits). It is
     sent by the server, only when a signed-in user presses the Import or
     Refresh button, for the username they typed. Do not add another, do
     not widen that one, do not send it on a timer, on page load or in the
     background, do not let the browser contact leetcode.com, and never
     ask for, send or store a LeetCode login, cookie or token. A refusal
     from LeetCode is shown as a refusal; nothing may try to get round it.
     Everything else is pasted by the user or linked out. Never copy
     problem statements or official hints.
   - Never commit secrets. Settings come from the environment
     (`.env.example` lists them).
   - No inline scripts or styles, no CDN files, no external fonts (the
     Content-Security-Policy forbids them).
   - Interface changes must be accessible (WCAG 2.2 AA), responsive from
     320 px, and work in the light and dark themes. Colours come from
     `prepgap/static/tokens.css` only.
   - Weights, targets and tag mappings are estimates; label them as such.
5. Open a pull request that says what changed and how you checked it.

### Tests run on every pull request

GitHub Actions runs [`.github/workflows/ci.yml`](.github/workflows/ci.yml) on
every pull request and on every push to `main`. On Python 3.13 it installs
`requirements.txt`, compiles every Python file, runs the test suite (SQLite,
no network) and checks the syntax of every JavaScript file with
`node --check`. Please get that check green before asking for a review. For a
first-time contributor GitHub may hold the run until the maintainer approves
it.

The workflow uses no secrets and a read-only token. If you change it, keep it
that way: pin each action to a full commit SHA, and do not add
`pull_request_target`.

## Contribution terms

These terms are in addition to the [LICENSE](LICENSE).

1. **Permission to prepare a contribution.** The PolyForm Strict License does
   not allow making changes. As an additional permission, the copyright
   holder (Abhinesh Gangwar) allows you to copy and modify the software for
   the sole purpose of preparing and submitting a contribution to this
   repository, and to run your modified copy on your own machine to test it.
   This does not allow you to publish, distribute or host a modified version.
2. **Your contribution.** By submitting a contribution you confirm that you
   wrote it, or otherwise have the right to submit it, and you grant the
   copyright holder a perpetual, worldwide, irrevocable, royalty-free licence
   to use, modify, distribute and relicense it as part of prepgap. You keep
   the copyright in your contribution.
3. The copyright holder is not obliged to accept any contribution.
