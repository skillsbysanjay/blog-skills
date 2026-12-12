![Blog Skills by Sanjay — 16 skills for ChatGPT. A red pencil corrects five concurrent jobs to the documented limit of three.](banner.png)

# Blog Skills for ChatGPT

**16 open-source ChatGPT skills for blog writing, research, fact-checking and SEO.** Turn notes into a brief, draft an article with citations, or check an existing post against its sources. Writers and editors can start with one skill and a sample paragraph.

[Watch the demo](#watch-blog-edit-fact-check-a-claim) · [Before and after](docs/CHATGPT-EXAMPLES.md) · [Install a skill](#how-to-use-blog-skills-in-chatgpt) · [Browse all 16 skills](#all-16-chatgpt-skills) · [Try a fact-check](#try-one-fact-check) · [Latest release](https://github.com/skillsbysanjay/blog-skills/releases/latest) · [Compatibility](docs/CHATGPT-COMPATIBILITY.md)

## Watch blog-edit fact-check a claim

The draft says **five jobs**. The release notes say **at most three**. Watch the editor trace the discrepancy to the source and rewrite the sentence.

![Animated replay of selecting blog edit in ChatGPT, checking a fictional five-job claim against the Limits section and correcting it to three jobs per workspace.](blog-edit-demo.gif)

*22-second animated replay of a real ChatGPT run with fictional data. The interface is illustrated and the timing is illustrative.* [Read the prompt and response](#try-one-fact-check)

### What happened in 20 new fact-checks?

Both conditions got all 20 substantive verdicts right. In eight cases the source could not resolve the claim. Plain ChatGPT suggested a related fact in all eight. The revised blog-edit Markdown workflow avoided that substitution in all eight, with one remaining wording issue at a strict time boundary. [Read the paired answers, scoring and limitations](benchmarks/holdout-076/README.md).

## How to use Blog Skills in ChatGPT

Choose one of these routes. The examples below need no Python installation or separate API key.

| What you have | How to start |
|---|---|
| ChatGPT with skill uploads enabled | Download the [blog-edit ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-edit-0.76.0.zip). Open **Skills → Add → Upload from your computer**, choose the ZIP, then select the skill in a new chat. See [OpenAI’s Skills guide](https://help.openai.com/en/articles/20001066-skills-in-chatgpt). |
| A regular chat or Project | Save the [Markdown starter](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-editorial-starter-0.76.0.md). Attach it to a chat or add it to Project sources. Ask ChatGPT to follow the `blog-edit` instructions in that file. If attachments are disabled, paste the relevant workflow and references. |
| A team evaluating the full collection | Review the [combined plugin and workspace setup](docs/CHATGPT-EDITORIAL-PREVIEW.md). Individual uploads use the separate skill ZIPs below. |

## Try one fact-check

With the skill installed, type `@blog` in a new chat, select **blog edit** and paste the fictional example from the demo.

> Draft — “Pathline v2 runs five jobs at once.”  
> Release notes, Limits — “A workspace runs at most three concurrent jobs. New jobs wait until a slot opens.”  
> Check the claim using only this source. Give the verdict, the source location and a corrected sentence.

**ChatGPT’s response with blog-edit selected**

> **Verdict** — Contradicted. The supplied excerpt caps concurrency at three jobs per workspace.
>
> **Source location** — Release notes, “Limits” section.
>
> **Corrected sentence** — In Pathline v2, each workspace runs at most three jobs at once, and additional jobs wait until a slot opens.

## Before and after

| Before | After |
|---|---|
| Users should initiate the export process by utilizing the Export button. | Choose Export. |
| The higher click count proves the title improved. | Clicks rose from 20 to 30 (+50%). Impressions also rose 50%. CTR held at 5% in both periods. |

[Compare two published README revisions and try five fictional editing examples](docs/CHATGPT-EXAMPLES.md).

## All 16 ChatGPT skills

Choose a skill name for a step-by-step guide, a copyable prompt, a worked example and the original skill instructions. The ZIP links download individual skills from v0.76.0.

| Skill | Example request | Download |
|---|---|---|
| [blog-plan](docs/CHATGPT-BLOG-PLAN.md) | Turn these notes into an outline for first-time buyers. Flag gaps in the evidence. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-plan-0.76.0.zip) |
| [blog-draft](docs/CHATGPT-BLOG-DRAFT.md) | Write a Markdown article from this brief and list the source for each factual claim. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-draft-0.76.0.zip) |
| [blog-edit](docs/CHATGPT-BLOG-EDIT.md) | Fact-check my draft, review headings for search intent and suggest a stronger title. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-edit-0.76.0.zip) |
| [blog-brand](docs/CHATGPT-BLOG-BRAND.md) | Compare these three writing samples and create a voice guide with examples. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-brand-0.76.0.zip) |
| [blog-strategy](docs/CHATGPT-BLOG-STRATEGY.md) | Build a four-week editorial calendar for a two-person team. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-strategy-0.76.0.zip) |
| [blog-cluster](docs/CHATGPT-BLOG-CLUSTER.md) | Map a pillar page and supporting articles with internal link suggestions. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-cluster-0.76.0.zip) |
| [blog-discourse](docs/CHATGPT-BLOG-DISCOURSE.md) | Summarize recurring objections in these public discussions and cite dated examples. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-discourse-0.76.0.zip) |
| [blog-notebook](docs/CHATGPT-BLOG-NOTEBOOK.md) | Turn this NotebookLM export into a list of claims and supporting excerpts. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-notebook-0.76.0.zip) |
| [blog-audit](docs/CHATGPT-BLOG-AUDIT.md) | Find pages in this inventory that compete for the same search query. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-audit-0.76.0.zip) |
| [blog-analytics](docs/CHATGPT-BLOG-ANALYTICS.md) | Compare clicks across these two Search Console exports and flag unmatched pages. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-analytics-0.76.0.zip) |
| [blog-flow](docs/CHATGPT-BLOG-FLOW.md) | Use the FLOW framework to choose one page improvement and a metric to track. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-flow-0.76.0.zip) |
| [blog-taxonomy](docs/CHATGPT-BLOG-TAXONOMY.md) | Suggest categories for this article and flag overlapping tags. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-taxonomy-0.76.0.zip) |
| [blog-media](docs/CHATGPT-BLOG-MEDIA.md) | Prepare a hero image brief and a narration script for this approved article. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-media-0.76.0.zip) |
| [blog-localize](docs/CHATGPT-BLOG-LOCALIZE.md) | Adapt this article for UK readers and flag pricing that needs local verification. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-localize-0.76.0.zip) |
| [blog-repurpose](docs/CHATGPT-BLOG-REPURPOSE.md) | Turn this post into a newsletter excerpt and a short video script. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-repurpose-0.76.0.zip) |
| [blog-export](docs/CHATGPT-BLOG-EXPORT.md) | Prepare this approved article as a Hugo draft with front matter. | [ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.76.0/blog-export-0.76.0.zip) |

## Two workflows to try

**Write a new article** — Use `blog-plan` to identify the reader’s question and missing evidence. Add sources before passing the outline to `blog-draft`. Give `blog-edit` both the draft and the originals so you can check its verdicts.

**Refresh an older post for SEO** — Give `blog-analytics` comparable date ranges from Search Console. Use `blog-audit` to look for competing URLs, then ask `blog-edit` for the smallest useful revision. Record the date and compare clicks and impressions after the change.

## Frequently asked questions

### Can I use these skills without browsing?

Yes. Paste the source excerpts alongside your draft. Ask for a section or page number for each claim. Treat claims without supporting material as unresolved.

### Can a skill verify search rankings or publish to my CMS?

A chat can review your text and supplied reports. Live data, authenticated integrations and rendered checks need additional setup. Review every proposed change before publishing. See [what each installation supports](docs/CHATGPT-COMPATIBILITY.md).

### What should I share in a bug report?

Use a short fictional input, the skill name and version, the expected result and what happened. Remove private drafts, credentials and customer data. [Report a problem](https://github.com/skillsbysanjay/blog-skills/issues/new/choose) or [contribute a fix](CONTRIBUTING.md).

## Build the skills locally

Use Python 3.11 or newer to build local packages. The editorial builds require no provider credentials.

```text
python plugins/editorial-pilot/build_preview.py
```

The command produces the combined plugin ZIP, standalone skill ZIPs and a Markdown starter under `dist/chatgpt-editorial-preview/`. Use the starter in an ordinary ChatGPT conversation or Project. For skill upload or the local desktop marketplace, follow the [editorial preview guide](docs/CHATGPT-EDITORIAL-PREVIEW.md). Account eligibility, enabled tools and workspace policy determine which installation routes are available.

Try “Create a brief for a beginner's article about Markdown headings” or “Review this draft and flag claims whose cited sources don't support them.”

## Optional backend

In the extracted ChatGPT Blog source release, use `python -m pip install .` in a virtual environment to install the backend and its `chatgpt-blog-delivery` command. Install Chromium with `python -m patchright install chromium` in either environment. The [local verified-delivery guide](docs/CHATGPT-VERIFIED-DELIVERY.md) covers the review inbox and sample run. The [hosted guide](docs/CHATGPT-HOSTED-DELIVERY.md) covers authenticated HTTPS, private artifacts and the configured ChatGPT ZIP.

Google, media and CMS capabilities require their own configuration. Start with the [compatibility matrix](docs/CHATGPT-COMPATIBILITY.md), [Google tools](docs/CHATGPT-GOOGLE-INTEGRATION.md), [media workflow](docs/CHATGPT-MEDIA.md) and [CMS taxonomy adapters](docs/CHATGPT-CMS-TAXONOMY.md).

## Preview status

The public release is the standalone GitHub source project. The [release guide](docs/CHATGPT-RELEASE.md) covers local verification, reproducible builds and preparing the source for GitHub. The [migration checkpoint](docs/CHATGPT-MIGRATION-STATUS.md) records the Windows and Ubuntu code checks and earlier private ChatGPT tests across sixteen skills. Combined workspace installation, hosted authentication and live provider or CMS writes have their own acceptance checks in the [compatibility matrix](docs/CHATGPT-COMPATIBILITY.md).

For setup help, bug reports and private disclosures, see the [support guide](docs/CHATGPT-SUPPORT.md).

## Credits

Maintained by [Sanjay Singh](https://github.com/skillsbysanjay). This project adapts [claude-blog](https://github.com/AgriciDaniel/claude-blog) by AgriciDaniel. See the [MIT license](LICENSE), [third-party notices](NOTICE) and [provenance](docs/CHATGPT-PROVENANCE.md).
