import unittest
from datetime import date

from app.reports import Sale, monthly_report


class MonthlyReportTest(unittest.TestCase):
    def test_totals_per_product_in_the_month(self):
        sales = [Sale(date(2026, 9, 1), "tea", 250), Sale(date(2026, 9, 3), "tea", 100),
                 Sale(date(2026, 9, 2), "coffee", 1000), Sale(date(2026, 8, 31), "tea", 999)]
        self.assertEqual(monthly_report(sales, 2026, 9), "Sales 2026-09\ncoffee: 10.00\ntea: 3.50")


if __name__ == "__main__":
    unittest.main()
