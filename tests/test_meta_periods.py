import unittest
from unittest.mock import Mock, call

from meta_periods import compare

ROW = {"spend": "50.00", "clicks": "10", "impressions": "500"}


def run(fetch):
    return compare(fetch, "act_1", "2024-03-01", "2024-03-07")


class ComparisonTests(unittest.TestCase):
    def test_leap_year_and_queries(self):
        fetch = Mock(return_value=[ROW])
        result = run(fetch)
        self.assertEqual(result["days_per_period"], 7)
        self.assertEqual(fetch.call_args_list, [
            call("act_1", "2024-03-01", "2024-03-07", level="account"),
            call("act_1", "2024-02-23", "2024-02-29", level="account")])

    def test_weighted_rates(self):
        extra = dict(ROW, spend="10", clicks="5", impressions="1000")
        result = run(Mock(side_effect=[[ROW, extra], [ROW]]))
        self.assertEqual(result["current"]["metrics"],
                         dict(spend=60, impressions=1500, clicks=15,
                              ctr_pct=1, cpc=4, cpm=40))
        self.assertEqual(result["relative_change_pct"]["ctr_pct"], -50)
        self.assertEqual(result["relative_change_pct"]["spend"], 20)

    def test_zero(self):
        zero = dict.fromkeys(ROW, "0")
        result = run(Mock(side_effect=[[ROW], [zero]]))
        self.assertIsNone(result["previous"]["metrics"]["cpc"])
        self.assertIsNone(result["relative_change_pct"]["spend"])
        self.assertEqual(run(Mock(side_effect=[[zero], [ROW]]))
                         ["relative_change_pct"]["clicks"], -100)

    def test_missing_period(self):
        result = run(Mock(side_effect=[[], [ROW]]))
        self.assertIsNone(result["current"]["metrics"])
        self.assertIsNone(result["relative_change_pct"])

    def test_invalid_rows(self):
        for row in [{}, dict(ROW, spend="NaN"), dict(ROW, clicks="-1"),
                    dict(ROW, clicks="1.5"), dict(ROW, spend="bad")]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                run(Mock(return_value=[row]))

    def test_invalid_dates_before_api(self):
        fetch = Mock()
        for start in ["2024-02-30", "20240308", "2024-03-09", "0001-01-01"]:
            with self.assertRaises(ValueError):
                compare(fetch, "1", start, "2024-03-07")
        fetch.assert_not_called()

    def test_one_day(self):
        result = compare(Mock(return_value=[ROW]), "1", "2026-01-01", "2026-01-01")
        self.assertEqual(result["previous"]["since"], "2025-12-31")

    def test_api_error_propagates(self):
        with self.assertRaises(TimeoutError):
            run(Mock(side_effect=TimeoutError))
