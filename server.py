"""Marketing Analytics MCP server: Meta Ads + GA4."""
from __future__ import annotations

import os
from typing import Any

if __package__:
    from .meta_periods import register as register_period_comparison
    from .google_reports import google_ads_campaigns, search_console_performance
else:
    from meta_periods import register as register_period_comparison
    from google_reports import google_ads_campaigns, search_console_performance
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

if not __package__:
    load_dotenv()

# --- Meta setup ---
from facebook_business.api import FacebookAdsApi
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.user import User

_META_TOKEN = os.environ.get("META_ACCESS_TOKEN")
_META_APP_SECRET = os.environ.get("META_APP_SECRET")
if _META_TOKEN:
    FacebookAdsApi.init(access_token=_META_TOKEN, app_secret=_META_APP_SECRET or None)

# --- GA4 setup (uses Application Default Credentials) ---
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import (
    DateRange,
    Dimension,
    Metric,
    OrderBy,
    RunRealtimeReportRequest,
    RunReportRequest,
)

_ga4_client: BetaAnalyticsDataClient | None = None


def _ga4() -> BetaAnalyticsDataClient:
    global _ga4_client
    if _ga4_client is None:
        _ga4_client = BetaAnalyticsDataClient()
    return _ga4_client


def _normalize_account_id(account_id: str) -> str:
    return account_id if account_id.startswith("act_") else f"act_{account_id}"


mcp = FastMCP("marketing-analytics")
mcp.tool()(google_ads_campaigns)
mcp.tool()(search_console_performance)


# =============== Meta tools ===============

@mcp.tool()
def meta_list_ad_accounts() -> list[dict[str, Any]]:
    """List Meta ad accounts the configured access token can read.

    Returns id, name, status, currency, timezone for each account.
    """
    me = User(fbid="me")
    accounts = me.get_ad_accounts(
        fields=["id", "name", "account_status", "currency", "timezone_name"]
    )
    return [dict(a) for a in accounts]


@mcp.tool()
def meta_campaign_insights(
    account_id: str,
    since: str,
    until: str,
    level: str = "campaign",
    breakdowns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Get Meta Ads insights (spend, impressions, clicks, ROAS, conversions).

    Args:
        account_id: Ad account ID, with or without 'act_' prefix.
        since: Start date 'YYYY-MM-DD'.
        until: End date 'YYYY-MM-DD' (inclusive).
        level: One of 'account', 'campaign', 'adset', 'ad'.
        breakdowns: Optional dimensions, e.g. ['age','gender'], ['country'],
                    ['publisher_platform'], ['device_platform'].
    """
    fields = [
        "campaign_name",
        "adset_name",
        "ad_name",
        "spend",
        "impressions",
        "clicks",
        "ctr",
        "cpc",
        "cpm",
        "reach",
        "frequency",
        "actions",
        "action_values",
        "purchase_roas",
        "website_purchase_roas",
        "cost_per_action_type",
    ]
    params: dict[str, Any] = {
        "time_range": {"since": since, "until": until},
        "level": level,
        "limit": 500,
    }
    if breakdowns:
        params["breakdowns"] = breakdowns

    insights = AdAccount(_normalize_account_id(account_id)).get_insights(
        fields=fields, params=params
    )
    return [dict(i) for i in insights]


register_period_comparison(mcp, meta_campaign_insights)


@mcp.tool()
def meta_list_campaigns(account_id: str, status: str = "ACTIVE") -> list[dict[str, Any]]:
    """List campaigns in an ad account.

    Args:
        account_id: Ad account ID, with or without 'act_' prefix.
        status: 'ACTIVE', 'PAUSED', 'ARCHIVED', or 'ALL'.
    """
    fields = ["id", "name", "status", "objective", "daily_budget", "lifetime_budget", "start_time", "stop_time"]
    params: dict[str, Any] = {"limit": 200}
    if status != "ALL":
        params["effective_status"] = [status]
    campaigns = AdAccount(_normalize_account_id(account_id)).get_campaigns(
        fields=fields, params=params
    )
    return [dict(c) for c in campaigns]


# =============== GA4 tools ===============

@mcp.tool()
def ga4_run_report(
    property_id: str,
    dimensions: list[str],
    metrics: list[str],
    start_date: str = "7daysAgo",
    end_date: str = "today",
    limit: int = 100,
    order_by_metric: str | None = None,
    order_desc: bool = True,
) -> dict[str, Any]:
    """Run a GA4 report.

    Args:
        property_id: 9-digit GA4 property ID, e.g. '506177399'.
        dimensions: List like ['date','sessionSourceMedium','pagePath','country'].
        metrics: List like ['sessions','activeUsers','screenPageViews',
                 'conversions','purchaseRevenue','engagementRate'].
        start_date / end_date: 'YYYY-MM-DD' or relative ('7daysAgo','30daysAgo','today','yesterday').
        limit: Max rows.
        order_by_metric: Optional metric name to sort by.
        order_desc: Sort descending if True.
    """
    req = RunReportRequest(
        property=f"properties/{property_id}",
        dimensions=[Dimension(name=d) for d in dimensions],
        metrics=[Metric(name=m) for m in metrics],
        date_ranges=[DateRange(start_date=start_date, end_date=end_date)],
        limit=limit,
        order_bys=(
            [OrderBy(metric=OrderBy.MetricOrderBy(metric_name=order_by_metric), desc=order_desc)]
            if order_by_metric
            else []
        ),
    )
    resp = _ga4().run_report(req)

    rows: list[dict[str, Any]] = []
    for row in resp.rows:
        out: dict[str, Any] = {}
        for i, d in enumerate(req.dimensions):
            out[d.name] = row.dimension_values[i].value
        for i, m in enumerate(req.metrics):
            out[m.name] = row.metric_values[i].value
        rows.append(out)

    return {
        "rows": rows,
        "row_count": resp.row_count,
        "totals": [
            {m.name: t.metric_values[i].value for i, m in enumerate(req.metrics)}
            for t in resp.totals
        ],
    }


@mcp.tool()
def ga4_realtime(
    property_id: str,
    metrics: list[str] | None = None,
    dimensions: list[str] | None = None,
) -> dict[str, Any]:
    """GA4 realtime report (last 30 minutes of activity).

    Args:
        property_id: 9-digit GA4 property ID.
        metrics: Defaults to ['activeUsers'].
        dimensions: Defaults to ['country'].
    """
    metrics = metrics or ["activeUsers"]
    dimensions = dimensions or ["country"]
    req = RunRealtimeReportRequest(
        property=f"properties/{property_id}",
        dimensions=[Dimension(name=d) for d in dimensions],
        metrics=[Metric(name=m) for m in metrics],
    )
    resp = _ga4().run_realtime_report(req)
    rows: list[dict[str, Any]] = []
    for row in resp.rows:
        out: dict[str, Any] = {}
        for i, d in enumerate(req.dimensions):
            out[d.name] = row.dimension_values[i].value
        for i, m in enumerate(req.metrics):
            out[m.name] = row.metric_values[i].value
        rows.append(out)
    return {"rows": rows}


# =============== Cross-source tool ===============

@mcp.tool()
def channel_roas_summary(
    meta_account_id: str,
    ga4_property_id: str,
    since: str,
    until: str,
) -> dict[str, Any]:
    """Combined view: Meta ad spend vs. GA4 sessions/conversions across the same window.

    Returns Meta totals + GA4 traffic breakdown by source/medium for the given date range.
    Use this for quick sanity-checking attribution across platforms.
    """
    meta_rows = meta_campaign_insights(
        account_id=meta_account_id, since=since, until=until, level="account"
    )
    ga4_rows = ga4_run_report(
        property_id=ga4_property_id,
        dimensions=["sessionSourceMedium"],
        metrics=["sessions", "activeUsers", "conversions", "purchaseRevenue"],
        start_date=since,
        end_date=until,
        limit=50,
        order_by_metric="sessions",
        order_desc=True,
    )
    return {"meta": meta_rows, "ga4": ga4_rows}


def main():
    mcp.run()


if __name__ == "__main__":
    main()
