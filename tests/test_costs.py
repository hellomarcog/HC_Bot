"""Cost breakdowns add up: day, week (Mon-Sun), month, all time, by service, projection."""
import unittest
from datetime import date
from unittest import mock

from src import dashboard

CALLS = [
    {"time": "2026-11-30T10:00:00", "service": "claude", "cost": 1.0},   # Monday, Nov
    {"time": "2026-12-01T10:00:00", "service": "x", "cost": 0.5},        # Tuesday, Dec
    {"time": "2026-12-07T09:00:00", "service": "claude", "cost": 2.0},   # next Monday
    {"time": "2026-12-08T09:00:00", "service": "openai_image", "cost": 0.25},
    {"time": "2026-12-08T11:00:00", "service": "claude", "cost": 0.25},
]


class Costs(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(dashboard.usage, "entries", return_value=CALLS), \
             mock.patch.object(dashboard, "_self_code_cost", return_value=0):
            self.c = dashboard._costs([], date(2026, 12, 8))

    def test_totals(self):
        c = self.c
        self.assertEqual(c["today"], 0.5)
        self.assertEqual(c["yesterday"], 2.0)
        self.assertEqual(c["week"], 2.5)  # Mon Dec 7 - Sun Dec 13
        self.assertEqual(c["month"], 3.0)
        self.assertEqual(c["last_month"], 1.0)
        self.assertEqual(c["all_time"], 4.0)
        self.assertEqual(c["month_by_service"], {"claude": 2.25, "x": 0.5, "openai_image": 0.25})

    def test_breakdowns(self):
        c = self.c
        self.assertEqual([w["cost"] for w in c["weekly"]], [1.5, 2.5])  # no weeks before tracking
        self.assertEqual(c["monthly"], [{"month": "2026-11", "cost": 1.0}, {"month": "2026-12", "cost": 3.0}])
        self.assertEqual(len(c["daily"]), 14)
        self.assertEqual(c["daily"][-1], {"date": "2026-12-08", "cost": 0.5,
                                          "by_service": {"openai_image": 0.25, "claude": 0.25}})
        self.assertEqual(sum(d["cost"] for d in c["daily"]), 4.0)

    def test_projection(self):
        # last 7 days (Dec 2-8) = 2.5, so 2.5/7 per day for the 23 days left in December
        self.assertAlmostEqual(self.c["projected_month"], round(3.0 + 2.5 / 7 * 23, 2))


if __name__ == "__main__":
    unittest.main()
