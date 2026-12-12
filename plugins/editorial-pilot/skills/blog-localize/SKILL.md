---
name: blog-localize
description: Translate or adapt an existing blog post for a locale, produce multilingual variants from an approved source, or audit translated pages and hreflang. Use for multilingual article requests and locale audits.
---

# Translate, localize, or audit blog articles

Read [translation and locale data](references/translation-workflow.md). Identify the requested mode, source, target locales and any protected terminology. Request clarification when the intended market changes the writing, such as Spanish for Mexico versus a neutral Spanish edition.

## Translation and localization

1. Use the supplied source or create the source with the blog drafting workflow. Work on one requested locale at a time. Translate headings and descriptions while preserving the hierarchy, code, references, evidence, byline, and dates. Translate visible link labels and alt text when appropriate. Keep the destination unless a replacement is supplied or verified and approved.
2. When asked to localize, review examples, currencies, units, tone, forms of address, dates and calls to action for the target market. Keep source statistics and factual context traceable. Translate or explain them as appropriate. Any substituted legal claim, statistic, comparison or localized source needs its own evidence.
3. For Markdown, run connected `check_translation_parity` on the source and final translation with any approved link replacements. Review each flagged change. Manually review unsupported structures, translated claims, localized terms, and the factual and visible content of JSON-LD. Treat structure and language quality as separate checks.
4. Return a copyable draft for each completed locale with its locale tag, stable translation group ID, source revision and any items for editorial review. Use the locale map for URLs the user supplies. Leave future canonical URLs pending.

## Locale audit

For a collection of attached Markdown drafts, use `inspect_translation_coverage_files` with the expected locales. Report changes to recorded source or translation revisions separately from coverage. For a supplied article inventory, use `inspect_translation_coverage`. Confirm whether the inventory is complete before labeling absent translations as missing.

Use `inspect_translation_group_files` for attached HTML when available, or `inspect_translation_group` for supplied HTML and link observations. Match each file to a confirmed locale URL. Ask for the mapping if it is ambiguous. Use supplied canonical and alternate observations for pages without snapshots. Report which pages were inspected, missing locales, missing return alternates, canonical discrepancies, and dates suggesting stale translations. With no tool, compare only available evidence and describe unchecked pages. Use verified delivery separately for any required proof of the final artifact.

For sitemap hreflang, use `inspect_translation_sitemap_files` with attached XML or `inspect_translation_sitemaps` with supplied XML. Report which locale pages appeared in the supplied sitemaps and check canonicals separately from page evidence.

The upstream claude-blog localization workflow credits Chris Mueller and claude-blog-multilingual for its methodology.
