import unittest
from types import SimpleNamespace as Item
from unittest.mock import patch

import google_reports as reports


class GoogleTools(unittest.IsolatedAsyncioTestCase):
    async def test_registration(self):
        import server
        names = {tool.name for tool in await server.mcp.list_tools()}
        self.assertTrue({"google_ads_campaigns", "search_console_performance",
                         "meta_compare_periods", "ga4_run_report"} <= names)

    @patch("google_reports._search_client")
    def test_query(self, client):
        query = client.return_value.searchanalytics.return_value.query
        query.return_value.execute.return_value = {"rows": [
            dict(keys=["seo"], clicks=1, impressions=8, ctr=0.125, position=2.5)]}
        rows = reports.search_console_performance("sc-domain:example.com", "2026-01-01",
                                                  "2026-01-31", limit=7)
        self.assertEqual(rows[0]["ctr_pct"], 12.5)
        self.assertEqual(rows[0]["query"], "seo")
        self.assertEqual(query.call_args.kwargs["body"]["rowLimit"], 7)

    @patch("google_reports._search_client")
    def test_empty(self, client):
        client.return_value.searchanalytics.return_value.query.return_value.execute.return_value = {}
        self.assertEqual(reports.search_console_performance(
            "https://example.com/", "2026-01-01", "2026-01-01", "page"), [])

    @patch("google_reports._ads_service")
    def test_ads(self, service):
        row = Item(customer=Item(currency_code="AED"), campaign=Item(id=1, name="Example"),
                   metrics=Item(cost_micros=1234567, impressions=0, clicks=0, conversions=0.5))
        service.return_value.search.return_value = [row]
        data = reports.google_ads_campaigns("123-456-7890", "2026-01-01", "2026-01-02", 5)
        args = service.return_value.search.call_args.kwargs
        self.assertEqual(args["customer_id"], "1234567890")
        self.assertIn("LIMIT 5", args["query"])
        self.assertEqual(data[0]["spend"], 1.234567)
        self.assertEqual(data[0]["currency"], "AED")
        self.assertIsNone(data[0]["ctr_pct"])

    @patch("google_reports._ads_service")
    @patch("google_reports._search_client")
    def test_bad_inputs_before_network(self, search, ads):
        a, b = "2026-01-01", "2026-01-02"
        for args in [("123", a, b), ("1234567890", b, a),
                     ("1234567890", a, b + "' OR 1"), ("1234567890", a, b, 501)]:
            with self.assertRaises(ValueError):
                reports.google_ads_campaigns(*args)
        for args in [("example.com", a, b), ("sc-domain:example.com", a, b, "invalid")]:
            with self.assertRaises(ValueError):
                reports.search_console_performance(*args)
        search.assert_not_called()
        ads.assert_not_called()
