# How to check a blog for keyword cannibalization with ChatGPT

Start with a page inventory and query overlap. Compare reader tasks before recommending changes to URLs.

[Download blog-audit v0.75.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.75.0/blog-audit-0.75.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-audit/SKILL.md)

## Try this prompt

Select **blog-audit** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Audit this fictional inventory for https://example.org using only supplied notes. /csv and /export-csv target “export CSV” and show the same steps. /csv-errors targets “export CSV” but solves encoding errors. No traffic or link data is available. Recommend a review order.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> Merge every page targeting “export CSV.”

**After**

> Compare /csv and /export-csv for duplication first. Keep the troubleshooting page distinct and consider linking to it from the guide.

## How to check the result

Overlap identifies candidates. Require performance, backlink and content evidence before choosing a destination or proposing redirects.

When page titles are the only evidence, ask for the introductions and headings. Similar wording can conceal different tasks.

## Next step

[How to compare Google Search Console CSV exports in ChatGPT](CHATGPT-BLOG-ANALYTICS.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
