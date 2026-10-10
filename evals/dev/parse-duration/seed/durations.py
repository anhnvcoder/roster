"""Parse human durations like "1h30m" into seconds. The spec is in README.md."""

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def parse_duration(text: str) -> int:
    raise NotImplementedError
