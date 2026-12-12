# How to turn NotebookLM notes into a source-backed blog brief

Paste the notebook summary and its cited passages together. Keep generated statements separate from the underlying evidence.

[Download blog-notebook v0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-notebook-0.76.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-notebook/SKILL.md)

## Try this prompt

Select **blog-notebook** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Build an evidence packet from this fictional NotebookLM export. Summary — Every plan has unlimited exports. Citation 1 — Finch handbook, Plans §3, June 2026, “Pro allows unlimited exports.” No other source is supplied. State what a writer may claim.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> Every plan has unlimited exports.

**After**

> The June 2026 handbook lists unlimited exports for Pro (Plans §3).

## How to check the result

Preserve the source date, locator and scope. List the other plans as unresolved. The generated summary overstates the cited passage.

If an export includes only citation numbers, ask for the corresponding passages before treating the claims as verified.

## Next step

[How to write a blog post with citations in ChatGPT](CHATGPT-BLOG-DRAFT.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
