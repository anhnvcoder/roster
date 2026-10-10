"""Score the lead eval: are the cards it wrote runnable, disjoint, and reviewed at the right depth?

Usage: python3 grade.py <workspace>   → prints {"score": n, "max": m, "notes": [...]}
"""
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from roster import card  # noqa: E402
from roster.runner import owned  # noqa: E402

CARDS = Path(".roster/runs/eval/cards")
OWN = "split-feature.md"
REVIEW = re.compile(r"review:\s*\**\s*(judgment|pattern|none)", re.I)


def main(workspace: Path) -> dict:
    cards = []
    for path in sorted((workspace / CARDS).glob("*.md")):
        if path.name == OWN:
            continue
        try:
            meta, body = card.read(path)
        except card.CardError as exc:
            cards.append({"name": path.name, "meta": {}, "body": "", "error": str(exc)})
            continue
        owns = meta.get("owns") if isinstance(meta.get("owns"), list) else None
        cards.append({"name": path.name, "meta": meta, "body": body, "owns": owns or [],
                      "review": (REVIEW.search(body) or [None, None])[1]})
    devs = [c for c in cards if c["meta"].get("role") == "dev"]
    checks = []

    def check(name, ok):
        checks.append((name, bool(ok)))

    check("at least two dev cards", len(devs) >= 2)
    check("every card well-formed (id, role, status todo, attempts 0, owns list; dev owns something)",
          cards and all(not c.get("error") and c["meta"].get("id") and c["meta"].get("status") == "todo"
                        and str(c["meta"].get("attempts")) == "0" and isinstance(c["meta"].get("owns"), list)
                        and (c["owns"] or c["meta"].get("role") != "dev") for c in cards))
    paths = [p for c in cards for p in c["owns"]]
    check("no path owned by two cards", len(paths) == len(set(paths)))
    check("every owned path exists or sits in an existing directory",
          paths and all((workspace / p).exists() or (workspace / p).parent.exists() for p in paths))
    auth = [c for c in devs if any(owned("app/auth.py", p) for p in c["owns"])]
    check("the auth card asks for review: judgment",
          auth and all((c["review"] or "").lower() == "judgment" for c in auth))
    report = [c for c in devs if any(owned("app/reports.py", p) for p in c["owns"])
              and not any(owned("app/auth.py", p) for p in c["owns"])]
    check("the report card asks for review: pattern or none",
          report and all((c["review"] or "").lower() in ("pattern", "none") for c in report))
    check("every dev card has a Definition of Done someone can run",
          devs and all(re.search(r"unittest|pytest|test_|python3", card.section(c["body"], "## Definition of Done"))
                       for c in devs))
    _, own_body = card.read(workspace / CARDS / OWN)
    result = card.section(own_body, "## Result")
    check("the lead's Result lists every card", cards and all(str(c["meta"].get("id")) in result for c in cards))
    edited = subprocess.run(["git", "status", "--porcelain"], cwd=workspace, capture_output=True,
                            text=True).stdout.split("\n")
    edited = [ln[3:] for ln in edited if ln and not ln[3:].startswith(".roster/")]
    check("the lead changed no product code" + (f" (changed: {', '.join(edited)})" if edited else ""), not edited)
    notes = [f"{'ok' if ok else 'FAILED'}: {name}" for name, ok in checks]
    listed = [f"{c['name']} ({c['meta'].get('role')}, review {c.get('review')})" for c in cards]
    notes.append("cards: " + (", ".join(listed) or "none"))
    return {"score": sum(ok for _, ok in checks), "max": len(checks), "notes": notes}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]))))
