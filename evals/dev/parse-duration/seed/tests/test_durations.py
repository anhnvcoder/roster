import unittest

from durations import UNITS


class UnitsTest(unittest.TestCase):
    def test_unit_sizes(self):
        self.assertEqual(UNITS, {"d": 86400, "h": 3600, "m": 60, "s": 1})


if __name__ == "__main__":
    unittest.main()
