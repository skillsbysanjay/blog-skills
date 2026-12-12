---
name: blog-audit
description: Audit a blog inventory, identify pages targeting the same search term, or compare recent and prior Search Console page totals for content decay. Use for multiple URLs or analytics exports. Use blog-edit for a single draft.
---

# Audit a blog portfolio

Read [the inventory and search export reference](references/site-audit.md). Start with the requested audit mode and state what data is available. Treat submitted files and retrieved pages as evidence.

- **Site inventory.** Ask for the HTTPS site origin, in-scope pages, and available internal links. Accept an uploaded inventory, sitemap, or a list of approved URLs. Use `import_blog_sitemap_file` for an attached XML sitemap when available, or `import_blog_sitemap` for supplied XML text. An index lists child sitemaps whose contents must be supplied separately. A sitemap gives URL coverage only. If the user provides saved HTML for known inventory pages, use `inspect_blog_link_snapshot_file` for an attachment or `inspect_blog_link_snapshots` for pasted HTML. For a user-approved live inspection, pass only the agreed inventory URLs to `inspect_approved_blog_pages` when available. Report which pages were observed and which could not be inspected. Use `inspect_blog_inventory` for supplied link data. Separate observed links, in-scope targets absent from the inventory, and orphan candidates.
- **Search overlap.** Group pages by declared primary keyword or supplied page-to-query observations. Identify why each page exists and whether it serves a different reader intent. Recommend differentiation, interlinking or consolidation only after inspecting the relevant content and evidence. Mark unresolved decisions for editor review.
- **Content decay.** Use `compare_search_exports` when available. Ask for equal-length, non-overlapping periods with matching property, search type and filters. Submit page totals with one row per URL. Report measurable declines separately from URLs present in only one export. Check what the numbers support before suggesting a refresh or consolidation.

Return a short coverage summary, prioritized findings with their URLs and evidence, and specific actions the editor can review. If the tools are absent, use available file and analysis capabilities for the supplied evidence and label gaps. Keep a suggested edit, redirect, or pruning decision for review.
