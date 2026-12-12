# Before and after · Blog editing examples

## A real edit from this repository

The original introduction followed the writing process from notes to a finished article. The revision makes it easier for someone who already has a draft to find a starting point.

**[Before, first public README](https://github.com/skillsbysanjay/blog-skills/blob/2b1d664fbfe6d8cd970bc8a0ae4aafeb94cb583b/README.md)**

> 16 open-source skills for ChatGPT that turn source notes into a brief, a draft and a fact-checked article.

**[After, revised README](https://github.com/skillsbysanjay/blog-skills/blob/aa99416063ed514618331a3cc0458e1911c8ff59/README.md)**

> **16 open-source ChatGPT skills for blog writing, research, fact-checking and SEO.** Turn notes into a brief, draft an article with citations, or check an existing post against its sources. Writers and editors can start with one skill and a sample paragraph.

The revision names the audience and gives three entry points. The catalog grew from four rows to sixteen, with an example and a download per skill. You can verify those edits in the linked revisions. Their effect on clicks and installs has yet to be measured.

## Five edits you can reproduce

These are worked examples using fictional inputs. Each guide includes the prompt and a way to check the result. The excerpts illustrate editorial decisions and are not transcripts of live skill runs.

### Distinguish a rate from a percentage-point gap

**Before** — The new workflow made everyone 25% more productive.

**After** — In a one-team pilot, 75% of the new workflow group finished, compared with 50% of the control group. The gap was 25 percentage points (pilot report §2).

Check the denominators and the unit. Completion rate and productivity measure different things. The excerpt gives no causal explanation.

[Try the blog-draft prompt](CHATGPT-BLOG-DRAFT.md)

### Correct the product limit

**Before** — A workspace runs five jobs at once.

**After** — A workspace runs up to three jobs at once. Additional jobs wait for a slot.

The verdict is contradicted. The locator is v2, Limits. Preserve the upper bound and the workspace scope.

[Try the blog-edit prompt](CHATGPT-BLOG-EDIT.md)

### Make an instruction actionable

**Before** — Users should initiate the export process by utilizing the Export button.

**After** — Choose Export.

Record the button-name rule as required. Mark short, verb-led instructions as an observed pattern and give an example.

[Try the blog-brand prompt](CHATGPT-BLOG-BRAND.md)

### Check the denominator before claiming a win

**Before** — The higher click count proves the title improved.

**After** — Clicks rose from 20 to 30 (+50%). Impressions also rose 50%. CTR held at 5% in both periods.

Divide clicks by impressions for each period. A flat CTR gives no independent evidence of title improvement.

[Try the blog-analytics prompt](CHATGPT-BLOG-ANALYTICS.md)

### Adapt the language while preserving the offer

**Before** — Customize your color settings. The US plan is $10 per month.

**After** — Customise your colour settings. The US plan costs US$10 per month.

Keep the source market and currency explicit. Label the output en-GB, retain r3 and finch-setup, and request a verified UK price.

[Try the blog-localize prompt](CHATGPT-BLOG-LOCALIZE.md)

[Browse all 16 guides](../README.md#all-16-chatgpt-skills)
