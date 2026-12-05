"""The project's numeric limits, measured on what a dev card changed, before it is reviewed.

A worker told to count still estimates, and a review then fails the card for one line over: a fix
round spent on counting. The project names its limits in `.roster.json` and roster counts:

    "limits": {
      "comment_lines": 4,                         # lines per block of consecutive comment lines
      "comment_chars": 120,                       # characters per comment line
      "comment_head_lines": {".github/**": 8},    # the file's first block under these paths
      "comment_skip": "^\\s*(#|//)\\s*(shellcheck|nolint)",  # tool directives: not comments here
      "comment_doc": {"first": "^\\s*# --", "next": "^(func|type|package)\\b"},  # doc comments: exempt
      "file_lines": {"docs/adr/0*.md": 200}       # lines per file
      "line_chars": {"*.md": 140},                # characters per line the change adds (prose wrap)
      # or {"lines": 150, "counted": "^## [0-9]+\\.", "at": 10, "then": 200}: 200 once it has 10 such lines
    }

Only what the card added counts: a comment line it added that is too long (or a code line it added
whose trailing ` # ` / ` // ` comment makes it too long), a block of comments
that holds a line it added and is too long, a file it made longer that is now over. Comments are
the full-line ones of the languages below; in Markdown only those inside a fenced code block of a
known language (`#` is a heading outside one).
A generated file (`// Code generated ... DO NOT EDIT.`) is not measured: its source is.
"""
from __future__ import annotations

import fnmatch
import os
import re
import subprocess
from pathlib import Path

from . import card, runner

MARKERS = {"#": (".sh", ".bash", ".zsh", ".py", ".rb", ".yaml", ".yml", ".tf", ".tfvars", ".hcl", ".toml",
                 ".rego", ".conf", ".mk", ".env", ".example", "Makefile", "Dockerfile", ".gotmpl", ".d2",
                 "CODEOWNERS", ".gitignore", ".dockerignore", ".gitattributes", ".editorconfig"),
           "//": (".go", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".java", ".kt", ".swift", ".rs",
                  ".c", ".h", ".cc", ".cpp", ".proto", ".tf", ".hcl", ".scss"),
           "--": (".sql", ".lua")}
# the language of a fenced code block in Markdown, mapped to its comment marker
FENCED = {**dict.fromkeys(("bash", "sh", "shell", "zsh", "console", "python", "py", "yaml", "yml", "hcl",
                           "terraform", "tf", "toml", "dockerfile", "make", "makefile", "rego", "ruby", "d2"), "#"),
          **dict.fromkeys(("go", "js", "javascript", "ts", "typescript", "tsx", "jsx", "java", "rust", "c", "cpp",
                           "proto", "kotlin", "swift"), "//"),
          **dict.fromkeys(("sql", "lua"), "--")}
FENCE = re.compile(r"^\s*(```|~~~)\s*([\w+-]*)")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


def markers(path: str) -> tuple[str, ...]:
    name = os.path.basename(path)
    return tuple(m for m, ends in MARKERS.items()
                 if any(name.endswith(e) or name.startswith(e) for e in ends))


def line_markers(path: str, text: list[str]) -> list[tuple[str, ...]]:
    """The comment markers of each line: the file's own, or in Markdown those of the fenced code
    block the line is in (a shell comment in a runbook's command is a comment too)."""
    if not path.endswith(".md"):
        return [markers(path)] * len(text)
    out, inside = [], None
    for ln in text:
        fence = FENCE.match(ln)
        if fence and inside is None:
            inside = FENCED.get(fence.group(2).lower(), "")
            out.append(())
        elif fence:
            inside = None
            out.append(())
        else:
            out.append((inside,) if inside else ())
    return out


# Go's marker for generated code (go.dev/s/generatedcode), which other generators use too
GENERATED = re.compile(r"^// Code generated .* DO NOT EDIT\.$")


def _glob(path: str, patterns: dict, text: list[str] | None = None) -> int | None:
    found = [_cap(n, text) for g, n in patterns.items() if fnmatch.fnmatch(path, g)]
    return max(found) if found else None


def _cap(rule, text: list[str] | None) -> int:
    """A file's cap: a number, or {"lines", "counted", "at", "then"} for a file allowed `then` lines
    once it holds `at` lines matching `counted` (an ADR with 10 numbered sections, say)."""
    if isinstance(rule, int):
        return rule
    counted = re.compile(rule["counted"])
    held = sum(1 for ln in text or [] if counted.search(ln))
    return rule["then"] if held >= rule["at"] else rule["lines"]


def _unwrapped(path: str, text: list[str]) -> set[int]:
    """Line numbers no one wraps: in Markdown a table row or a line of a fenced code block."""
    if not path.endswith(".md"):
        return set()
    out, inside = set(), False
    for n, ln in enumerate(text, 1):
        if FENCE.match(ln):
            inside = not inside
            out.add(n)
        elif inside or ln.lstrip().startswith("|"):
            out.add(n)
    return out


def _repos(root: Path, owns: list[str], base: str, head: str):
    """(repository relative to the root, its path, tree before, tree after, the owned paths in it)."""
    before, after = runner.tree_pairs(base), runner.tree_pairs(head)
    for where, start in before.items():
        if where not in after:
            continue
        repo = root / where
        paths = [p for p in (os.path.relpath(root / o.removeprefix("./"), repo) for o in owns)
                 if not p.startswith("..")]
        if paths:
            yield where, repo, start, after[where], paths


SCRIPTS = (".sh", ".bash", ".zsh", ".py", ".rb", ".pl")


def not_executable(root: Path, owns: list[str], base: str, head: str) -> list[str]:
    """Each file the change added that starts with `#!` but is not executable: a worker's file tool
    writes mode 644, and a README that runs `scripts/x.sh` then fails on every fresh clone."""
    found = []
    for where, repo, start, end, paths in _repos(root, owns, base, head):
        new = subprocess.run(["git", "diff", "--name-only", "--no-renames", "--diff-filter=A", start, end, "--",
                              *paths], cwd=repo, capture_output=True, text=True, errors="replace")
        for name in new.stdout.splitlines() if new.returncode == 0 else []:
            if "." in os.path.basename(name) and not name.endswith(SCRIPTS):
                continue  # a template (user-data.sh.tftpl) or data the shebang only travels in
            entry = subprocess.run(["git", "ls-tree", end, "--", name], cwd=repo, capture_output=True, text=True)
            mode, _, blob = entry.stdout.split("\t")[0].partition(" blob ")
            if mode != "100644":
                continue
            text = subprocess.run(["git", "cat-file", "-p", blob], cwd=repo, capture_output=True)
            if text.stdout.startswith(b"#!"):
                found.append(f"{os.path.normpath(os.path.join(where, name))}:1: starts with `#!` but is not "
                             "executable (mode 644): `chmod +x` it, or drop the `#!` line if it is only sourced")
    return found


def added(root: Path, owns: list[str], base: str, head: str) -> dict[str, tuple[set[int], int, dict[int, int]]]:
    """{path from root: (line numbers the change added, the file's line count before, {added line:
    the length of the old line it took the place of in the same hunk})} between the card's two
    trees, under its owned paths."""
    out = {}
    for where, repo, start, end, paths in _repos(root, owns, base, head):
        diff = subprocess.run(["git", "diff", "-U0", "--no-color", "--no-renames", start, end, "--", *paths],
                              cwd=repo, capture_output=True, text=True, errors="replace")
        if diff.returncode != 0:
            continue
        for chunk in re.split(r"^diff --git ", diff.stdout, flags=re.M)[1:]:
            name = re.search(r"^\+\+\+ (?:b/(.+)|/dev/null)$", chunk, re.M)
            if not name or not name.group(1):
                continue  # deleted
            lines, replaced = set(), {}
            hunks = list(HUNK.finditer(chunk))
            for i, m in enumerate(hunks):
                first, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
                lines.update(range(first, first + count))
                body = chunk[m.end():hunks[i + 1].start() if i + 1 < len(hunks) else len(chunk)].split("\n")[1:]
                gone = [len(b) - 1 for b in body if b.startswith("-")]
                replaced.update({first + k: n for k, n in enumerate(gone[:count])})
            old = subprocess.run(["git", "cat-file", "-p", f"{start}:{name.group(1)}"], cwd=repo,
                                 capture_output=True, text=True, errors="replace")
            was = len(old.stdout.splitlines()) if old.returncode == 0 else 0
            out[os.path.normpath(os.path.join(where, name.group(1)))] = (lines, was, replaced)
    return out


def over(limits: dict, root: Path, changes: dict[str, tuple[set[int], int]]) -> list[str]:
    """Each place the change goes over a limit, as `path:line: what`."""
    found = []
    block_max, chars = limits.get("comment_lines"), limits.get("comment_chars")
    skip = re.compile(limits["comment_skip"]) if limits.get("comment_skip") else None
    doc = limits.get("comment_doc") or {}
    for path, (lines, was, *rest) in sorted(changes.items()):
        replaced = rest[0] if rest else {}
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        if any(GENERATED.match(ln) for ln in text):  # a generator's output: its source is what was written
            continue
        cap = _glob(path, limits.get("file_lines") or {}, text)
        if cap is not None and len(text) > cap and len(text) > was:
            found.append(f"{path}:{len(text)}: {len(text)} lines, over the {cap} of `{_pattern(path, limits['file_lines'])}`")
        width = _glob(path, limits.get("line_chars") or {})
        if width is not None:
            # a line that was already over and that the change only touched (a few words more at
            # most) is not the card's to wrap: wrapping it can push a file past its line cap
            found += [f"{path}:{k}: line of {len(text[k - 1])} characters, over the {width} of "
                      f"`{_pattern(path, limits['line_chars'])}`" for k in sorted(lines) if k <= len(text)
                      and len(text[k - 1]) > width and k not in _unwrapped(path, text)
                      and not (replaced.get(k, 0) > width and len(text[k - 1]) <= replaced[k] + width // 2)]
        marks = line_markers(path, text)
        if not any(marks):
            continue
        comment = [bool(m) and ln.lstrip().startswith(m) and not ln.lstrip().startswith("#!")
                   and not (skip and skip.search(ln)) for ln, m in zip(text, marks)]
        if chars:  # a comment after code on the line: the whole line counts, as a reader sees it
            found += [f"{path}:{k}: line with a trailing comment of {len(text[k - 1])} characters, over {chars}"
                      for k in sorted(lines) if k <= len(text) and not comment[k - 1] and marks[k - 1]
                      and len(text[k - 1]) > chars and not (skip and skip.search(text[k - 1]))
                      and any(re.search(rf"\s{re.escape(m)}\s", text[k - 1]) for m in marks[k - 1])]
        n = 0
        while n < len(text):
            if not comment[n]:
                n += 1
                continue
            start = n
            while n < len(text) and comment[n]:
                n += 1
            after = next((t for t in text[n:] if t.strip()), "")
            if doc and (doc.get("first") and re.search(doc["first"], text[start])
                        or doc.get("next") and re.search(doc["next"], after)):
                continue  # a doc comment of the language: its own standard sets its length
            mine = lines & set(range(start + 1, n + 1))
            if chars:
                found += [f"{path}:{k}: comment line of {len(text[k - 1])} characters, over {chars}"
                          for k in sorted(mine) if len(text[k - 1]) > chars]
            head = all(not t.strip() or t.startswith("#!") for t in text[:start])
            cap = (_glob(path, limits.get("comment_head_lines") or {}) if head else None) or block_max
            if cap and n - start > cap and mine:
                found.append(f"{path}:{start + 1}: comment block of {n - start} lines (lines {start + 1}–{n}), over {cap}")
    return found


def _pattern(path: str, patterns: dict) -> str:
    return next(g for g in patterns if fnmatch.fnmatch(path, g))


def check(cfg, card_path: Path) -> list[str]:
    """Where a dev card's finished change goes over the project's limits, and the scripts it added
    that cannot run ([] when the card has no trees to measure between)."""
    limits = cfg.data.get("limits")
    meta, _ = card.read(card_path)
    if not meta.get("base_tree") or not meta.get("head_tree"):
        return []
    trees = (cfg.project_root, meta.get("owns") or [], str(meta["base_tree"]), str(meta["head_tree"]))
    return (over(limits, cfg.project_root, added(*trees)) if limits else []) + not_executable(*trees)
