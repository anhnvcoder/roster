import os
import sys
import tempfile
from pathlib import Path

# tests never read this machine's own roster config (~/.config/roster/roster.json)
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="roster-tests-config-")
# nor this machine's git config: its global excludes would hide the files the ignore checks look for
_git = Path(os.environ["XDG_CONFIG_HOME"]) / "gitconfig"
_git.write_text("[user]\n\tname = roster tests\n\temail = tests@example.invalid\n")
os.environ["GIT_CONFIG_GLOBAL"] = str(_git)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
