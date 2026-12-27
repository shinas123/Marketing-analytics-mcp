# Compare two periods in Meta Ads

Restart the MCP server after installing the update. Use the existing Meta Ads
credentials. The comparison makes two read-only account queries. No GA4 access
or new credentials are needed for this tool.

## Try it in Claude

> Use meta_compare_periods for act_123 from 2026-12-08 through 2026-12-14.
> Compare spend, click-through rate and cost per click. Flag missing data.

Replace act_123 with your own account ID. This compares December 8–14 with
December 1–7. Pick completed days in the ad account’s time zone.

| Field | Meaning |
| --- | --- |
| current, previous | Inclusive date ranges and metrics |
| spend | Total in account currency |
| impressions, clicks | Counts reported by Meta |
| ctr_pct | 100 × clicks / impressions |
| cpc | Spend / clicks |
| cpm | 1,000 × spend / impressions |
| relative_change_pct | 100 × (current − previous) / previous |

For example, a rise in CTR from 2% to 3% appears as 50% relative growth,
equivalent to one percentage point. Rates use totals before rounding.

A missing period returns null metrics and null changes. A zero denominator
returns null for that calculation. Avoid treating either as zero performance.
If access fails, check the account ID and token permissions with
meta_list_ad_accounts. Never paste tokens into an issue.

## Verify locally

From the project root with the existing requirements installed, run
`python -m unittest discover -s tests -p "test_*periods*.py" -v`.
Tests use simulated Meta responses. No ad spend or live credentials are needed.
