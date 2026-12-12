# How to localize a US blog post for UK readers with ChatGPT

Specify the source revision, target locale and terms to preserve. Separate language changes from commercial details that need local evidence.

[Download blog-localize v0.76.0](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-localize-0.76.0.zip) · [Setup and Markdown option](../README.md#how-to-use-blog-skills-in-chatgpt) · [Skill instructions](../plugins/editorial-pilot/skills/blog-localize/SKILL.md)

## Try this prompt

Select **blog-localize** in ChatGPT or ask ChatGPT to follow that workflow in the Markdown starter. The example uses fictional inputs.

```text
Localize fictional article r3, group finch-setup, from en-US to en-GB. Text — “Customize your color settings. The US plan is $10 per month.” Preserve the US offer and flag any missing UK pricing. Return editorial notes separately.
```

## Before and after

This worked example shows the editorial change to look for. Your wording may vary.

**Before**

> Customize your color settings. The US plan is $10 per month.

**After**

> Customise your colour settings. The US plan costs US$10 per month.

## How to check the result

Keep the source market and currency explicit. Label the output en-GB, retain r3 and finch-setup, and request a verified UK price.

If “Color” is the exact label on a button, preserve it until the localized interface label is confirmed.

## Next step

[How to export Markdown as a Hugo blog draft with ChatGPT](CHATGPT-BLOG-EXPORT.md) · [More editing examples](CHATGPT-EXAMPLES.md) · [All skills](../README.md#all-16-chatgpt-skills)
