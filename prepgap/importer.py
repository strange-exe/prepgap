"""Parse the LeetCode profile "Skills" panel as pasted by the user.

Deliberately paste-based: LeetCode's terms forbid scraping, so the user
copies their own data and we only parse text.
"""
import re

# "Dynamic Programming x17", also tolerates "Dynamic Programming\nx17" and
# several chips on one line ("Backtracking x6 Quickselect x2").
_CHIP = re.compile(r"([A-Za-z][A-Za-z \-&/']*?)\s*[x×]\s*(\d+)")
_HEADERS = {"advanced", "intermediate", "fundamental", "skills", "show less", "show more"}


def parse_skills(text: str) -> dict[str, int]:
    """Return {topic: solved_count}. Topics missing from the paste are simply absent."""
    for h in _HEADERS:  # strip section labels so they don't glue onto topic names
        text = re.sub(rf"(?im)^\W*{h}\W*$", "", text)
    out: dict[str, int] = {}
    for name, n in _CHIP.findall(text.replace("\n", " ")):
        out[" ".join(name.split())] = int(n)
    return out
