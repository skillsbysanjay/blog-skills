# How to compare Google Search Console CSV exports in ChatGPT

Use two Pages reports with matching property, duration and filters. Keep clicks and impressions separate so a change in exposure is visible.

[Download blog-analytics v0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-analytics-0.76.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-analytics/SKILL.md)

## Try this prompt

Select **blog-analytics** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Compare these fictional Search Console Pages reports for https://example.org, Web, all countries and devices. June 1–7 2026 CSV
Top pages,Clicks,Impressions
https://example.org/csv,20,400
June 8–14 2026 CSV
Top pages,Clicks,Impressions
https://example.org/csv,30,600
Compute click and CTR changes for this page only.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> The higher click count proves the title improved.

**After**

> Clicks rose from 20 to 30 (+50%). Impressions also rose 50%. CTR held at 5% in both periods.

## How to check the result

Divide clicks by impressions for each period. A flat CTR gives no independent evidence of title improvement.

If a URL is missing from one export, flag it as unmatched. Check report coverage before assigning zero clicks.

## Next step

[How to check a blog for keyword cannibalization with ChatGPT](CHATGPT-BLOG-AUDIT.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
