# Contributing to prepgap

prepgap is a personal education and portfolio project. It is free to use, and
suggestions and contributions are welcome. It is not open source: please read
[LICENSE](LICENSE) first. In short, you may read the code and send changes
back to this repository, but you may not redistribute it or run your own
public copy.

## Suggest a feature or report a bug

Open an issue. Say what you were trying to do, what happened and what you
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
   - Never request leetcode.com from code. LeetCode data is pasted by the
     user and the app only links out. Never copy problem statements or
     official hints.
   - Never commit secrets. Settings come from the environment
     (`.env.example` lists them).
   - No inline scripts or styles, no CDN files, no external fonts (the
     Content-Security-Policy forbids them).
   - Interface changes follow [docs/DESIGN.md](docs/DESIGN.md): accessible
     (WCAG 2.2 AA), responsive from 320 px, light and dark themes.
   - Weights, targets and tag mappings are estimates; label them as such.
5. Open a pull request that says what changed and how you checked it.

By submitting a contribution you agree to section 3 of the
[LICENSE](LICENSE).
