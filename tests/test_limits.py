import tempfile
import unittest
from pathlib import Path

from roster import limits


class OverTest(unittest.TestCase):
    """What counts as over a project's limits: only what the change added."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, path, text):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def test_a_block_the_change_did_not_touch_is_not_its_fault(self):
        self.write("a.sh", "#!/bin/sh\n# 1\n# 2\n# 3\n# 4\n# 5\necho\n# new\n")
        self.assertEqual(limits.over({"comment_lines": 4}, self.root, {"a.sh": ({8}, 7)}), [])
        self.assertEqual(limits.over({"comment_lines": 4}, self.root, {"a.sh": ({3}, 7)}),
                         ["a.sh:2: comment block of 5 lines (lines 2–6), over 4"])

    def test_the_first_block_of_a_file_may_have_its_own_limit(self):
        self.write(".github/workflows/ci.yml", "# 1\n# 2\n# 3\n# 4\n# 5\n# 6\nname: ci\n# a\n# b\n# c\n# d\n# e\n")
        rules = {"comment_lines": 4, "comment_head_lines": {".github/**": 8}}
        self.assertEqual(limits.over(rules, self.root, {".github/workflows/ci.yml": ({1, 8}, 0)}),
                         [".github/workflows/ci.yml:8: comment block of 5 lines (lines 8–12), over 4"])

    def test_tool_directives_and_markdown_headings_are_not_comments(self):
        self.write("a.go", "// shellcheck x\n//nolint:errcheck // " + "z" * 130 + "\n// a\n")
        self.write("doc.md", "# " + "h" * 150 + "\n# b\n# c\n")
        rules = {"comment_lines": 1, "comment_chars": 120, "comment_skip": r"^\s*//\s*(nolint|shellcheck)"}
        self.assertEqual(limits.over(rules, self.root, {"a.go": ({1, 2, 3}, 0), "doc.md": ({1, 2, 3}, 0)}), [])

    def test_a_comment_in_a_fenced_code_block_of_markdown_counts(self):
        self.write("run.md", "# " + "h" * 130 + "\n\n```bash\n# " + "c" * 130 + "\naws x\n```\n\n```text\n# "
                   + "t" * 130 + "\n```\n")
        self.assertEqual(limits.over({"comment_chars": 120}, self.root, {"run.md": (set(range(1, 12)), 0)}),
                         ["run.md:4: comment line of 132 characters, over 120"])

    def test_a_code_line_made_too_long_by_its_trailing_comment_counts(self):
        self.write("run.md", "```sh\nJOB=" + "p" * 100 + "  # " + "why" * 7 + "\nURL=" + "u" * 130 + "\n"
                   "sed 's#a#b#' " + "s" * 120 + "\n```\n")
        self.assertEqual(limits.over({"comment_chars": 120}, self.root, {"run.md": ({2, 3, 4}, 0)}),
                         ["run.md:2: line with a trailing comment of 129 characters, over 120"])

    def test_a_doc_comment_of_the_language_has_no_limit_here(self):
        self.write("a.go", "// 1\n// 2\n// " + "d" * 130 + "\nfunc A() {}\n\n// 1\n// 2\n// 3\nvar x = 1\n")
        self.write("values.yaml", "# -- 1\n# 2\n# 3\nkey: 1\n")
        rules = {"comment_lines": 2, "comment_chars": 120,
                 "comment_doc": {"first": r"^\s*# --", "next": r"^(func|type|package)\b"}}
        self.assertEqual(limits.over(rules, self.root, {"a.go": (set(range(1, 10)), 0), "values.yaml": ({1, 2, 3}, 0)}),
                         ["a.go:6: comment block of 3 lines (lines 6–8), over 2"])

    def test_a_file_over_its_line_limit_counts_only_when_the_change_made_it_longer(self):
        self.write("docs/adr/0034-x.md", "l\n" * 201)
        rules = {"file_lines": {"docs/adr/0*.md": 200}}
        self.assertEqual(limits.over(rules, self.root, {"docs/adr/0034-x.md": ({201}, 200)}),
                         ["docs/adr/0034-x.md:201: 201 lines, over the 200 of `docs/adr/0*.md`"])
        self.assertEqual(limits.over(rules, self.root, {"docs/adr/0034-x.md": ({5}, 201)}), [])


    def test_a_file_with_enough_counted_lines_may_be_longer(self):
        rules = {"file_lines": {"docs/adr/0*.md": {"lines": 150, "counted": "^## [0-9]+\\.", "at": 2, "then": 200}}}
        self.write("docs/adr/0010-x.md", "## 1. a\n" + "l\n" * 150)
        self.assertEqual(limits.over(rules, self.root, {"docs/adr/0010-x.md": ({151}, 150)}),
                         ["docs/adr/0010-x.md:151: 151 lines, over the 150 of `docs/adr/0*.md`"])
        self.write("docs/adr/0010-x.md", "## 1. a\n## 2. b\n" + "l\n" * 149)
        self.assertEqual(limits.over(rules, self.root, {"docs/adr/0010-x.md": ({151}, 150)}), [])

if __name__ == "__main__":
    unittest.main()
