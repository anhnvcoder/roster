"""The project's own checks on a finished dev card, run by roster rather than asked of the worker.

`checks` in `.roster.json` lists commands the project wants every dev card's change to pass (a
lint of what the change adds, a grep for a rule its AGENTS.md states). A line in a card's
Definition of Done is prose a worker can skip; a check here runs every time. Each check:

    {"name": "diff-check", "run": "local-checks/diff-check.sh {repo} --base {base} -- {paths}",
     "paths": ["backend*/**"], "timeout": 300}

- `run` is a shell command, started at the project root, once for each repository the card
  changed. `{repo}` is that repository from the root, `{base}` its tree before the card ran,
  `{paths}` the card's owned paths in it (shell-quoted, relative to the repository).
- `paths` (optional) are globs from the root: the check runs only for a card that changed a
  matching file.
- A non-zero exit is a finding, with the end of what the command printed. roster hands findings
  to the same worker once before review, as it does for `limits`.

roster also checks, on its own, that no line the card added names a card of its run or roster
(people read the project without the cards; the `.roster/` folder in an ignore list is a path),
and the card's evidence folder (`<run>/evidence/<card>/`): when the
card owns it, it may not be left empty, and a shell script there that proves something must stop
at its first failure (`set -e` with `pipefail`, no `<check> && echo ok`), or a failing step still
reports success.
"""
from __future__ import annotations

import fnmatch
import os
import re
import shlex
import subprocess
from pathlib import Path

from . import card, limits, runner
from .config import ROOT

OUTPUT_LINES = 25
DEFAULT_TIMEOUT = 300
ERREXIT = re.compile(r"^\s*set\s+(-[a-zA-Z]*e|.*-o\s+errexit\b)", re.M)  # `set -e…` or `set -o errexit`
PIPEFAIL = re.compile(r"pipefail")
SAYS_OK = re.compile(r"&&\s*(echo|printf)\b")
# a line whose `&&` is a condition or fills a variable: its failure is meant
CONDITION = re.compile(r"^(if|elif|while|until|\[|test\b|\(|\{|\w+=)")


def _changed(root: Path, owns: list[str], base: str, head: str) -> list[tuple[str, str, list[str], list[str]]]:
    """(repository from the root, its tree before, owned paths in it, files changed) per repository
    the card changed."""
    out = []
    for where, repo, start, end, paths in limits._repos(root, owns, base, head):
        diff = subprocess.run(["git", "diff", "--name-only", "--no-renames", start, end, "--", *paths],
                              cwd=repo, capture_output=True, text=True, errors="replace")
        files = [os.path.normpath(os.path.join(where, f)) for f in diff.stdout.splitlines()] \
            if diff.returncode == 0 else []
        if files:
            out.append((where, start, paths, files))
    return out


def project_checks(cfg, card_path: Path) -> list[str]:
    """Each check of `.roster.json` that a dev card's change fails, as one finding with its output."""
    checks = cfg.data.get("checks") or []
    meta, _ = card.read(card_path)
    if not checks or not meta.get("base_tree") or not meta.get("head_tree"):
        return []
    root = cfg.project_root
    found = []
    for where, start, paths, files in _changed(root, meta.get("owns") or [], str(meta["base_tree"]),
                                               str(meta["head_tree"])):
        for check in checks:
            globs = check.get("paths") or []
            if globs and not any(fnmatch.fnmatch(f, g) for f in files for g in globs):
                continue
            command = (check["run"].replace("{repo}", shlex.quote(where))
                       .replace("{base}", shlex.quote(start))
                       .replace("{paths}", " ".join(shlex.quote(p) for p in paths)))
            name = check.get("name") or check["run"].split()[0]
            try:
                proc = subprocess.run(["/bin/sh", "-c", command], cwd=root, capture_output=True, text=True,
                                      errors="replace", timeout=check.get("timeout", DEFAULT_TIMEOUT))
            except subprocess.TimeoutExpired:
                found.append(f"check {name} on {where}: did not finish in {check.get('timeout', DEFAULT_TIMEOUT)}s "
                             f"(`{command}`)")
                continue
            if proc.returncode == 0:
                continue
            lines = (proc.stdout + proc.stderr).strip().splitlines()
            tail = lines[-OUTPUT_LINES:]
            shown = "\n".join(f"    {ln}" for ln in tail)
            more = f" (last {OUTPUT_LINES} of {len(lines)} lines)" if len(lines) > OUTPUT_LINES else ""
            found.append(f"check {name} on {where} failed (exit {proc.returncode}, `{command}`){more}:\n{shown}")
    return found


def evidence_scripts(card_path: Path, since: float) -> list[str]:
    """Shell scripts the card wrote into its evidence folder (`<run>/evidence/<card>/`) since its run
    started that do not stop at the first failure of a step or a pipe, or that hide one behind `&&`."""
    folder = card_path.parent.parent / "evidence" / card_path.stem
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.stat().st_mtime < since:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        shell = path.suffix in (".sh", ".bash") or re.match(r"#!.*\b(ba|z)?sh\b", text)
        if not shell:
            continue
        head = "\n".join(text.splitlines()[:30])
        rel = os.path.relpath(path, card_path.parent.parent.parent.parent.parent)
        if ERREXIT.search(head) and PIPEFAIL.search(head):
            masked = masked_lines(text)
            if masked:
                found.append(f"{rel}:{masked[0]}: `<check> && echo ok` hides a failed check (line"
                             f"{'s' * (len(masked) > 1)} {', '.join(map(str, masked))}): `set -e` ignores a failure "
                             "left of `&&`, so the script still ends in success; put the check and the echo on "
                             "lines of their own")
            continue
        found.append(f"{rel}:1: an evidence script must stop at its first failure: put `set -euo pipefail` "
                     "near the top (without it a failing step, or one inside a pipe such as `cmd | grep -v x`, "
                     "still ends in success and the check cannot fail)")
    return found


def masked_lines(text: str) -> list[int]:
    """The lines of a `set -e` script written `<check> && echo ok`: when the check fails, only the
    message is missing and the script goes on to success, since `set -e` ignores a failure left of
    `&&`. Left out: the last command (its status is the script's), an `&&` inside a quoted string
    (another shell runs it and hands back its status), and a `[ … ]` condition."""
    lines = [(n, ln.strip()) for n, ln in enumerate(text.splitlines(), 1)
             if ln.strip() and not ln.lstrip().startswith("#")]
    found = []
    for n, line in lines[:-1]:
        says = SAYS_OK.search(line)
        if not says or "||" in line or CONDITION.match(line):
            continue
        before = re.sub(r"\\.|'[^']*'", "", line[:says.start()])
        if before.count('"') % 2 == 0 and "'" not in before and not before.rstrip().endswith("]"):
            found.append(n)
    return found


def missing_evidence(card_path: Path) -> list[str]:
    """A card the lead gave an evidence folder (`<run>/evidence/<card>/` in its owns) that finished
    with nothing in it: the review would have only the diff and the card's word."""
    meta, _ = card.read(card_path)
    folder = card_path.parent.parent / "evidence" / card_path.stem
    planned = any(str(o).rstrip("/").endswith(f"evidence/{card_path.stem}") for o in meta.get("owns") or [])
    if not planned or (folder.is_dir() and any(p.is_file() for p in folder.rglob("*"))):
        return []
    rel = f".roster/runs/{card_path.parent.parent.name}/evidence/{card_path.stem}/"
    return [f"{rel}: the card owns this evidence folder but left it empty: save there what proves the Definition "
            "of Done (the commands you ran with their output, screenshots, the check script and its run), and "
            "name the files in Result; the review reads them before the diff"]


def findings(cfg, card_path: Path, since: float | None) -> list[str]:
    """What roster's own checks find in a finished dev card: the project's `checks`, the evidence
    scripts, an evidence folder left empty, and card ids or roster named in what it added."""
    return (project_checks(cfg, card_path) + (evidence_scripts(card_path, since) if since else [])
            + missing_evidence(card_path) + mentions(cfg, card_path))


CARD_ID = re.compile(r"\d+[a-z]?-[a-z0-9-]+")
ROSTER_WORD = re.compile(r"\broster\b", re.I)
ROSTER_PATH = re.compile(r"\.roster\b")  # the folder in an ignore list is a path, not a mention


FIX_ROUND = re.compile(r"\bfix round\b", re.I)


def message_mentions(root: Path, text: str) -> list[str]:
    """What a commit message names that only the cards know: roster, a card or run of this
    project, a fix round. The `commit-msg` hook `roster init` installs refuses such a message:
    people read the project's history without the cards. Comment lines and what follows git's
    scissors line (the diff of `commit -v`) are not part of the message."""
    runs = Path(root) / ".roster" / "runs"
    names = {p.stem for p in runs.glob("*/cards/*.md") if CARD_ID.fullmatch(p.stem)}
    names |= {d.name for d in runs.iterdir() if d.is_dir()} if runs.is_dir() else set()
    named = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                       + r")(?![\w-])") if names else None
    found = []
    for n, line in enumerate(text.split("# ------------------------ >8 ------------------------")[0]
                             .splitlines(), 1):
        if line.startswith("#"):
            continue
        hit = named.search(line) if named else None
        what = (f"`{hit.group(1)}`" if hit else "roster" if ROSTER_WORD.search(line) or ROSTER_PATH.search(line)
                else "a fix round" if FIX_ROUND.search(line) else None)
        if what:
            found.append(f"line {n}: names {what}")
    return found


def mentions(cfg, card_path: Path) -> list[str]:
    """Each line the card's change added that names a card of its run or roster (worker rule 3):
    people read the project without the cards. Only added lines count, so a file that said it
    before, or one git ignores, is no finding; roster's own repository is about roster."""
    root = cfg.project_root
    meta, _ = card.read(card_path)
    if not meta.get("base_tree") or not meta.get("head_tree") or Path(root).resolve() == ROOT.resolve():
        return []
    ids = sorted((p.stem for p in card_path.parent.glob("*.md") if CARD_ID.fullmatch(p.stem)), key=len, reverse=True)
    named = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, ids)) + r")(?![\w-])") if ids else None
    found = []
    changes = limits.added(root, meta.get("owns") or [], str(meta["base_tree"]), str(meta["head_tree"]))
    for path, (lines, *_) in sorted(changes.items()):
        if path.startswith(".roster/"):
            continue  # the run's own evidence
        try:
            text = (Path(root) / path).read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for n in sorted(lines):
            line = text[n - 1] if 0 < n <= len(text) else ""
            hit = named.search(line) if named else None
            what = f"card {hit.group(1)}" if hit else ("roster" if ROSTER_WORD.search(ROSTER_PATH.sub("", line))
                                                        else None)
            if what:
                found.append(f"{path}:{n}: names {what} — people read this file without the cards (worker "
                             f"rule 3): name the check or the decision itself")
    return found
