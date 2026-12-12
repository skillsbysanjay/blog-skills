# SEO and schema

## SEO review

Check the title, description, H1 and heading hierarchy against the article's purpose. Review link relevance, descriptive anchors and evidence for important claims. Suggest additional internal links from a supplied inventory or verified pages. When only Markdown is available, mark rendered canonical, social metadata, indexability, mobile layout and performance as untested. If supplied HTML or an accessible live page supports additional checks, state exactly what was inspected. Live HTML inspection alone does not prove indexing or performance. Report the highest impact fixes first with a location or evidence for each.

## Draft article JSON-LD

For a blog article use `"@context": "https://schema.org"` and `"@type": "BlogPosting"`. Include only properties supported by the supplied article and metadata. Keep headline and description aligned with the article. Add author, image, publication and modification dates, publisher and canonical page identity only when known. Use full URLs when known. Preserve original dates and distinguish first publication from a substantive update. Omit unavailable values and list them separately. Return strict JSON without comments or placeholder values. If there is no article or title, ask for it before suggesting article markup.

Describe validation as performed only when suitable tooling actually ran. Distinguish JSON syntax checking, vocabulary checks, and testing published markup. Label the result as a suggestion and report missing metadata and validation limits. Results do not establish rich results eligibility, indexing or ranking.

Adapted from the upstream [SEO check](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog-seo-check/SKILL.md) and [schema suggestions](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog-schema/SKILL.md).
