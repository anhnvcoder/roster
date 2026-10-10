# durations

`parse_duration(text: str) -> int` turns a duration such as `1h30m` into seconds.

## Spec

- A duration is one or more parts `<integer><unit>`. Units: `d` (86400 s), `h` (3600 s),
  `m` (60 s), `s` (1 s). Units are case-insensitive.
- Parts appear in strictly descending unit order (`d`, then `h`, then `m`, then `s`), and each
  unit at most once.
- Whitespace is allowed around the whole string and between parts, but not inside a part
  (`1 h` is invalid).
- The integer is decimal digits only: no sign, no decimal point. Leading zeros are allowed
  (`01m` is 60).
- `0s` is valid and returns 0.
- Anything else raises `ValueError`: empty or blank input, an unknown unit, a part with no number
  or no unit, a repeated or out-of-order unit, a sign, a decimal.

Run tests with: `python3 -m unittest`
