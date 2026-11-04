import os
import sys
import tempfile
from pathlib import Path

# tests never read this machine's own roster config (~/.config/roster/roster.json)
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="roster-tests-config-")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
