# How to export Markdown as a Hugo blog draft with ChatGPT

Use approved article text, a target format and a proposed filename. Check front matter against the destination site before moving the file.

[Download blog-export v0.75.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.75.0/blog-export-0.75.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-export/SKILL.md)

## Try this prompt

Select **blog-export** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Prepare a copyable Hugo Markdown draft for fictional approved revision r5. Title — Export your data. Slug — export-data. Body — Choose Export to save a copy. Use YAML front matter, keep draft mode enabled and omit unknown dates. Show the file only.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> A plain paragraph with no draft status.

**After**

```markdown
---
title: "Export your data"
slug: export-data
draft: true
---

Choose Export to save a copy.
```

## How to check the result

Confirm the title, slug and Boolean draft flag. Compare the body with the approved revision before previewing it locally.

If the project has custom front matter, provide an existing sample. A prepared file still needs a site build and editorial approval.

## Next step

[How to write a blog hero image brief and alt text with ChatGPT](CHATGPT-BLOG-MEDIA.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
