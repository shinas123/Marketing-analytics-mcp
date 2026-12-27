import unittest
from unittest.mock import Mock

from mcp.server.fastmcp import FastMCP
from meta_periods import register


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_registered_tool(self):
        server = FastMCP("test")
        fetch = Mock(return_value=[dict(spend="5", impressions="100", clicks="2")])
        register(server, fetch)
        tools = await server.list_tools()
        self.assertEqual(tools[0].name, "meta_compare_periods")
        self.assertEqual(set(tools[0].inputSchema["required"]), {"account_id", "since", "until"})
        result = await server.call_tool("meta_compare_periods", {
            "account_id": "1", "since": "2026-12-01", "until": "2026-12-07"})
        self.assertIn("relative_change_pct", str(result))
        self.assertEqual(fetch.call_count, 2)

    async def test_server_requests_account_data(self):
        from unittest.mock import patch

        with patch("dotenv.load_dotenv"), patch.dict("os.environ", {"META_ACCESS_TOKEN": ""}):
            import server

        with patch.object(server, "AdAccount") as account:
            insights = account.return_value.get_insights
            insights.side_effect = [
                [dict(spend="20", clicks="4", impressions="200")],
                [dict(spend="10", clicks="2", impressions="100")],
            ]
            result = await server.mcp.call_tool("meta_compare_periods", {
                "account_id": "123", "since": "2026-12-08", "until": "2026-12-14"})
            self.assertIn("relative_change_pct", str(result))
            account.assert_called_with("act_123")
            self.assertEqual(insights.call_count, 2)
            params = [entry.kwargs["params"] for entry in insights.call_args_list]
            self.assertEqual([p["level"] for p in params], ["account", "account"])
            self.assertEqual(params[1]["time_range"], {"since": "2026-12-01", "until": "2026-12-07"})
