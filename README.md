# Blog Skills

16 open-source skills for ChatGPT that turn source notes into a brief, a draft and a fact-checked article.

[Get the latest release](https://github.com/skillsbysanjay/blog-skills/releases/latest) · [See all 16 skills](https://github.com/skillsbysanjay/blog-skills/tree/main/plugins/editorial-pilot/skills) · [Check compatibility](docs/CHATGPT-COMPATIBILITY.md)

## Try one fact-check

From the latest release, download the [blog-edit ZIP](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.75.0/blog-edit-0.75.0.zip). In ChatGPT, open **Skills → Add → Upload from your computer**, upload the ZIP and select the skill. If your account lacks Skills, attach the [Markdown starter](https://github.com/skillsbysanjay/blog-skills/releases/download/v0.75.0/blog-editorial-starter-0.75.0.md) in a new chat and ask it to follow the editing workflow.

Paste this fictional example.

> Draft — “Pathline v2 runs five jobs at once.”  
> Release notes, Limits — “A workspace runs at most three concurrent jobs. New jobs wait until a slot opens.”  
> Check the claim using only this source. Give the verdict, the source location and a corrected sentence.

**Expected result** — Contradicted. The release notes under **Limits** say the workspace runs up to three jobs at a time. Additional jobs wait for a slot.

## Choose your next task

| You have | Start with | You get |
|---|---|---|
| Notes and a topic | [blog-plan](plugins/editorial-pilot/skills/blog-plan/SKILL.md) | A brief, outline and list of missing evidence |
| An outline and sources | [blog-draft](plugins/editorial-pilot/skills/blog-draft/SKILL.md) | An article with traceable claims |
| A draft and release notes | [blog-edit](plugins/editorial-pilot/skills/blog-edit/SKILL.md) | A claim-by-claim review |
| A finished article | [blog-repurpose](plugins/editorial-pilot/skills/blog-repurpose/SKILL.md) | Drafts for other channels |

Adapted for ChatGPT from [AgriciDaniel/claude-blog](https://github.com/AgriciDaniel/claude-blog). The editorial skills work without a separate API key. Verified rendering and connected services use the optional backend.

## Get started

Use Python 3.11 or newer to build local packages. The editorial builds require no provider credentials.

```text
python plugins/editorial-pilot/build_preview.py
```

The command produces the combined plugin ZIP, standalone skill ZIPs and a Markdown starter under `dist/chatgpt-editorial-preview/`. Use the starter in an ordinary ChatGPT conversation or Project. For skill upload or the local desktop marketplace, follow the [editorial preview guide](docs/CHATGPT-EDITORIAL-PREVIEW.md). Account eligibility, enabled tools and workspace policy determine which installation routes are available.

Try “Create a brief for a beginner's article about Markdown headings” or “Review this draft and flag claims whose cited sources don't support them.”

## Optional backend

In the extracted ChatGPT Blog source release, use `python -m pip install .` in a virtual environment to install the backend and its `chatgpt-blog-delivery` command. In the migration checkout, install `server/requirements.txt` and run `python -m server.mcp_delivery` from the repository root. Install Chromium with `python -m patchright install chromium` in either environment. The [local verified-delivery guide](docs/CHATGPT-VERIFIED-DELIVERY.md) covers the review inbox and sample run. The [hosted guide](docs/CHATGPT-HOSTED-DELIVERY.md) covers authenticated HTTPS, private artifacts and the configured ChatGPT ZIP.

Google, media and CMS capabilities require their own configuration. Start with the [compatibility matrix](docs/CHATGPT-COMPATIBILITY.md), [Google tools](docs/CHATGPT-GOOGLE-INTEGRATION.md), [media workflow](docs/CHATGPT-MEDIA.md) and [CMS taxonomy adapters](docs/CHATGPT-CMS-TAXONOMY.md).

## Preview status

The public release is the standalone GitHub source project. The [release guide](docs/CHATGPT-RELEASE.md) covers local verification, reproducible builds and preparing the source for GitHub. The [migration checkpoint](docs/CHATGPT-MIGRATION-STATUS.md) records the Windows and Ubuntu code checks and earlier private ChatGPT tests across sixteen skills. Combined workspace installation, hosted authentication and live provider or CMS writes have their own acceptance checks in the [compatibility matrix](docs/CHATGPT-COMPATIBILITY.md).

For setup help, bug reports and private disclosures, see the [support guide](docs/CHATGPT-SUPPORT.md).

## Credits

This project adapts [claude-blog](https://github.com/AgriciDaniel/claude-blog) by AgriciDaniel. See the [MIT license](LICENSE), [third-party notices](NOTICE) and [provenance](docs/CHATGPT-PROVENANCE.md).
