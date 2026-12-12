# How to clean up duplicate blog tags and categories with ChatGPT

Supply the term inventory, assignment counts and article overlap. Similar labels are a useful starting point for review.

[Download blog-taxonomy v0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-taxonomy-0.76.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-taxonomy/SKILL.md)

## Try this prompt

Select **blog-taxonomy** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Audit these fictional tags in a partial inventory. “CSV” appears on posts 1, 2 and 3. “csv-files” appears on 2 and 3. “Exports” is a category on all three. Give a recommendation without changing the CMS.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> Delete csv-files because it has fewer posts.

**After**

> Review CSV and csv-files together. Both csv-files posts already carry CSV. Keep Exports as the broader category.

## How to check the result

Show counts and overlap separately. Confirm site-wide assignments and archive links before merging terms.

Absence from a partial inventory cannot establish that a tag is unused. Request complete coverage before proposing removal.

## Next step

[How to check a blog for keyword cannibalization with ChatGPT](CHATGPT-BLOG-AUDIT.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
