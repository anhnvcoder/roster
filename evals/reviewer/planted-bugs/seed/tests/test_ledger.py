import unittest
from datetime import datetime, timezone

from ledger import Ledger

AT = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


class LedgerSmokeTest(unittest.TestCase):
    def test_add_and_balance(self):
        ledger = Ledger()
        ledger.add("a", 1500, AT)
        ledger.add("a", 250, AT)
        self.assertEqual(ledger.balance("a"), 1750)
        self.assertEqual(ledger.balance("nobody"), 0)

    def test_transfer(self):
        ledger = Ledger()
        ledger.add("a", 1000, AT)
        ledger.transfer("a", "b", 400, AT)
        self.assertEqual((ledger.balance("a"), ledger.balance("b")), (600, 400))

    def test_monthly_fee(self):
        ledger = Ledger()
        ledger.add("a", 10000, AT)
        self.assertEqual(ledger.monthly_fee("a", 100), 100)


if __name__ == "__main__":
    unittest.main()
