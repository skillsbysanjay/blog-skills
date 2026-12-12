# Editorial rubric

The five dimensions are adapted from the [Claude Blog quality rubric](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog/references/quality-scoring.md).

| Dimension | What to inspect |
|---|---|
| Content quality | Reader intent, coverage, examples, clarity, and what the reader can do next. |
| SEO | Title, heading hierarchy, descriptive links, and a meta description consistent with the article. |
| Experience and trust | Attribution, source fidelity, and any provenance or methodology needed to interpret a claim. |
| Technical | Inspect visible markup, image descriptions, and unresolved placeholders. Mark page speed, mobile layout, and rendered structured data as untested unless the required evidence and tools are available. |
| AI citation readiness | Clear entities, self-contained answers, and noteworthy claims tied to evidence. Report crawler accessibility only if checked. |

Use **critical** for a wrong core claim or blocker, **major** for a material evidence or usability gap, and **minor** for localized clarity or presentation improvements. Give the most valuable fixes first. Use a qualitative status per dimension. This pilot does not run the upstream analyzer, independent reviewer, or delivery gates.
