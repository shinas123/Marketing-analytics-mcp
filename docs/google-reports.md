# Google performance reports

Use the existing server with Python 3.11 or newer. Install the project requirements
and restart the MCP client. Each Google tool loads credentials only when called.
Configure only the services you need. Keep credentials out of Git and chat.

## Search Console

Enable the Search Console API in your Google Cloud project. Give a dedicated
service account restricted access to the intended Search Console property.
Configure Application Default Credentials for that identity, for example by
pointing GOOGLE_APPLICATION_CREDENTIALS to its local credential file outside
the repository. When sharing credentials with GA4, grant that identity access
to both properties. The tool requests the webmasters.readonly scope.

> Use search_console_performance on sc-domain:example.com for 2026-11-01
> through 2026-11-30, grouped by page. Show the ten pages with the most clicks.

Use the exact property name, including the trailing slash on URL-prefix properties.
Choose query, page, country or device. CTR is a percentage. Web search results can
omit anonymized queries. An empty list means no rows were returned.

[Search Analytics reference](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)

## Google Ads

Use a developer token with the appropriate access level and OAuth credentials for
a user with read-only access to the client account. Set these environment variables
in the server process or in the source checkout's local .env file.

- GOOGLE_ADS_DEVELOPER_TOKEN
- GOOGLE_ADS_CLIENT_ID
- GOOGLE_ADS_CLIENT_SECRET
- GOOGLE_ADS_REFRESH_TOKEN
- GOOGLE_ADS_USE_PROTO_PLUS set to True
- GOOGLE_ADS_LOGIN_CUSTOMER_ID for manager access only, digits without hyphens

> Use google_ads_campaigns for 123-456-7890 from 2026-11-01 through
> 2026-11-30. List the five highest-spending campaigns with CTR and conversions.

Use a client ID, not a manager ID, for the report. Cost is in account currency,
conversions may be fractional and CTR is null when impressions are zero.
Both tools accept inclusive YYYY-MM-DD dates and a limit from 1 to 500 (default 25).
Only use this server with trusted clients since tools can query any account
available to the configured credentials.

[Google Ads configuration](https://developers.google.com/google-ads/api/docs/client-libs/python/configuration)
