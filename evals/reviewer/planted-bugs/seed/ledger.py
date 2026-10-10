"""In-memory ledger of integer-cent amounts. The spec is in README.md."""
from dataclasses import dataclass
from datetime import datetime


class InsufficientFunds(Exception):
    pass


@dataclass(frozen=True)
class Entry:
    account: str
    cents: int
    at: datetime


class Ledger:
    def __init__(self):
        self._entries: list[Entry] = []

    def _post(self, account: str, cents: int, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("at must be timezone-aware")
        self._entries.append(Entry(account, cents, at))

    def add(self, account: str, cents: int, at: datetime) -> None:
        if not isinstance(cents, int) or cents <= 0:
            raise ValueError("cents must be a positive int")
        self._post(account, cents, at)

    def balance(self, account: str) -> int:
        return sum(e.cents for e in self._entries if e.account == account)

    def transfer(self, src: str, dst: str, cents: int, at: datetime) -> None:
        if not isinstance(cents, int) or cents <= 0:
            raise ValueError("cents must be a positive int")
        self._post(src, -cents, at)
        if self.balance(src) < 0:
            raise InsufficientFunds(src)
        self._post(dst, cents, at)

    def history(self, account: str, page: int, per_page: int = 10) -> list[Entry]:
        mine = sorted((e for e in self._entries if e.account == account),
                      key=lambda e: e.at, reverse=True)
        start = page * per_page
        return mine[start:start + per_page]

    def monthly_fee(self, account: str, rate_bp: int) -> int:
        return int(self.balance(account) * rate_bp / 10000)
