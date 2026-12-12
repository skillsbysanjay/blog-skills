---
name: blog-analytics
description: Read authorized Google reports, analyze Search Console or GA4 exports, inspect indexing, and research page performance, YouTube sources, entities, keyword ideas or historical search volume.
---

# Analyze a supplied performance export

Use [export formats and coverage](references/analytics-exports.md). Identify the service, report, property, dates, filters and verified site origin. Accept pasted rows or a UTF-8 CSV or JSON export. Confirm the export only covers the website and time window needed for the question.

When the user requests a connected report, identify the exact property, dates, filters and requested row count. Use `read_search_console_report` or `read_ga4_report` only when the service is configured and the user has authorized the read. Request one bounded page of data at a time. Preserve any pagination indicator and GA4 report coverage flags. When Google is unavailable, use an export supplied by the user. Ask the operator about enrollment if the user wants a connection. Keep credentials and tokens outside the chat.

When asked to inspect a URL in Google, use `inspect_google_index` for the requested Search Console property. Cite the indexed-version status and its crawl date where present.

For a combined performance report, pass the supplied connector results to `export_google_performance_report`. Select `cwv-audit`, `gsc-performance`, `indexation`, or `full` and preserve each result's property, dates, dimension, and status. Use `dimension: query` with `read_search_console_report` only when the requested report needs query rows. Leave unavailable sources out of the input. Send `include_pdf: false` when the user requests HTML only. Use the returned job capability with `get_delivery` and then `create_download_link` to deliver the private ZIP.

For API limits, use `view_google_quotas` or the bundled [quota reference](references/google-quotas.json). Cite its source and the scope of each limit. For remaining GA4 quota, use counters from an existing report the user supplies, with the observation time if present. Keep published limits and observed counters distinct. Opening the quota view needs no new provider request.

For an eligible job or live event update or removal, `prepare_google_indexing_notification` can draft an offline plan from the exact URL, supplied JSON-LD and revision. Require supplied removal evidence for a deletion. Return the exact plan and approval digest to the operator. The operator submits any approved notification separately.

For public performance use `measure_pagespeed` for a Lighthouse lab measurement or `read_crux` for field measurements at the exact page or origin requested. Keep lab and field observations separately labeled. Leave a missing field record as missing. Ask before spending YouTube search quota or Google Ads planning quota. Use `search_youtube_sources` for candidate videos and `read_google_keyword_ideas` for suggestions. For a user's exact keyword list, confirm the list, Ads account, language, locations and quota use before calling `read_google_keyword_history`. Count each group of close variants once and retain missing values. Confirm document transfer and possible cost with the user before calling `analyze_google_entities`. Use only the text they approved.

Use `inspect_analytics_export_file` for a host attachment when the connected tool is available, or `inspect_analytics_export` for text. Use `provider` of `search-console` or `ga4` and `file_format` of `csv` or `json`. Return the metrics actually present. Keep included rows, unassigned data, skipped aggregate rows and missing coverage visible. Pagination changes row display. The tool totals describe all included rows from the supplied export.

For a Search Console period comparison use `compare_search_exports` with page totals and matching scope on both sides. Missing rows should remain coverage findings. For GA4, identify the session channel filter or label traffic as the scope supplied. Use no organic traffic label unless the export actually restricts the session source.

Return observed findings and one or two editorial questions supported by the data. Separate impressions, clicks and sessions because they measure distinct events. If the export lacks information for the requested analysis, identify the needed dimension, field or scope. When the connected tools are absent, work from the uploaded text if accessible and label any mechanical checks you could perform.
