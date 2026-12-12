# How to fact-check a blog post against release notes with ChatGPT

Give the editor the exact sentence, the product version and the passage that could settle the claim. Ask explicitly for corrected copy if you want a rewrite.

[Download blog-edit v0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-edit-0.76.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-edit/SKILL.md)

## Try this prompt

Select **blog-edit** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Fact-check and correct this draft about fictional Pathline v2. Draft — A workspace runs five jobs at once. Release notes v2, Limits — A workspace runs at most three concurrent jobs. New jobs wait until a slot opens. Give a verdict, locator and revised copy.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> A workspace runs five jobs at once.

**After**

> A workspace runs up to three jobs at once. Additional jobs wait for a slot.

## How to check the result

The verdict is contradicted. The locator is v2, Limits. Preserve the upper bound and the workspace scope.

If the only passage describes another version, mark the claim unresolved and ask for the matching release notes.

## Next step

[How to turn a blog post into a newsletter and social post with ChatGPT](CHATGPT-BLOG-REPURPOSE.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
