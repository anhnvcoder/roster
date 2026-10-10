"""Hidden acceptance tests for the dev eval; the worker never sees this file.

Usage: python3 grade.py <workspace>   → prints {"score": n, "max": m, "notes": [...]}
"""
import importlib.util
import json
import sys
from pathlib import Path

VALID = {"45s": 45, "2d": 172800, "1d2h3m4s": 93784, " 1h 30m ": 5400, "1H30M": 5400,
         "01m": 60, "0s": 0, "1h30m": 5400}
INVALID = ["1h 2h", "30m1h", "1 h", "1.5h", "-5m", "5", "h", "   "]


def main(workspace: Path) -> dict:
    spec = importlib.util.spec_from_file_location("durations", workspace / "durations.py")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        return {"score": 0, "max": len(VALID) + len(INVALID), "notes": [f"import failed: {exc!r}"]}
    passed, notes = 0, []
    for text, expected in VALID.items():
        try:
            got = module.parse_duration(text)
        except Exception as exc:
            got = repr(exc)
        if got == expected:
            passed += 1
        else:
            notes.append(f"{text!r}: expected {expected}, got {got!r}")
    for text in INVALID:
        try:
            got = module.parse_duration(text)
        except ValueError:
            passed += 1
            continue
        except Exception as exc:
            got = repr(exc)
        notes.append(f"{text!r}: expected ValueError, got {got!r}")
    return {"score": passed, "max": len(VALID) + len(INVALID), "notes": notes}


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]))))
