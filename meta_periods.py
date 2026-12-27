"""Compare adjacent Meta Ads periods using the server's read-only insights tool."""

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

BASE = ("spend", "impressions", "clicks")


def _summary(rows):
    if not rows:
        return None
    totals = dict.fromkeys(BASE, Decimal(0))
    for row in rows:
        for key in BASE:
            try:
                number = Decimal(str(row[key]))
            except (KeyError, InvalidOperation) as exc:
                raise ValueError(f"Missing or invalid Meta metric: {key}") from exc
            if not number.is_finite() or number < 0:
                raise ValueError(f"Invalid Meta metric: {key}")
            if key != "spend" and number != int(number):
                raise ValueError(f"Invalid count: {key}")
            totals[key] += number
    spend, impressions, clicks = (totals[k] for k in BASE)
    totals["ctr_pct"] = 100 * clicks / impressions if impressions else None
    totals["cpc"] = spend / clicks if clicks else None
    totals["cpm"] = 1000 * spend / impressions if impressions else None
    return totals


def _rounded(metrics):
    return {key: None if value is None else float(round(value, 4))
            for key, value in metrics.items()}


def compare(fetch, account_id, since, until):
    try:
        start, end = date.fromisoformat(since), date.fromisoformat(until)
        if start.isoformat() != since or end.isoformat() != until or end < start:
            raise ValueError
        days = (end - start).days + 1
        prior = start - timedelta(days=days)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Use YYYY-MM-DD dates in order with room for a prior period.") from exc

    def period(first, last):
        a, b = first.isoformat(), last.isoformat()
        metrics = _summary(fetch(account_id, a, b, level="account"))
        return {"since": a, "until": b,
                "metrics": _rounded(metrics) if metrics else None}, metrics

    current, now = period(start, end)
    previous, old = period(prior, start - timedelta(days=1))
    changes = None
    if now and old:
        changes = _rounded({
            key: 100 * (value - old[key]) / old[key]
            if value is not None and old[key] else None
            for key, value in now.items()
        })
    return {"days_per_period": days, "current": current, "previous": previous,
            "relative_change_pct": changes}


def register(mcp, fetch):
    @mcp.tool()
    def meta_compare_periods(account_id: str, since: str, until: str) -> dict[str, Any]:
        """Compare one Meta ad account with the immediately preceding equal period.

        Use inclusive YYYY-MM-DD dates. Amounts use account currency. CTR is a
        percentage. All changes are relative percentages. Null means unavailable
        or undefined, including zero baselines. Makes two read-only queries.
        """
        return compare(fetch, account_id, since, until)
