# Analyze a supplied inventory or Search Console export

## Inventory

Supply the verified HTTPS origin as the analysis scope. Each page can have `url`, `primary_keyword`, `search_intent`, `queries`, and `internal_links`. Include an empty link list only when extraction was performed and found zero links. Omit the field when link data is unavailable. Supply `entry_urls` for pages with an intentional entry role. Set `complete_inventory` only if the input covers the agreed site scope. The tools drop fragments and trailing slashes for matching, retain query strings, and count distinct known linking pages.

Example input

```json
{
  "origin": "https://example.com",
  "complete_inventory": false,
  "pages": [
    {"url": "/", "internal_links": ["/markdown-headings"]},
    {"url": "/markdown-headings", "primary_keyword": "markdown headings", "search_intent": "tutorial"}
  ]
}
```

Keyword overlap is an editorial signal. Supplied query overlap reflects observations in the provided data. Inspect content and intent before recommending changes. Absent targets may be outside the supplied coverage. An orphan candidate has no incoming link from the covered inventory. Indexing, redirects, broken targets and live rankings require their own evidence.

## Import a sitemap

Pass the declared HTTPS `origin` and the XML text as `sitemap_xml` to `import_blog_sitemap`. When the connected server enables attachments, pass the file reference as `sitemap_file` to `import_blog_sitemap_file`. The tools accept UTF-8 XML up to 512 KiB and 1,000 entries. Separate larger exports into child sitemaps. [Sitemaps protocol](https://www.sitemaps.org/protocol.html)

A URL set returns an inventory for `inspect_blog_inventory`. Locations on a different origin and normalized duplicates are counted separately. Matching keeps query strings. Sitemap indexes return same-origin child sitemap URLs. Supply each child document to continue. The importer makes no requests to listed URLs. Its returned inventories leave link data unknown and completeness false, so sitemap entries alone produce no orphan findings.

## Add link evidence from saved pages

Pass the inventory and `snapshots` to `inspect_blog_link_snapshots`. Each snapshot contains the matching `page_url` and UTF-8 `html`. For a saved HTML attachment, pass the inventory, matching `page_url`, and `html_file` to `inspect_blog_link_snapshot_file` when the server enables attachments. Use the actual page URL for relative links, including its trailing slash where applicable.

The tools replace link observations on the supplied pages and return both the revised inventory and its audit. Keep returning the revised inventory when adding another batch. Pages without a snapshot keep their existing link data or remain unknown. The parser reads same-origin anchor and image-map links from the HTML, follows its base URL for resolution, and excludes links inside inert templates. Scripts, page styles and server resources are never run or loaded. The result represents the supplied HTML and may omit links generated later by scripts. Review the capture and confirm complete site scope before treating an unlinked page as an orphan candidate.

Use at most ten snapshots and 1 MiB of HTML per request, with a 256 KiB limit per file. Pages with more than 250 distinct internal targets are rejected to avoid treating truncated observations as complete.

## Read approved live pages

When the operator enables live reading for the host and the user approves the URLs, pass the inventory and up to four exact absolute HTTPS `approved_urls` to `inspect_approved_blog_pages`. Use existing inventory pages only. The tool checks the origin's robots policy, then requests the approved URLs one at a time. It does not follow redirects or discovered links, execute scripts, or load subresources. [Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309.html)

Each observation reports whether the page was read, disallowed, redirected or unavailable. Only successfully read HTML replaces that page's prior links. The tool neither changes the declared inventory scope nor treats an unavailable page as having zero links. Continue with the returned inventory or use saved HTML for pages that require a browser or sign-in. Live link reading is limited to operator-enabled public sites.

## Search Console comparison

Read the supplied CSV or JSON and retain page totals. For each export pass `start` and `end` as inclusive ISO dates, a matching `scope` description such as `example.com · web · all countries`, and `rows` with `page`, `clicks` and `impressions`. Ask for missing dates, filters or metric columns. Page-query rows can provide overlap candidates. Use the page-level export for reliable totals because query-level reports can omit data.

For example, compare February 1–28, 2025 with March 1–28, 2025. A page that changes from 100 to 0 clicks declines 100 percent when both rows are present. A page absent from March is a coverage finding. Page thresholds and actions from the analysis are suggestions for follow-up. Review seasonality, baseline demand and actual page status before changing the site.
