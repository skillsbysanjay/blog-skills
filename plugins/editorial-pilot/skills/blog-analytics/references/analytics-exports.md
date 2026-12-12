# Analytics exports

| Source | Supplied export |
|---|---|
| Google Search Console | English CSV page totals with Top pages, Clicks and Impressions. Supply the Pages table, plus the date range and filters from the same report. JSON accepts `page` or a one-element `keys` list with `clicks` and `impressions`. [Search Console report exports](https://support.google.com/webmasters/answer/12919797) |
| Google Analytics 4 | English CSV Landing page or Landing page + query string and Sessions, or normalized JSON with `page` and `sessions`. Export page totals without a secondary dimension. [GA4 Landing page report](https://support.google.com/analytics/answer/12931766) |

The export parser accepts up to 750,000 characters from text, or 750,000 bytes from a supported file attachment, and 5,000 rows. Use a smaller file and name the reduced scope if necessary. Keep one row per normalized page. The parser trims trailing slashes and fragments, retains query strings, and requires page URLs to stay within the supplied HTTPS origin. A duplicate after URL normalization requires review of the source rows. GA4's `(not set)` and `(other)` sessions are reported separately from mapped pages. Use metric totals from the requested report when describing the whole property.

## Connected reports

Search Console accepts a verified property identifier such as `sc-domain:example.com` or `https://example.com/blog/`, explicit start and end dates, and the requested search type. It queries finalized page rows. Treat absent pages as missing from the returned results. [Search Analytics API](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)

GA4 uses the numeric property ID with inclusive start and end dates. The default channel is `all`. Use `organic_search` only when the user asks for it. Preserve the returned thresholding, sampling and quota indicators. `unassigned_sessions_on_page` describes only the current page. [GA4 report API](https://developers.google.com/analytics/devguides/reporting/data/v1/rest/v1beta/properties/runReport)

## Acceptance sample

A GA4 export includes `/guide,10`, `(not set),7`, and `Grand total,17` in a Landing page and Sessions table. Report 10 mapped sessions and seven unassigned sessions. The aggregate row does not enter the page sum. Unless the report identifies an organic filter, describe the results as sessions in the supplied export.
