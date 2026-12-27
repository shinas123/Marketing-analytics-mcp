# Marketing Analytics MCP

A [Model Context Protocol](https://modelcontextprotocol.io/) server that gives **Claude** direct, read-only access to **Meta Ads, Google Analytics 4, Search Console and Google Ads** — plus a one-command branded PDF report generator that emails weekly/monthly performance digests on a schedule.

Built so a marketing team can ask Claude *"how did our top-of-funnel campaigns do last week vs prior?"* in plain English and get a real answer from live data, or wake up to a branded PDF in their inbox every Monday morning.

---

## What's in the box

### 1. The MCP server (`server.py`)

Exposes 9 tools to Claude Desktop or Claude Code:

| Tool | What it does |
| --- | --- |
| `search_console_performance` | Top organic search queries, pages, countries or devices by clicks |
| `google_ads_campaigns` | Google Ads campaigns by spend, with clicks, CTR and conversions |
| `meta_list_ad_accounts` | List Meta ad accounts the token can read |
| `meta_list_campaigns` | List campaigns in an account |
| [`meta_compare_periods`](docs/meta-periods.md) | Compare account spend, impressions, clicks, CTR, CPC and CPM with the preceding period of equal length |
| `meta_campaign_insights` | Spend, ROAS, CPL, conversions by campaign/adset/ad — with optional breakdowns (age, gender, country, placement, device) |
| `ga4_run_report` | Generic GA4 report — any dimensions x metrics x date range |
| `ga4_realtime` | Last-30-min active users |
| `channel_roas_summary` | Combined Meta + GA4 view for the same window |

See [Google report setup and sample prompts](https://github.com/shinas123/Marketing-analytics-mcp/blob/main/docs/google-reports.md). Each report uses the account or property you specify, subject to the configured credentials.

### 2. The PDF report generator (`report_generator.py`)

One command produces a multi-page A4 PDF with:
- Executive KPI grid (spend, CTR, CPC, CPL, leads, GA4 sessions/users/conversions — each with vs-prior-period delta)
- Per-campaign Meta detail table + spend-by-campaign chart
- GA4 daily-sessions chart, top sources, top landing pages, top countries
- Methodology footnotes

Then `--email` ships it as an HTML+PDF email to your team via SMTP.

### 3. Scheduling

Two `.bat.example` templates wire it into Windows Task Scheduler so reports land every Monday 08:00 (weekly) and 1st of each month 08:00 (monthly). One-time setup, fully autonomous after.

---

## Quick start

### 1. Install

Use Python 3.11 or later. For an MCP-only install from the repository root,
run `python -m pip install .` and start `shinas-marketing-mcp`. The installed
command reads credentials from the process environment. For PDF reports,
scheduling and local .env support, use the source checkout below.

```powershell
git clone https://github.com/shinas123/Marketing-analytics-mcp.git
cd Marketing-analytics-mcp
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Meta credentials

1. Create a system user at [business.facebook.com](https://business.facebook.com) -> Business Settings -> System Users.
2. Assign your ad account(s) as assets.
3. Generate a token with `ads_read` permission. Set expiry to `Never`.
4. Grab your app secret from [developers.facebook.com](https://developers.facebook.com).

```powershell
copy .env.example .env
notepad .env
```

Fill in `META_ACCESS_TOKEN`, `META_APP_SECRET`, defaults, and branding.

### 3. Configure GA4 credentials

Uses Application Default Credentials — no JSON keys to manage:

```powershell
gcloud auth application-default login --scopes="https://www.googleapis.com/auth/analytics.readonly,https://www.googleapis.com/auth/cloud-platform"
gcloud auth application-default set-quota-project YOUR_GCP_PROJECT_ID
```

Add the Google account behind ADC as a Viewer on each GA4 property you want to read.

### 4. Smoke test

```powershell
.\.venv\Scripts\python.exe -c "from server import meta_list_ad_accounts; print(meta_list_ad_accounts())"
```

You should see your ad accounts printed back as JSON.

---

## Use with Claude

### Claude Desktop

Edit `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "marketing-analytics": {
      "command": "C:\\path\\to\\marketing-analytics-mcp\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\marketing-analytics-mcp\\server.py"]
    }
  }
}
```

Restart Claude Desktop. The tools appear in the tools menu.

### Claude Code

```powershell
claude mcp add marketing-analytics "C:\path\to\marketing-analytics-mcp\.venv\Scripts\python.exe" "C:\path\to\marketing-analytics-mcp\server.py" --scope user
```

`claude mcp list` to verify. The tools are then available in any Claude Code session.

### Example prompts

> *"Use meta_compare_periods for act_1234567890 from 2026-12-08 through 2026-12-14. Did spend grow faster than clicks?"*

> *"Pull last 30 days of Meta campaign performance for account act_1234567890, broken down by country. Which 3 countries have the best CPL?"*

> *"Compare GA4 sessions for the last 7 days vs the 7 before that for property 123456789. Where's the biggest drop coming from?"*

> *"Give me a combined Meta + GA4 ROAS summary for May and call out anything that needs attention."*

---

## Generating PDF reports

### Weekly (last 7 days vs prior 7)

```powershell
.\.venv\Scripts\python.exe report_generator.py --period weekly
```

### Monthly (last 30 days vs prior 30)

```powershell
.\.venv\Scripts\python.exe report_generator.py --period monthly
```

### Custom range

```powershell
.\.venv\Scripts\python.exe report_generator.py --period custom --since 2026-04-01 --until 2026-04-30
```

### Different account / property

```powershell
.\.venv\Scripts\python.exe report_generator.py --period weekly --meta-account act_9999999999 --ga4-property 999999999
```

PDFs land in `reports/`, named `marketing_<period>_<end-date>.pdf`.

### Auto-email

Add `--email` to send PDF + an HTML KPI summary to `REPORT_EMAIL_TO` recipients:

```powershell
.\.venv\Scripts\python.exe report_generator.py --period weekly --email
```

SMTP creds come from `.env` (Gmail App Password works fine).

### Scheduling (Windows)

Copy `run_weekly.bat.example` -> `run_weekly.bat` and `run_monthly.bat.example` -> `run_monthly.bat`. Then register with Task Scheduler:

```powershell
# Weekly: every Monday 08:00
schtasks /Create /TN "Marketing_Weekly_Report" /TR "C:\path\to\repo\run_weekly.bat" /SC WEEKLY /D MON /ST 08:00 /F

# Monthly: 1st of every month 08:00
schtasks /Create /TN "Marketing_Monthly_Report" /TR "C:\path\to\repo\run_monthly.bat" /SC MONTHLY /D 1 /ST 08:00 /F
```

Enable **"start when available"** in Task Scheduler so the task runs as soon as the machine is next on if it was off at 08:00. Logs append to `logs/weekly.log` and `logs/monthly.log`.

---

## Branding

Three env vars control the PDF/email look:

```env
BRAND_NAME=Acme Corp
BRAND_PRIMARY_HEX=#0B2545
BRAND_ACCENT_HEX=#D4A017
```

`BRAND_NAME` shows in the PDF header, footer, email subject, and HTML email banner. Colors drive the header band, accent stripe, table headers, and KPI grid.

---

## Testing and packaging

Run `python -m unittest discover -s tests -v` from the checkout after installation.
Tests use simulated responses. Build the MCP package with `python -m pip install build twine`,
`python -m build` and `python -m twine check --strict dist/*`. PDF reporting remains
available from the GitHub checkout.

## Stack

- **MCP**: [`mcp[cli]`](https://github.com/modelcontextprotocol/python-sdk) (FastMCP)
- **Meta**: [`facebook-business`](https://github.com/facebook/facebook-python-business-sdk) (Marketing API v20)
- **GA4**: [`google-analytics-data`](https://pypi.org/project/google-analytics-data/) (Data API v1beta)
- **PDF**: [`reportlab`](https://pypi.org/project/reportlab/) + [`matplotlib`](https://matplotlib.org/) for charts

---

## Common gotchas

- **Meta `(#100) Tried accessing nonexisting field`** — the account ID needs the `act_` prefix. The server adds it automatically if missing.
- **GA4 `403 PERMISSION_DENIED`** — the Google account behind ADC isn't on the property's access list.
- **`appsecret_proof` errors** — `META_APP_SECRET` isn't set. System user tokens require it.
- **Token expired** — system user tokens with `expiration: never` only expire when permissions change or the user is removed. Regenerate from Business Settings.
- **Email auth fails on Gmail** — use an App Password from [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), not your account password.

---

## License

MIT. Use it, fork it, ship it.

---

Built by [Shinas AR](https://linkedin.com/in/shinas-ar). Ships using agentic AI development (Claude Code + Google Antigravity).
