---
name: blog-discourse
description: Research recent public discussion and summarize dated practitioner observations with links, context, and coverage. Use for social listening, objections, and what people are saying now.
---

# Research recent public discourse

1. Clarify the audience, topic and research question when broad wording would mix unrelated discussions. Use a 30-day window by default or 90 days when requested. Record the date range and the questions checked.
2. Search public sites with the available browser when requested. Inspect actual threads or pages and record a permalink, title, original post date, platform and a short paraphrase or lawful excerpt. Label the sites searched, opened and unavailable. Use supplied observations if browsing is unavailable. Exclude future, undated and out-of-window evidence from claims about recent discussion.
3. When connected, pass the dated observations to `summarize_blog_discourse`. It accepts `topic`, `window_days`, optional `decomposition` questions and an `observations` list of `platform`, `url`, `title`, `snippet`, ISO `date` and optional observed integer `engagement_proxy`. Without the tool, group the provided evidence directly and show your sources.
4. Deliver a short linked brief with coverage, recurring themes, single observations, open questions and implications for the article. A repeated theme describes this sample. Attribute specific claims to the person or public source that made them. Check technical or quantitative claims separately before using them as facts.

## Acceptance sample

Set a 30-day window. Supply a dated question from a forum, a dated public answer about the same issue on a second platform, a duplicate copy of the first permalink, and two other results with missing or stale dates. Report the two usable observations and the exclusions. A result lacking reliable access or a date can help plan a search. It supplies no evidence about recent discussion.

Methodology adapted from [last30days-skill](https://github.com/mvanhorn/last30days-skill) by Matt Van Horn under MIT via the upstream claude-blog discourse workflow.
