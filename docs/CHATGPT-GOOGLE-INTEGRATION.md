# Google performance data in ChatGPT

The `blog-analytics` skill handles user-supplied exports. The optional hosted connector can also read Search Console page totals and GA4 landing sessions with a separate Google grant per user. Export ingest and connected reporting have been exercised with local fixtures. A live property and workspace run remains pending.

## Export a report

- **Search Console.** Export page totals for the intended property and filters. Keep the Pages table and the date range. To compare periods, use equal-length, non-overlapping windows with matching search type, property and filters. [Search Console report exports](https://support.google.com/webmasters/answer/12919797)
- **GA4.** Export Landing page and Sessions without a secondary dimension. Keep the property, dates, and any session-channel filter. The importer reports aggregate rows and sessions outside known landing pages separately. [GA4 Landing page report](https://support.google.com/analytics/answer/12931766)

See the [skill's format reference](../plugins/editorial-pilot/skills/blog-analytics/references/analytics-exports.md) for supported headers, JSON rows and file limits.

## Enroll a Google grant for the hosted connector

Use the user's Google consent and the exact subject from your verified hosted MCP issuer. Create an OAuth **Desktop app** client in a Google Cloud project with the requested API enabled. Use a client dedicated to the read-only integration. Keep the downloaded client JSON, an existing private encrypted-grant directory, and its Fernet key under operator control. Generate the key through your secret-management tooling and supply it as `BLOG_GOOGLE_GRANT_KEY` to both enrollment and the server. [Google OAuth for desktop apps](https://developers.google.com/identity/protocols/oauth2/native-app)

```powershell
python -m server.google_grants --issuer https://login.example.com --subject OIDC_SUBJECT --provider search-console --desktop-client path-to-private-desktop-client.json --grants-dir path-to-private-directory
```

Run enrollment separately for `ga4` or `google-ads` when authorized. The desktop tool opens Google's consent in the system browser and uses the loopback return URL with PKCE. Enrollment writes only the encrypted grant file. Keep the key separate from the directory and grant directory access only to the operator and running service. Grant enrollment requires a filesystem that supports hard links in the directory.

Start the hosted server with `--google-grants-dir path-to-private-directory` alongside the usual OAuth settings and before `--reviewer`. Mount the grant directory read-only for the server. Each request derives its principal from the verified MCP JWT. Search Console requests use `webmasters.readonly`, and GA4 requests use `analytics.readonly`. Every tool call uses the exact property and date scope passed in the request. Remove an enrolled file to disable the connection on this server and revoke the app in the user's Google account to invalidate the Google grant.

## Additional Google tools

| Tool | Configuration and request boundary |
|---|---|
| URL Inspection | Uses the user's Search Console grant. Reads one indexed URL belonging to the requested property. [URL Inspection](https://developers.google.com/webmaster-tools/v1/urlInspection.index/inspect) |
| PageSpeed | Set `BLOG_PAGESPEED_API_KEY` with the PageSpeed API enabled. Runs one public-page Lighthouse lab report at the selected device strategy. [PageSpeed API](https://developers.google.com/speed/docs/insights/v5/reference/pagespeedapi/runpagespeed) |
| CrUX | Set `BLOG_CRUX_API_KEY`. Reads page or origin field data for the selected device class. Supply a history period count to request the weekly series. [CrUX API](https://developer.chrome.com/docs/crux/api/) [CrUX History](https://developer.chrome.com/docs/crux/history-api/) |
| YouTube | Set `BLOG_YOUTUBE_API_KEY`. One search request returns candidate video metadata after the user approves the quota use. [YouTube Search](https://developers.google.com/youtube/data/reference/rest/v3/search/list) |
| Cloud Language | Set `BLOG_LANGUAGE_API_KEY` only for projects where the operator approves the service cost. The user confirms the transfer and potential cost of each submitted text. [Entity analysis](https://cloud.google.com/natural-language/docs/reference/rest/v1/documents/analyzeEntities) |
| Keyword Planner | Enroll each user's Google Ads grant, then start the server with `--enable-ads-keyword-ideas`. Use `BLOG_ADS_DEVELOPER_TOKEN` when the Ads project requires it. The hosted tools call `generateKeywordIdeas` for suggestions and `generateKeywordHistoricalMetrics` for an explicitly confirmed list of up to 100 keywords. Historic volumes are estimates. Google may group close variants under one result. Bid estimates remain in account-currency micros. The response distinguishes keywords missing a result from a reported zero. [Google Ads authorization](https://developers.google.com/google-ads/api/rest/auth) [Keyword ideas](https://developers.google.com/google-ads/api/docs/keyword-planning/generate-keyword-ideas) [Historical metrics](https://developers.google.com/google-ads/api/docs/keyword-planning/generate-historical-metrics) |
| Gemini Notebook for business | Enroll the individual user's `gemini-notebook` grant with a licensed account, then start the server with `--enable-notebook-read`. The provider requires a Discovery Engine read-write scope. The connector uses only notebook and source GET endpoints. Supply the project's numeric ID, region and notebook or source ID. The results preserve visible metadata. Direct Q&A still uses supplied exports. [Gemini Notebook API](https://docs.cloud.google.com/gemini/enterprise/notebooklm-enterprise/docs/api-notebooks) [Notebook source API](https://docs.cloud.google.com/gemini/enterprise/docs/reference/rest/v1alpha/projects.locations.notebooks.sources/get) |
| Personal Gemini Notebook | Enable `notebook.googleapis.com` on the operator's Google Cloud project and enroll the individual's `gemini-notebook-personal` grant with a personal Google Account. Start the server with `--personal-notebook-quota-project PROJECT_ID` alongside the Google grant configuration. `list_gemini_notebooks_personal` lists accessible titles and IDs. `read_gemini_notebook_personal_sources` reads the selected notebook's source metadata. Both use `notebook.readonly`. The connector returns `google_quota_limited` if the provider responds with HTTP 429. [Authentication](https://developers.google.com/notebook/docs/authentication) [Notebook list API](https://developers.google.com/notebook/reference/rest/v1/notebooks/list) [Source list API](https://developers.google.com/notebook/reference/rest/v1/notebooks.sources/list) [Rate limits](https://developers.google.com/notebook/docs/rate-limits) |

Key-enabled tools become available to the authenticated callers of that server. Use restricted Google keys and operator quota and budget settings. Configured tools make a single bounded request per call. Enable only the tools allowed for that workspace and project.

Personal notebook listing takes `visibility` (`all`, `owned` or `shared`) and returns one page. Pass the returned `next_page_token` back as `page_token` with the same visibility to continue. Select the notebook by its returned ID before requesting its sources. [Notebook list API](https://developers.google.com/notebook/reference/rest/v1/notebooks/list)

Use the Gemini Notebook interface to ask connected notebook questions. Bring the findings and underlying source IDs or excerpts into the [notebook export workflow](../plugins/editorial-pilot/skills/blog-notebook/references/notebook-export.md). `find_notebook_evidence` searches supplied excerpts without a Google grant. The Gemini Enterprise notebook search connector searches notebook titles. The separate public-preview Gemini Notebook API supports notebook and source management and lists notebook information retrieval on its roadmap. Direct source-grounded notebook questions in ChatGPT remain a parity gap. [Gemini Notebook for business](https://docs.cloud.google.com/gemini-enterprise/client/enterprise/notebook) [Notebook search connector](https://docs.cloud.google.com/gemini/enterprise/docs/connectors/connect-notebooklm) [Gemini Notebook API roadmap](https://developers.google.com/notebook/docs/roadmap)

## Export a performance report

`export_google_performance_report` renders existing connector results. It does not request new provider data. Use `cwv-audit` for Lighthouse and CrUX, `gsc-performance` for Search Console, `indexation` for URL Inspection, or `full` to include all of those and GA4 landing sessions. Pass the exact result objects under `lighthouse`, `crux`, `search_console`, `inspections`, or `analytics`. Leave out sources that returned no usable result. The report credits the supplied source and keeps its measurement window, device, scope and coverage where available.

`read_search_console_report` defaults to page data. Set `dimension` to `query` for property-aggregated Search queries. Discover and Google News use page data. Row offsets describe the supplied page of results. The report treats Search Console omissions as unknown and does not add sessions to search clicks or impressions. [Search Analytics query](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)

The export starts a private job using `blog:write`. Use `get_delivery` to check completion and `create_download_link` with `blog:read` once the status is `performance_report_ready`. The ZIP contains standalone HTML with tables and accessible charts and, by default, a Chromium-rendered PDF. Set `include_pdf: false` for HTML only. If Chromium fails, the job retains the HTML and reports that the PDF is unavailable. Reuse the same idempotency key when retrying an unchanged submission. Download and expiry follow the [hosted artifact controls](CHATGPT-HOSTED-DELIVERY.md).

## Check quotas

`view_google_quotas` returns dated provider references, including the scope and time window of published limits. Leave the service unspecified to see all entries. For PageSpeed Insights, Gemini media and Gemini Notebook for business, the view points to the applicable project or model quota information. Effective limits may vary by project or account. The standalone skill includes the same [quota reference](../plugins/editorial-pilot/skills/blog-analytics/references/google-quotas.json).

For GA4, pass a previously returned `read_ga4_report` result as `ga4_report`. The view shows the property, counters actually returned and their observation time when known. A missing counter stays unavailable, and an explicit zero stays zero. A snapshot reflects its original request. Opening this view uses `blog:read` and makes no provider requests. [GA4 Data API quota counters](https://developers.google.com/analytics/devguides/reporting/data/v1/quotas)

## Indexing notifications for jobs and livestreams

`prepare_google_indexing_notification` returns an offline plan and approval digest. Use the published version's JSON-LD for an update or the previously eligible version's markup plus observed `404`, `410` or `noindex` for a removal. The preview checks the provided markup and labels its evidence as supplied. The operator verifies the URL and page eligibility separately. [Google Indexing API eligibility and request semantics](https://developers.google.com/search/apis/indexing-api/v3/using-api)

Save the returned `plan` as JSON. After the owner explicitly approves the exact URL, action and revision, the service account operator submits it from a separate local shell. Use an authorized Google service account with the Indexing API enabled and verified Search Console ownership. Keep its key and the SQLite ledger private.

```powershell
python -m server.google_indexing --plan reviewed-plan.json --approve EXACT_APPROVAL_SHA256 --service-account path-to-private-service-account.json --ledger path-to-private-index-notifications.sqlite3
```

Reuse the ledger across attempts. It records a plan before the network send so an ambiguous provider response cannot trigger a second automatic notification. Check the provider's notification metadata before preparing any new attempt. A receipt confirms notification acceptance. Google's index status requires a separate check.

### Verification sequence

1. Local fixtures cover the reporting endpoints, bounded Search Console responses, GA4 coverage and quota metadata, missing and revoked grants, and caller isolation. [Search Analytics query](https://developers.google.com/webmaster-tools/v1/searchanalytics/query) [GA4 runReport](https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport)
2. Verify with an authorized test property and known sample dates. Compare the selected scope against the export path, including the effect of defaults and truncated rows. Record the exact scopes, provider property type, row caps and actual result.
3. Confirm each additional tool against its authorized provider and project. Local tests exercise response validation and scope. Run any Indexing API notification as a separate, explicitly authorized check.
4. For keyword history, use an Ads customer and API access level that permit Keyword Planner. Use an approved list containing a singular and plural term. Confirm the selected language, locations and network in both ChatGPT and Keyword Planner. Check that the report shows Google's grouping, its monthly estimates and any missing terms. Decline quota use in a second session and verify that the workflow asks for confirmation before requesting the report. [Google Ads API access levels](https://developers.google.com/google-ads/api/docs/api-policy/access-levels)
