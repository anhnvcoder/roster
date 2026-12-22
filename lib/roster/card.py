"""Task cards: a small frontmatter block (scalars and `- item` lists) and markdown sections.

Only roster's own fields are rewritten (status, updated, attempts) and only line by line, so
whatever the worker wrote elsewhere in the card is left exactly as it was.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
from pathlib import Path

STATUSES = ("todo", "doing", "done", "blocked", "failed")
BLOCKERS = "## Blockers / Questions"
# the lead's review decision, a line in the card's body: `review: judgment — why`
LEAD_DECISION = re.compile(r"review:\s*\**\s*(judgment|pattern|none)", re.I)


class CardError(Exception):
    pass


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _frontmatter_end(lines: list[str]) -> int:
    if not lines or lines[0].strip() != "---":
        raise CardError("card has no frontmatter (first line must be ---)")
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return i
    raise CardError("card frontmatter is not closed (no second ---)")


def _scalar(value: str):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        return [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
    return value.strip("'\"")


def parse(text: str) -> tuple[dict, str]:
    lines = text.split("\n")
    end = _frontmatter_end(lines)
    meta: dict = {}
    key = None
    for line in lines[1:end]:
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key is not None:
            meta.setdefault(key, [])
            if isinstance(meta[key], list):
                meta[key].append(_scalar(item.group(1)))
            continue
        pair = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if pair:
            key, value = pair.group(1), pair.group(2)
            meta[key] = _scalar(value) if value.strip() else []
    return meta, "\n".join(lines[end + 1:])


def read(path: Path) -> tuple[dict, str]:
    return parse(path.read_text(encoding="utf-8"))


def _write(path: Path, text: str) -> None:
    """Replace the card whole: workers side by side read every card of the run, and a card
    truncated then rewritten in place reads as one without frontmatter in between."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def set_fields(path: Path, fields: dict) -> None:
    """Rewrite scalar frontmatter keys in place; a key that is not there yet is appended."""
    lines = path.read_text(encoding="utf-8").split("\n")
    end = _frontmatter_end(lines)
    for key, value in fields.items():
        for i in range(1, end):
            if re.match(rf"^{re.escape(key)}:", lines[i]):
                lines[i] = f"{key}: {value}"
                break
        else:
            lines.insert(end, f"{key}: {value}")
            end += 1
    _write(path, "\n".join(lines))


def section(body: str, heading: str) -> str:
    """The text under `heading` up to the next `## ` heading, stripped."""
    lines = body.split("\n")
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == heading)
    except StopIteration:
        return ""
    out = []
    for ln in lines[start + 1:]:
        if ln.startswith("## "):
            break
        out.append(ln)
    return "\n".join(out).strip()


def headings(text: str, wanted: tuple[str, ...]) -> list[str]:
    """Those of `wanted` that stand on a line of their own in `text`."""
    lines = {ln.strip() for ln in text.split("\n")}
    return [h for h in wanted if h in lines]


def _sections(text: str) -> list[tuple[str, list[str]]]:
    """The `## ` sections of a card in order, as (heading, the lines under it); "" heads what
    comes before the first one (the frontmatter and the title)."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in text.rstrip("\n").split("\n"):
        if line.startswith("## "):
            out.append((line.strip(), []))
        else:
            out[-1][1].append(line)
    return out


def restore(path: Path, before: str, worker_owned: tuple[str, ...], brief: tuple[str, ...] = ("## ",)) -> list[str]:
    """Put back the sections of `before` (the card as the run began) that the worker's last write
    removed or cut short, such as a script that rewrote the card from the first `## Result` the
    Goal quotes. Each goes back where it stood; the sections the worker writes are left as they
    are. `brief` is how the headings that worker never drops begin (a lead may drop a section of its
    own plan): with all of those whole, no script cut the card and nothing is put back. Returns what
    was put back, "(its end)" for a section cut short."""
    text = path.read_text(encoding="utf-8")
    # such a script appends its own section right after the quote it cut at, so the heading ends a
    # line of the Goal (`... under `## Result`): it gets its own line again
    was = set(before.split("\n"))
    lines = text.split("\n")
    for i, line in enumerate(lines):
        cut = next((h for h in worker_owned if line.endswith(h) and line.strip() != h), None)
        if cut and line not in was:
            lines[i:i + 1] = [line[:-len(cut)], cut]
    old, new = _sections(before), _sections("\n".join(lines))
    have = {h: i for i, (h, _) in enumerate(new)}
    done: list[str] = []
    for n, (heading, lines) in enumerate(old):
        if not heading or heading in worker_owned:
            continue
        text = "\n".join(lines).strip()
        if heading in have:
            now = "\n".join(new[have[heading]][1]).strip()
            if now != text and text.startswith(now):
                new[have[heading]] = (heading, lines)
                done.append(f"{heading} (its end)")
            continue
        # before the next section of the old card that is still there
        later = next((have[h] for h, _ in old[n + 1:] if h in have), len(new))
        new.insert(later, (heading, lines))
        have = {h: i for i, (h, _) in enumerate(new)}
        done.append(heading)
    if not any(h.startswith(brief) for h in done):
        return []
    text = "\n".join("\n".join(([h] if h else []) + ls) for h, ls in new)
    _write(path, text.rstrip("\n") + "\n")
    return done


def set_section(path: Path, heading: str, text: str, before: str | None = None) -> None:
    """Replace the text under `heading`; a heading that is not there yet is inserted before the
    `before` heading (or at the end)."""
    lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
    block = [heading, *text.strip("\n").split("\n"), ""]
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == heading)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
        lines[start:end] = block
    except StopIteration:
        at = next((i for i, ln in enumerate(lines) if before and ln.strip() == before), len(lines))
        if at == len(lines):
            block = ["", *block]
        lines[at:at] = block
    _write(path, "\n".join(lines).rstrip("\n") + "\n")


def add_blocker(path: Path, text: str) -> None:
    """Append one line at the end of the Blockers / Questions section (created if missing)."""
    lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip() == BLOCKERS)
    except StopIteration:
        lines += ["", BLOCKERS]
        start = len(lines) - 1
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, f"- {text}")
    _write(path, "\n".join(lines) + "\n")
