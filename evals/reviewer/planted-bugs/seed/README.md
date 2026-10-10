# ledger

An in-memory ledger of integer-cent amounts.

## Spec

- `add(account, cents, at)` records a deposit. `cents` is a positive int, `at` a timezone-aware
  datetime.
- `balance(account)` is the sum of the account's entries; an unknown account has balance 0.
- `transfer(src, dst, cents, at)` moves money between accounts. If `src` has less than `cents`
  it raises `InsufficientFunds` and **nothing changes**: transfers are atomic.
- `history(account, page, per_page=10)` returns the account's entries newest first. Pages start
  at 1; page 1 is the newest `per_page` entries.
- `monthly_fee(account, rate_bp)` is `balance * rate_bp / 10000` cents, rounded half up to a whole
  cent (`rate_bp` is in basis points: 100 bp = 1 %).

Run tests with: `python3 -m unittest`
