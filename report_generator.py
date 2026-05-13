"""Marketing report generator: Meta Ads + GA4 -> branded PDF.

Usage:
    python report_generator.py --period weekly
    python report_generator.py --period monthly
    python report_generator.py --period custom --since 2026-04-01 --until 2026-04-30

Defaults pull from .env:
    META_ACCOUNT_ID    (e.g. act_1234567890)
    GA4_PROPERTY_ID    (e.g. 123456789)
    BRAND_NAME         (e.g. "Acme Corp" - used in PDF header/email)
"""
from __future__ import annotations

import argparse
import io
import mimetypes
import os
import smtplib
import ssl
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from facebook_business.adobjects.adaccount import AdAccount
from facebook_business.adobjects.user import User
from facebook_business.api import FacebookAdsApi
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import DateRange, Dimension, Metric, OrderBy, RunReportRequest
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# Brand palette - override via env vars (BRAND_PRIMARY_HEX, BRAND_ACCENT_HEX).
BRAND_NAME = os.environ.get("BRAND_NAME", "Marketing")
BRAND_PRIMARY = colors.HexColor(os.environ.get("BRAND_PRIMARY_HEX", "#0B2545"))
BRAND_ACCENT = colors.HexColor(os.environ.get("BRAND_ACCENT_HEX", "#D4A017"))
BRAND_LIGHT = colors.HexColor("#EEF2F7")
BRAND_TEXT = colors.HexColor("#1A1A1A")
BRAND_MUTED = colors.HexColor("#6B7280")
GOOD = colors.HexColor("#1F8A45")
BAD = colors.HexColor("#C0392B")


# ============================== periods ==============================


@dataclass
class Period:
    label: str
    current_since: date
    current_until: date
    prior_since: date
    prior_until: date

    @property
    def days(self) -> int:
        return (self.current_until - self.current_since).days + 1

    def fmt(self, d: date) -> str:
        return d.strftime("%Y-%m-%d")


def build_period(period: str, since: str | None, until: str | None, anchor: date) -> Period:
    if period == "weekly":
        end = anchor - timedelta(days=1)
        start = end - timedelta(days=6)
        prior_end = start - timedelta(days=1)
        prior_start = prior_end - timedelta(days=6)
        return Period("Weekly", start, end, prior_start, prior_end)
    if period == "monthly":
        end = anchor - timedelta(days=1)
        start = end - timedelta(days=29)
        prior_end = start - timedelta(days=1)
        prior_start = prior_end - timedelta(days=29)
        return Period("Monthly", start, end, prior_start, prior_end)
    if period == "custom":
        if not (since and until):
            raise SystemExit("--since and --until required for --period custom")
        s = datetime.strptime(since, "%Y-%m-%d").date()
        u = datetime.strptime(until, "%Y-%m-%d").date()
        days = (u - s).days + 1
        prior_end = s - timedelta(days=1)
        prior_start = prior_end - timedelta(days=days - 1)
        return Period(f"{s} → {u}", s, u, prior_start, prior_end)
    raise SystemExit(f"Unknown period: {period}")


# ============================== Meta ==============================


def init_meta() -> None:
    token = os.environ["META_ACCESS_TOKEN"]
    secret = os.environ.get("META_APP_SECRET") or None
    FacebookAdsApi.init(access_token=token, app_secret=secret)


def meta_account_label(account_id: str) -> tuple[str, str]:
    me = User(fbid="me")
    for a in me.get_ad_accounts(fields=["id", "name", "currency"]):
        if a["id"] == account_id or a["id"] == f"act_{account_id.lstrip('act_')}":
            return a["name"], a.get("currency", "USD")
    return account_id, "USD"


def _action_value(actions: list[dict[str, Any]] | None, key: str) -> float:
    if not actions:
        return 0.0
    for a in actions:
        if a.get("action_type") == key:
            return float(a.get("value", 0) or 0)
    return 0.0


def meta_pull(account_id: str, since: date, until: date, level: str = "campaign") -> list[dict[str, Any]]:
    fields = [
        "campaign_name",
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
    ]
    params: dict[str, Any] = {
        "time_range": {"since": since.strftime("%Y-%m-%d"), "until": until.strftime("%Y-%m-%d")},
        "level": level,
        "limit": 500,
    }
    return [dict(i) for i in AdAccount(account_id).get_insights(fields=fields, params=params)]


def meta_summarize(rows: list[dict[str, Any]]) -> dict[str, float]:
    spend = sum(float(r.get("spend", 0) or 0) for r in rows)
    impr = sum(int(r.get("impressions", 0) or 0) for r in rows)
    clicks = sum(int(r.get("clicks", 0) or 0) for r in rows)
    reach = sum(int(r.get("reach", 0) or 0) for r in rows)
    leads = sum(_action_value(r.get("actions"), "lead") for r in rows)
    purchases = sum(_action_value(r.get("actions"), "purchase") for r in rows)
    revenue = sum(_action_value(r.get("action_values"), "purchase") for r in rows)
    return {
        "spend": spend,
        "impressions": impr,
        "clicks": clicks,
        "reach": reach,
        "leads": leads,
        "purchases": purchases,
        "revenue": revenue,
        "ctr": (clicks / impr * 100) if impr else 0.0,
        "cpc": (spend / clicks) if clicks else 0.0,
        "cpm": (spend / impr * 1000) if impr else 0.0,
        "cpl": (spend / leads) if leads else 0.0,
        "roas": (revenue / spend) if spend else 0.0,
    }


# ============================== GA4 ==============================


def ga4_client() -> BetaAnalyticsDataClient:
    return BetaAnalyticsDataClient()


def ga4_pull(client: BetaAnalyticsDataClient, property_id: str, dimensions: list[str], metrics: list[str], since: date, until: date, limit: int = 100, order_metric: str | None = None) -> list[dict[str, Any]]:
    req = RunReportRequest(
        property=f"properties/{property_id}",
        dimensions=[Dimension(name=d) for d in dimensions],
        metrics=[Metric(name=m) for m in metrics],
        date_ranges=[DateRange(start_date=since.strftime("%Y-%m-%d"), end_date=until.strftime("%Y-%m-%d"))],
        limit=limit,
        order_bys=[OrderBy(metric=OrderBy.MetricOrderBy(metric_name=order_metric), desc=True)] if order_metric else [],
    )
    resp = client.run_report(req)
    out = []
    for row in resp.rows:
        d = {}
        for i, dim in enumerate(req.dimensions):
            d[dim.name] = row.dimension_values[i].value
        for i, m in enumerate(req.metrics):
            v = row.metric_values[i].value
            try:
                d[m.name] = float(v)
            except ValueError:
                d[m.name] = v
        out.append(d)
    return out


def ga4_totals(rows: list[dict[str, Any]], metric: str) -> float:
    return sum(float(r.get(metric, 0) or 0) for r in rows)


# ============================== formatting ==============================


def pct_change(curr: float, prev: float) -> float | None:
    if prev == 0:
        return None
    return (curr - prev) / prev * 100


def fmt_money(v: float, currency: str) -> str:
    return f"{currency} {v:,.2f}"


def fmt_int(v: float) -> str:
    return f"{int(round(v)):,}"


def fmt_pct(v: float) -> str:
    return f"{v:.2f}%"


def fmt_delta(curr: float, prev: float, *, money: bool = False, lower_is_better: bool = False, currency: str = "") -> tuple[str, colors.Color]:
    delta = pct_change(curr, prev)
    if delta is None:
        return ("—", BRAND_MUTED)
    arrow = "▲" if delta >= 0 else "▼"
    sign_good = (delta < 0) if lower_is_better else (delta > 0)
    color = GOOD if sign_good else BAD
    if abs(delta) < 0.05:
        color = BRAND_MUTED
    return (f"{arrow} {abs(delta):.1f}%", color)


# ============================== charts ==============================


def chart_to_image(fig) -> Image:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    img = Image(buf)
    img.drawWidth = 16 * cm
    img.drawHeight = 7 * cm
    return img


def daily_sessions_chart(ga4_daily: list[dict[str, Any]]) -> Image:
    rows = sorted(ga4_daily, key=lambda r: r["date"])
    xs = [datetime.strptime(r["date"], "%Y%m%d").date() for r in rows]
    ys = [r.get("sessions", 0) for r in rows]
    fig, ax = plt.subplots(figsize=(10, 3.5))
    ax.plot(xs, ys, color="#0B2545", linewidth=2.2, marker="o", markersize=4)
    ax.fill_between(xs, ys, alpha=0.12, color="#0B2545")
    ax.set_title("Daily Sessions", fontsize=11, color="#1A1A1A", pad=10)
    ax.tick_params(axis="x", labelrotation=30, labelsize=8)
    ax.tick_params(axis="y", labelsize=8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    return chart_to_image(fig)


def campaign_spend_chart(rows: list[dict[str, Any]], currency: str) -> Image | None:
    if not rows:
        return None
    rows = sorted(rows, key=lambda r: float(r.get("spend", 0) or 0), reverse=True)[:8]
    names = [r.get("campaign_name", "—")[:28] for r in rows]
    spend = [float(r.get("spend", 0) or 0) for r in rows]
    fig, ax = plt.subplots(figsize=(10, 4))
    bars = ax.barh(names[::-1], spend[::-1], color="#D4A017")
    ax.set_title(f"Spend by Campaign ({currency})", fontsize=11, pad=10)
    ax.tick_params(labelsize=8)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for bar, val in zip(bars, spend[::-1]):
        ax.text(bar.get_width(), bar.get_y() + bar.get_height() / 2, f" {val:,.0f}", va="center", fontsize=8, color="#1A1A1A")
    ax.grid(axis="x", linestyle=":", alpha=0.4)
    return chart_to_image(fig)


# ============================== PDF ==============================


def styles():
    s = getSampleStyleSheet()
    s.add(ParagraphStyle("BrandTitle", parent=s["Title"], fontSize=22, textColor=BRAND_PRIMARY, spaceAfter=4, alignment=TA_LEFT))
    s.add(ParagraphStyle("BrandSubtitle", parent=s["Normal"], fontSize=11, textColor=BRAND_MUTED, spaceAfter=18))
    s.add(ParagraphStyle("BrandH2", parent=s["Heading2"], fontSize=14, textColor=BRAND_PRIMARY, spaceBefore=14, spaceAfter=8))
    s.add(ParagraphStyle("BrandBody", parent=s["BodyText"], fontSize=9.5, textColor=BRAND_TEXT, leading=13))
    s.add(ParagraphStyle("BrandCaption", parent=s["Normal"], fontSize=8, textColor=BRAND_MUTED, alignment=TA_CENTER))
    s.add(ParagraphStyle("KPIValue", parent=s["Normal"], fontSize=14, textColor=BRAND_PRIMARY, alignment=TA_CENTER, leading=16))
    s.add(ParagraphStyle("KPILabel", parent=s["Normal"], fontSize=8, textColor=BRAND_MUTED, alignment=TA_CENTER, leading=10))
    s.add(ParagraphStyle("KPIDelta", parent=s["Normal"], fontSize=8, alignment=TA_CENTER, leading=10))
    return s


def kpi_cell(label: str, value: str, delta_text: str, delta_color: colors.Color, st):
    delta_para = Paragraph(f'<font color="{delta_color.hexval()}">{delta_text}</font>', st["KPIDelta"])
    return [Paragraph(label, st["KPILabel"]), Paragraph(f"<b>{value}</b>", st["KPIValue"]), delta_para]


def kpi_grid(kpis: list[tuple[str, str, str, colors.Color]], st) -> Table:
    cells = [kpi_cell(l, v, dt, dc, st) for (l, v, dt, dc) in kpis]
    rows = [cells[i : i + 4] for i in range(0, len(cells), 4)]
    while len(rows[-1]) < 4:
        rows[-1].append([Paragraph("", st["KPILabel"])])
    t = Table(rows, colWidths=[4.4 * cm] * 4, rowHeights=[2.2 * cm] * len(rows))
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BRAND_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.4, colors.white),
                ("INNERGRID", (0, 0), (-1, -1), 4, colors.white),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return t


def styled_table(data: list[list[Any]], col_widths: list[float] | None = None) -> Table:
    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), BRAND_PRIMARY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BRAND_LIGHT]),
                ("LINEBELOW", (0, 0), (-1, 0), 1, colors.white),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return t


def header_footer(canvas, doc, period_label: str, account_label: str):
    canvas.saveState()
    width, height = A4
    # header band
    canvas.setFillColor(BRAND_PRIMARY)
    canvas.rect(0, height - 1.6 * cm, width, 1.6 * cm, fill=1, stroke=0)
    canvas.setFillColor(BRAND_ACCENT)
    canvas.rect(0, height - 1.65 * cm, width, 0.05 * cm, fill=1, stroke=0)
    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 10)
    canvas.drawString(1.5 * cm, height - 1.0 * cm, f"{BRAND_NAME} - Marketing Performance Report")
    canvas.setFont("Helvetica", 8)
    canvas.drawRightString(width - 1.5 * cm, height - 1.0 * cm, f"{period_label} · {account_label}")
    # footer
    canvas.setFillColor(BRAND_MUTED)
    canvas.setFont("Helvetica", 7.5)
    canvas.drawString(1.5 * cm, 0.8 * cm, f"Generated {datetime.now():%Y-%m-%d %H:%M} - {BRAND_NAME}")
    canvas.drawRightString(width - 1.5 * cm, 0.8 * cm, f"Page {doc.page}")
    canvas.restoreState()


# ============================== build ==============================


def build_report(meta_account_id: str, ga4_property_id: str, period: Period, output: Path) -> dict[str, Any]:
    init_meta()
    account_name, currency = meta_account_label(meta_account_id)
    ga4 = ga4_client()

    print(f"[meta] pulling {period.fmt(period.current_since)} to {period.fmt(period.current_until)}")
    meta_curr_campaigns = meta_pull(meta_account_id, period.current_since, period.current_until, level="campaign")
    meta_curr_total = meta_summarize(meta_curr_campaigns)
    print(f"[meta] pulling prior {period.fmt(period.prior_since)} to {period.fmt(period.prior_until)}")
    meta_prev_campaigns = meta_pull(meta_account_id, period.prior_since, period.prior_until, level="campaign")
    meta_prev_total = meta_summarize(meta_prev_campaigns)

    print("[ga4] pulling daily")
    ga_daily = ga4_pull(ga4, ga4_property_id, ["date"], ["sessions", "activeUsers", "screenPageViews", "conversions"], period.current_since, period.current_until, limit=400)
    ga_daily_prev = ga4_pull(ga4, ga4_property_id, ["date"], ["sessions", "activeUsers"], period.prior_since, period.prior_until, limit=400)
    print("[ga4] pulling sources & pages")
    ga_sources = ga4_pull(ga4, ga4_property_id, ["sessionSourceMedium"], ["sessions", "activeUsers", "conversions"], period.current_since, period.current_until, limit=10, order_metric="sessions")
    ga_pages = ga4_pull(ga4, ga4_property_id, ["pagePath"], ["screenPageViews", "activeUsers"], period.current_since, period.current_until, limit=10, order_metric="screenPageViews")
    ga_country = ga4_pull(ga4, ga4_property_id, ["country"], ["sessions", "activeUsers"], period.current_since, period.current_until, limit=8, order_metric="sessions")

    ga_curr = {
        "sessions": ga4_totals(ga_daily, "sessions"),
        "users": ga4_totals(ga_daily, "activeUsers"),
        "pageviews": ga4_totals(ga_daily, "screenPageViews"),
        "conversions": ga4_totals(ga_daily, "conversions"),
    }
    ga_prev = {
        "sessions": ga4_totals(ga_daily_prev, "sessions"),
        "users": ga4_totals(ga_daily_prev, "activeUsers"),
    }

    st = styles()
    output.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(output), pagesize=A4, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=2.2 * cm, bottomMargin=1.5 * cm, title=f"{BRAND_NAME} Marketing Report - {period.label}", author=BRAND_NAME)

    story: list[Any] = []
    story.append(Paragraph(f"{period.label} Marketing Report", st["BrandTitle"]))
    story.append(
        Paragraph(
            f"<b>Period:</b> {period.fmt(period.current_since)} → {period.fmt(period.current_until)} "
            f"({period.days} days) &nbsp;·&nbsp; "
            f"<b>vs.</b> {period.fmt(period.prior_since)} → {period.fmt(period.prior_until)}",
            st["BrandSubtitle"],
        )
    )

    # KPI grid
    def d_money(c, p):
        return fmt_delta(c, p, lower_is_better=False, currency=currency)

    def d_low(c, p):
        return fmt_delta(c, p, lower_is_better=True)

    def d_high(c, p):
        return fmt_delta(c, p, lower_is_better=False)

    def kpi(label: str, value: str, delta: tuple[str, colors.Color]) -> tuple[str, str, str, colors.Color]:
        return (label, value, delta[0], delta[1])

    cpl_value = fmt_money(meta_curr_total["cpl"], currency) if meta_curr_total["leads"] else "—"
    cpl_delta = d_low(meta_curr_total["cpl"], meta_prev_total["cpl"]) if (meta_curr_total["leads"] and meta_prev_total["leads"]) else ("—", BRAND_MUTED)

    kpis: list[tuple[str, str, str, colors.Color]] = [
        kpi("Ad Spend", fmt_money(meta_curr_total["spend"], currency), d_high(meta_curr_total["spend"], meta_prev_total["spend"])),
        kpi("Impressions", fmt_int(meta_curr_total["impressions"]), d_high(meta_curr_total["impressions"], meta_prev_total["impressions"])),
        kpi("Clicks", fmt_int(meta_curr_total["clicks"]), d_high(meta_curr_total["clicks"], meta_prev_total["clicks"])),
        kpi("CTR", fmt_pct(meta_curr_total["ctr"]), d_high(meta_curr_total["ctr"], meta_prev_total["ctr"])),
        kpi("CPC", fmt_money(meta_curr_total["cpc"], currency), d_low(meta_curr_total["cpc"], meta_prev_total["cpc"])),
        kpi("Leads", fmt_int(meta_curr_total["leads"]), d_high(meta_curr_total["leads"], meta_prev_total["leads"])),
        kpi("Cost / Lead", cpl_value, cpl_delta),
        kpi("Reach", fmt_int(meta_curr_total["reach"]), d_high(meta_curr_total["reach"], meta_prev_total["reach"])),
        kpi("GA4 Sessions", fmt_int(ga_curr["sessions"]), d_high(ga_curr["sessions"], ga_prev["sessions"])),
        kpi("GA4 Users", fmt_int(ga_curr["users"]), d_high(ga_curr["users"], ga_prev["users"])),
        ("GA4 Pageviews", fmt_int(ga_curr["pageviews"]), "—", BRAND_MUTED),
        ("GA4 Conversions", fmt_int(ga_curr["conversions"]), "—", BRAND_MUTED),
    ]
    story.append(Paragraph("Executive Summary", st["BrandH2"]))
    story.append(kpi_grid(kpis, st))

    # Headline narrative
    narrative_lines = []
    if meta_curr_total["spend"]:
        narrative_lines.append(f"Spent <b>{fmt_money(meta_curr_total['spend'], currency)}</b> on Meta Ads across {len([c for c in meta_curr_campaigns if float(c.get('spend', 0) or 0) > 0])} active campaigns, generating <b>{fmt_int(meta_curr_total['leads'])} leads</b> at <b>{fmt_money(meta_curr_total['cpl'], currency) if meta_curr_total['leads'] else 'n/a'}</b> per lead.")
    if ga_curr["sessions"]:
        s_delta = pct_change(ga_curr["sessions"], ga_prev["sessions"])
        delta_txt = f" ({s_delta:+.1f}% vs prior)" if s_delta is not None else ""
        narrative_lines.append(f"Website attracted <b>{fmt_int(ga_curr['sessions'])} sessions</b> from <b>{fmt_int(ga_curr['users'])} users</b>{delta_txt}.")
    if narrative_lines:
        story.append(Spacer(1, 6))
        for line in narrative_lines:
            story.append(Paragraph(line, st["BrandBody"]))

    # Page 2 — Meta Ads
    story.append(PageBreak())
    story.append(Paragraph("Meta Ads — Campaign Detail", st["BrandH2"]))
    if meta_curr_campaigns:
        camp_rows = sorted(meta_curr_campaigns, key=lambda r: float(r.get("spend", 0) or 0), reverse=True)
        header = ["Campaign", "Spend", "Impr.", "Clicks", "CTR", "CPC", "Leads", "CPL"]
        body = []
        for r in camp_rows:
            spend = float(r.get("spend", 0) or 0)
            impr = int(r.get("impressions", 0) or 0)
            clicks = int(r.get("clicks", 0) or 0)
            leads = _action_value(r.get("actions"), "lead")
            ctr = (clicks / impr * 100) if impr else 0
            cpc = (spend / clicks) if clicks else 0
            cpl = (spend / leads) if leads else 0
            body.append([
                Paragraph(str(r.get("campaign_name", "—"))[:42], st["BrandBody"]),
                fmt_money(spend, currency),
                fmt_int(impr),
                fmt_int(clicks),
                fmt_pct(ctr),
                fmt_money(cpc, currency) if cpc else "—",
                fmt_int(leads),
                fmt_money(cpl, currency) if cpl else "—",
            ])
        story.append(styled_table([header] + body, col_widths=[5.6 * cm, 2.0 * cm, 1.7 * cm, 1.5 * cm, 1.4 * cm, 1.7 * cm, 1.3 * cm, 1.8 * cm]))
        ch = campaign_spend_chart(meta_curr_campaigns, currency)
        if ch:
            story.append(Spacer(1, 12))
            story.append(ch)
    else:
        story.append(Paragraph("No campaign data in this window.", st["BrandBody"]))

    # Page 3 — GA4
    story.append(PageBreak())
    story.append(Paragraph("Website (GA4) — Traffic Overview", st["BrandH2"]))
    if ga_daily:
        story.append(daily_sessions_chart(ga_daily))
        story.append(Spacer(1, 10))

    if ga_sources:
        story.append(Paragraph("Top Traffic Sources", st["BrandH2"]))
        rows = [["Source / Medium", "Sessions", "Users", "Conversions"]]
        for s in ga_sources:
            rows.append([Paragraph(str(s.get("sessionSourceMedium", "—"))[:48], st["BrandBody"]), fmt_int(s.get("sessions", 0)), fmt_int(s.get("activeUsers", 0)), fmt_int(s.get("conversions", 0))])
        story.append(styled_table(rows, col_widths=[8 * cm, 3 * cm, 2.5 * cm, 3 * cm]))
        story.append(Spacer(1, 12))

    if ga_pages:
        story.append(Paragraph("Top Landing Pages", st["BrandH2"]))
        rows = [["Page", "Pageviews", "Users"]]
        for p in ga_pages:
            rows.append([Paragraph(str(p.get("pagePath", "—"))[:60], st["BrandBody"]), fmt_int(p.get("screenPageViews", 0)), fmt_int(p.get("activeUsers", 0))])
        story.append(styled_table(rows, col_widths=[10 * cm, 3 * cm, 3.5 * cm]))
        story.append(Spacer(1, 12))

    if ga_country:
        story.append(Paragraph("Top Countries", st["BrandH2"]))
        rows = [["Country", "Sessions", "Users"]]
        for c in ga_country:
            rows.append([Paragraph(str(c.get("country", "—")), st["BrandBody"]), fmt_int(c.get("sessions", 0)), fmt_int(c.get("activeUsers", 0))])
        story.append(styled_table(rows, col_widths=[10 * cm, 3 * cm, 3.5 * cm]))

    # Notes
    story.append(PageBreak())
    story.append(Paragraph("Notes & Methodology", st["BrandH2"]))
    notes = [
        f"<b>Data sources:</b> Meta Marketing API v20 (account {meta_account_id}), Google Analytics Data API v1beta (property {ga4_property_id}).",
        f"<b>Currency:</b> {currency}. Meta values reported in {currency} as set on the ad account.",
        "<b>Lead count:</b> Meta <i>action_type='lead'</i> aggregates lead-form submissions and on-site lead conversions for the time window.",
        "<b>Comparison:</b> period-over-period delta vs. immediately preceding window of equal length.",
        "<b>Attribution:</b> Meta uses default attribution settings (typically 7d-click, 1d-view). GA4 sessions are last-non-direct attribution. Cross-platform numbers will not match perfectly — that is expected.",
        "<b>Timezone:</b> Meta account timezone is Asia/Dubai; GA4 reports use property timezone. Day boundaries can differ by up to a few hours.",
    ]
    for n in notes:
        story.append(Paragraph(n, st["BrandBody"]))
        story.append(Spacer(1, 4))

    on_page = lambda c, d: header_footer(c, d, period.label, account_name)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    print(f"[ok] wrote {output}")

    return {
        "account_name": account_name,
        "currency": currency,
        "meta_curr": meta_curr_total,
        "meta_prev": meta_prev_total,
        "ga_curr": ga_curr,
        "ga_prev": ga_prev,
    }


# ============================== email ==============================


def _delta_html(curr: float, prev: float, lower_is_better: bool = False) -> str:
    if not prev:
        return '<span style="color:#6B7280">—</span>'
    delta = (curr - prev) / prev * 100
    arrow = "▲" if delta >= 0 else "▼"
    sign_good = (delta < 0) if lower_is_better else (delta > 0)
    color = "#1F8A45" if sign_good else "#C0392B"
    if abs(delta) < 0.05:
        color = "#6B7280"
    return f'<span style="color:{color};font-weight:600">{arrow} {abs(delta):.1f}%</span>'


def build_email_html(period: Period, summary: dict[str, Any]) -> str:
    cur = summary["meta_curr"]
    prev = summary["meta_prev"]
    gc = summary["ga_curr"]
    gp = summary["ga_prev"]
    currency = summary["currency"]

    def row(label: str, value: str, delta_html: str) -> str:
        return f'<tr><td style="padding:6px 14px;border-bottom:1px solid #EEF2F7;color:#1A1A1A;font-size:14px">{label}</td><td style="padding:6px 14px;border-bottom:1px solid #EEF2F7;color:#0B2545;font-weight:600;font-size:14px;text-align:right">{value}</td><td style="padding:6px 14px;border-bottom:1px solid #EEF2F7;text-align:right;font-size:13px">{delta_html}</td></tr>'

    rows = [
        row("Ad Spend", f"{currency} {cur['spend']:,.2f}", _delta_html(cur["spend"], prev["spend"])),
        row("Impressions", f"{int(cur['impressions']):,}", _delta_html(cur["impressions"], prev["impressions"])),
        row("Clicks", f"{int(cur['clicks']):,}", _delta_html(cur["clicks"], prev["clicks"])),
        row("CTR", f"{cur['ctr']:.2f}%", _delta_html(cur["ctr"], prev["ctr"])),
        row("CPC", f"{currency} {cur['cpc']:.2f}", _delta_html(cur["cpc"], prev["cpc"], lower_is_better=True)),
        row("Leads", f"{int(cur['leads']):,}", _delta_html(cur["leads"], prev["leads"])),
        row("Cost / Lead", f"{currency} {cur['cpl']:.2f}" if cur["leads"] else "—", _delta_html(cur["cpl"], prev["cpl"], lower_is_better=True) if (cur["leads"] and prev["leads"]) else '<span style="color:#6B7280">—</span>'),
        row("GA4 Sessions", f"{int(gc['sessions']):,}", _delta_html(gc["sessions"], gp["sessions"])),
        row("GA4 Users", f"{int(gc['users']):,}", _delta_html(gc["users"], gp["users"])),
        row("GA4 Conversions", f"{int(gc['conversions']):,}", '<span style="color:#6B7280">—</span>'),
    ]

    return f"""<!DOCTYPE html>
<html><body style="font-family:Helvetica,Arial,sans-serif;background:#F7F9FC;margin:0;padding:24px">
  <div style="max-width:640px;margin:0 auto;background:#FFFFFF;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,0.06)">
    <div style="background:#0B2545;color:#FFFFFF;padding:22px 28px;border-bottom:3px solid #D4A017">
      <div style="font-size:12px;letter-spacing:1.5px;opacity:0.75">{BRAND_NAME.upper()}</div>
      <div style="font-size:20px;font-weight:600;margin-top:4px">{period.label} Marketing Report</div>
      <div style="font-size:13px;opacity:0.85;margin-top:2px">{period.fmt(period.current_since)} → {period.fmt(period.current_until)} &nbsp;·&nbsp; vs. prior {period.days} days</div>
    </div>
    <div style="padding:22px 28px">
      <p style="margin:0 0 18px;color:#1A1A1A;font-size:14px;line-height:1.55">Hi team,<br/><br/>Below is the headline summary for the {period.label.lower()} period. Full detail (per-campaign breakdown, GA4 traffic sources, daily charts) is in the attached PDF.</p>
      <table style="width:100%;border-collapse:collapse">
        <thead><tr><th style="text-align:left;padding:8px 14px;background:#EEF2F7;color:#0B2545;font-size:12px;letter-spacing:0.5px">METRIC</th><th style="text-align:right;padding:8px 14px;background:#EEF2F7;color:#0B2545;font-size:12px;letter-spacing:0.5px">VALUE</th><th style="text-align:right;padding:8px 14px;background:#EEF2F7;color:#0B2545;font-size:12px;letter-spacing:0.5px">vs PRIOR</th></tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
      <p style="margin:20px 0 0;color:#6B7280;font-size:12px;line-height:1.5">Data sources: Meta Marketing API + Google Analytics 4 ({summary['account_name']}). Generated {datetime.now():%Y-%m-%d %H:%M}. This is an automated report - reply to this email if anything looks off.</p>
    </div>
  </div>
</body></html>"""


def send_email_report(recipients: list[str], subject: str, html_body: str, pdf_path: Path) -> None:
    host = os.environ["SMTP_HOST"]
    port = int(os.environ["SMTP_PORT"])
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_APP_PASSWORD"]
    sender = os.environ.get("REPORT_EMAIL_FROM", user)

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{BRAND_NAME} Marketing <{sender}>"
    msg["To"] = ", ".join(recipients)
    msg.set_content("This report requires an HTML-capable email client. The PDF attachment contains the full report.")
    msg.add_alternative(html_body, subtype="html")

    ctype, _ = mimetypes.guess_type(str(pdf_path))
    maintype, subtype = (ctype or "application/pdf").split("/", 1)
    with open(pdf_path, "rb") as f:
        msg.add_attachment(f.read(), maintype=maintype, subtype=subtype, filename=pdf_path.name)

    print(f"[email] sending to {recipients}")
    ctx = ssl.create_default_context()
    with smtplib.SMTP(host, port) as s:
        s.starttls(context=ctx)
        s.login(user, password)
        s.send_message(msg)
    print(f"[email] sent: {subject}")


# ============================== cli ==============================


def main() -> None:
    p = argparse.ArgumentParser(description="Generate Meta Ads + GA4 PDF report")
    p.add_argument("--period", choices=["weekly", "monthly", "custom"], default="weekly")
    p.add_argument("--since", help="YYYY-MM-DD (custom only)")
    p.add_argument("--until", help="YYYY-MM-DD (custom only)")
    p.add_argument("--meta-account", default=os.environ.get("META_ACCOUNT_ID"))
    p.add_argument("--ga4-property", default=os.environ.get("GA4_PROPERTY_ID"))
    p.add_argument("--anchor", help="Override 'today' as YYYY-MM-DD (testing)")
    p.add_argument("--output", help="Output PDF path")
    p.add_argument("--email", action="store_true", help="Email PDF + HTML summary to REPORT_EMAIL_TO recipients")
    p.add_argument("--email-to", help="Comma-separated override for recipients (otherwise REPORT_EMAIL_TO)")
    args = p.parse_args()

    if not args.meta_account:
        raise SystemExit("Missing --meta-account or META_ACCOUNT_ID in .env")
    if not args.ga4_property:
        raise SystemExit("Missing --ga4-property or GA4_PROPERTY_ID in .env")

    anchor = datetime.strptime(args.anchor, "%Y-%m-%d").date() if args.anchor else date.today()
    period = build_period(args.period, args.since, args.until, anchor)

    if args.output:
        out = Path(args.output)
    else:
        slug = period.label.lower().replace(" ", "_").replace("→", "to")
        stamp = period.current_until.strftime("%Y-%m-%d")
        out = Path(__file__).parent / "reports" / f"marketing_{slug}_{stamp}.pdf"

    summary = build_report(args.meta_account, args.ga4_property, period, out)

    if args.email:
        recipients_raw = args.email_to or os.environ.get("REPORT_EMAIL_TO", "")
        recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]
        if not recipients:
            raise SystemExit("No email recipients (set REPORT_EMAIL_TO or pass --email-to)")
        subject = f"{BRAND_NAME} Marketing Report - {period.label} - {period.fmt(period.current_since)} to {period.fmt(period.current_until)}"
        html = build_email_html(period, summary)
        send_email_report(recipients, subject, html, out)


if __name__ == "__main__":
    main()
