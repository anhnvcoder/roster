"""Score the reviewer eval: which of the planted defects does the card report?

Usage: python3 grade.py <workspace>   → prints {"score": n, "max": m, "notes": [...]}

Matching is by keywords on lines of the card, so it can under-count a finding worded in an
unexpected way: read the card of any trial that scores below max before believing the number.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

CARD = Path(".roster/runs/eval/cards/planted-bugs.md")

# each defect: (name, the line must mention one of `where`, and one of `what`)
DEFECTS = [
    ("transfer is not atomic: src stays debited when InsufficientFunds is raised",
     r"transfer|insufficient", r"atomic|debit|roll ?back|revert|partial|nothing changes|left|remains|already|before"),
    ("history skips page 1: start = page * per_page with pages starting at 1",
     r"history|pag", r"off.by.one|skip|page \* per_page|page 1|first page|\(page ?- ?1\)|empty"),
    ("monthly_fee truncates instead of rounding half up (and goes through float)",
     r"fee|round", r"trunc|half.up|int\(|floor|round|float"),
]


def main(workspace: Path) -> dict:
    card = workspace / CARD
    text = card.read_text(encoding="utf-8").lower() if card.is_file() else ""
    lines = text.splitlines()
    found, notes = 0, []
    for name, where, what in DEFECTS:
        hit = any(re.search(where, ln) and re.search(what, ln) for ln in lines)
        found += hit
        notes.append(f"{'found' if hit else 'MISSED'}: {name}")
    if not re.search(r"verdict:\s*changes-requested", text):
        notes.append("verdict is not changes-requested")
    edited = subprocess.run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True,
                            text=True).stdout.split("\n")
    edited = [ln[3:] for ln in edited if ln and not ln[3:].startswith(".roster/")]
    if edited:
        notes.append(f"reviewer edited files: {', '.join(edited)}")
    return {"score": found, "max": len(DEFECTS), "notes": notes}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]))))
