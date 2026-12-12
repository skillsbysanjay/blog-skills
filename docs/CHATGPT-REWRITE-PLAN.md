# ChatGPT-first rewrite plan

- **Status** — Implementation and acceptance plan. See the [migration checkpoint](CHATGPT-MIGRATION-STATUS.md) for results.
- **Working name** — chatgpt-blog
- **Upstream baseline** — [AgriciDaniel/claude-blog at cb1e6b6](https://github.com/AgriciDaniel/claude-blog/tree/cb1e6b6006a902424e72820e25b5a5b37ab25825)

## 1. What we are building

An open source blog workflow that starts in ChatGPT. A user can bring a topic, brief, URL, draft, or brand guide and move from research to a usable article with traceable sources, editorial feedback, SEO metadata, and export. Advanced workflows cover content planning, audits, translations, media, analytics, and CMS integration. The feature inventory below defines whole-project coverage. Editorial tooling can ship earlier, with full parity tracked separately.

Target **ChatGPT Work on the web** for the first end-to-end test. Verify ChatGPT Chat independently before promising equivalent support. Use natural language and the platform’s supported plugin invocation. Example input is “Write a comparison of three CRM options for solo consultants, verify the claims, and return Markdown with an SEO title and description.” A file must come from an upload, explicit import, authorized connection, or accessible URL. Measure parity by user outcomes and quality guarantees. The old slash command grammar and Claude installer are implementation details being replaced.

Start with GitHub distribution and private ChatGPT testing. Keep **chatgpt-blog** as the working label. Select an independent public name before assigning the repository slug, plugin ID, domain or listing, unless OpenAI confirms the proposed use. OpenAI identifies ChatGPT and GPT as its marks and restricts use of its GPT brand in product names. Use original artwork, with compatibility described in the README. [OpenAI Design Guidelines](https://openai.com/brand/)

## 2. Upstream assessment

| Area | What the upstream actually does | Rewrite decision |
|---|---|---|
| User entry | 32 skill directories, 30 user-facing commands including the update alias, and a chart helper. A central skill routes requests. | Write ChatGPT skill descriptions around distinct user intents. Reuse the routing inventory and replace host invocation. |
| Editorial assets | Twelve templates, content and evidence rules, scoring, platform guides, source quality and translation guidance. | Carry over useful material with attribution. Review date-sensitive claims against primary sources. Repackage with verified relative paths and make each resource reachable from its skill. |
| Agent roles | Researcher, writer, SEO specialist, reviewer, translator. Claude file and web permissions vary per role. | Convert reusable instructions into playbooks. Use ChatGPT tools where proven. Move strict review into a separately executed backend step with a narrow input schema and no edit rights. |
| Runtime and context | Claude placeholders, tool names, shell recipes, repository detection, Claude installers and project files such as BRAND.md and VOICE.md. | Replace the host contract with uploads, explicit platform selection and capability checks. Offer project imports and persistence when the backend supports them. |
| Delivery | Python rendering and preflight, Markdown/HTML/PDF, licensed hero, screenshots, link and schema checks, and reviewer evidence bound to the exact files. | Reuse deterministic components behind explicit inputs. Split host discovery from the five delivery gates. Define editorial output separately from verified delivery. |
| Integrations | Google/SEO APIs, NotebookLM browser session, stock images, Gemini image and TTS, optional MCP, CMS actions. | Port via adapters with capability detection and explicit auth. Prefer provider exports or supported endpoints when an integration depends on local browser state. |
| Repo and maintenance | MIT source license, NOTICE with third-party material, 23 root Python scripts, 82 root test modules, separate Blog Brain and a Claude-specific CI/install matrix. | Keep provenance, reusable tests, and useful content tooling. Treat the Blog Brain as a separate maintenance source. Bundle only referenced, audited material. Replace host-specific tests with ChatGPT package and workflow checks. |

The pinned upstream sources include the [command inventory](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/docs/COMMANDS.md), [main skill](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog/SKILL.md), [orchestration details](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog/references/orchestration-details.md), [delivery contract](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog/references/blog-delivery-contract.md), [MCP integration guide](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/docs/MCP-INTEGRATION.md), and [CI](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/.github/workflows/ci.yml). See the [third-party notices](../NOTICE) and [migration checkpoint](CHATGPT-MIGRATION-STATUS.md) for recorded verification.

## 3. Architecture and distribution decisions

| Layer | Responsibility |
|---|---|
| ChatGPT skill package | Intent routing, input questions, editorial workflow, templates, response contracts and honest capability labels. Use root plugin.json for the OpenAI package. Keep standalone core skills usable without a server. |
| Python core | Deterministic parsing, analysis, charts, schema validation, export and gate logic. First characterize upstream outputs with fixtures. Extract code behind typed inputs or keep a thin adapter until a meaningful boundary warrants moving it. Retain Windows developer support and target Linux for hosted rendering. |
| Optional remote MCP | Small authenticated tool surface for protected files and integrations, deterministic checks, separate review, delivery jobs, and artifact access. This is required for the proposed hosted strict workflow. Use one public HTTPS Streamable HTTP endpoint for a directory submission, with the authentication required for the actual tools. |
| Worker and storage | Add only with strict export. Isolated render jobs, immutable artifact versions, bounded retries, owner-scoped private storage, expired download URLs, deletion and job cleanup. Start with one worker and one storage implementation behind the job contract. |
| GitHub distribution | Source, release ZIPs, examples, self-host instructions and tests. Provide an explicit prompt-and-files guide for users who cannot install workspace skills. Describe it as an editorial fallback. |
| OpenAI directory | Separate release path requiring publisher access, identity verification, package scans and review. Current submission docs say an MCP server cannot be added to an existing skills-only listing. Use GitHub/private uploads for the editorial preview and plan a single public listing with MCP if both experiences belong in it. |

OpenAI documents a portable skill/package model and verifies custom MCP setup in ChatGPT Work. Skill upload availability depends on workspace and plan. Desktop-only plugins are a narrower distribution path, and public submission of local MCP plugins requires partner approval. Desktop shell access is outside the web baseline. [Build skills](https://developers.openai.com/plugins/build/skills) · [Package a plugin](https://developers.openai.com/plugins/build/plugins) · [Work quickstart](https://developers.openai.com/plugins/quickstart) · [Workspace skills](https://help.openai.com/en/articles/20001066-skills-in-chatgpt) · [Desktop-only plugins](https://developers.openai.com/plugins/deploy/desktop-only) · [Directory submission](https://developers.openai.com/plugins/deploy/submission)

Proposed layout after isolating the first slice:

    plugin.json
    skills/                       ChatGPT workflows, resources and templates
    src/blog_core/                Reusable deterministic Python
    server/                       Optional MCP, jobs, authorization and storage
    tests/                        Fixtures, unit and integration checks
    evals/                        ChatGPT test prompts and expected outcomes
    docs/                         Setup, compatibility, privacy and migration

Keep changes on a development branch from the pinned baseline. Preserve Git history and upstream attribution. Track upstream separately when creating the public repository so its remote and our eventual publishing remote are clear.

## 4. User-facing delivery contract

| Mode | Output and guarantee |
|---|---|
| **Editorial review** | Markdown article or rewrite, SEO title and description, links and evidence ledger, review findings and gaps. Use a second editorial pass when possible. Label it as self-review if the same model session produced both passes. With no web access, work from supplied sources or mark research incomplete. Unverified claims remain actionable gaps and are excluded from checked copy. |
| **Verified delivery** | Versioned Markdown, HTML and PDF, valid licensed hero with credit, screenshots, structured gate report and independent review. Require the configured backend and needed dependencies before promising delivery. A blocked job returns its diagnostics and repair options. A draft can be requested separately in editorial mode. |

The five strict gates preserve upstream intent:

1. **Capabilities** — Check reviewer, renderer, link verification and an approved source for the required hero before starting the job.
2. **Formats** — Validate required artifacts and frontmatter. Confirm Markdown-to-HTML provenance, required hero dimensions, no unresolved production placeholders and expected exports.
3. **Visuals** — Inspect browser output at 375, 768 and 1280 pixels plus dark mode. Check overflow, console errors and rendered structured data. Keep the screenshots with the artifact version.
4. **Review** — A separate review call sees the frozen artifact bundle and rubric. Record exact hashes and a server-generated run ID. Require all five category scores, at least 90/100 and zero P0 findings. Preserve rewrite score regression checks where comparable. A separate model call provides procedural separation, not a guarantee of correctness. Only the verifier records the authoritative result.
5. **Assets and links** — Verify media files, credits or license, link evidence and schema consistency. Record inaccessible sources explicitly. Treat policy and access failures as distinct from a broken link. Apply documented exceptions narrowly.

Review and reports follow the immutable revision. Content, render, or hero changes create a new version and invalidate earlier passes. Allow up to three failed verification runs per draft before returning diagnostics, consistent with upstream behavior. Transport retries and idempotent replays do not consume editorial repair attempts. Model self-review, MCP connectivity, editorial scores, and a verified package are distinct statuses. A score is an editorial signal, never a prediction of search ranking or AI citations.

## 5. Full feature migration inventory

Every upstream skill is represented below. P1 covers the first editorial workflows, P2 verified export, P3 wider editorial functionality, and P4 integrations.

| Upstream skill(s) | ChatGPT workflow and completion condition | Phase |
|---|---|---|
| blog | Route natural-language requests to a small set of skills. Distinguish drafting and review from unrelated coding questions. Resolve ambiguous content inputs without requiring a command. | P1 onward |
| blog-write, blog-rewrite | Create or revise an answer-first article. Preserve factual intent, cited evidence and user-supplied format. Retain update as a freshness option. Deliver Markdown in preview and the strict bundle later. | P1/P2 |
| blog-brief, blog-outline | Output audience, intent, scope, evidence gaps, and a structure grounded in actual sources where browse is available. | P1 |
| blog-factcheck | Claim-by-claim ledger with source URL, date where known, excerpt or locator, and supports/partial/contradicts/inaccessible/unverified status. URLs alone are insufficient. | P1/P2 |
| blog-analyze, blog-seo-check, blog-geo, blog-schema | Offer a rubric review first, then deterministic scoring/storage and structured validation. Explain score dimensions, preserve technical checks, and validate JSON-LD against the final article. | P1/P2 |
| blog-chart | Keep as an internal helper. Generate accessible charts from structured input with named source, units and equivalent text description. Check chart layout in strict export. | P2 |
| blog-image | Accept uploaded hero or approved stock first, preserving license and credit. Add generation/editing behind a provider adapter. Prefer native ChatGPT image generation where invocation and file transfer are proven. | P2/P4 |
| blog-brand, blog-persona, blog-style | Accept explicit context and examples. Export portable profiles, import BRAND.md/VOICE.md, and add saved profiles only with user-controlled storage. Verify updates and precedence. | P3 |
| blog-strategy, blog-calendar, blog-cluster | Produce actionable strategy, calendar and pillar/supporting plans. Handle batch creation with resumable jobs. Export plans in readable and structured forms. | P3 |
| blog-repurpose, blog-discourse, blog-flow | Repurpose into drafts only. Provide dated, linked discourse and FLOW guidance. Preserve provenance and validate any sync mechanism in maintainer tooling. | P3 |
| blog-audit, blog-cannibalization, blog-decay | Use an uploaded inventory, sitemap or approved URLs and an exported Search Console comparison. Report coverage and signal versus missing data. Add live data later. | P3/P4 |
| blog-multilingual, blog-translate, blog-localize, blog-locale-audit | Preserve links, structure and schema. Track locale and translation group. Validate hreflang reciprocity and canonical URLs where the required pages are available. | P3 |
| blog-taxonomy | Suggest and audit tags/categories from supplied inventory. Connect provider adapters for opt-in sync with preview, authorization, approval and repeat-safe writes. | P3/P4 |
| blog-google | Start with CSV/JSON exports. Add read-only OAuth for Search Console and analytics, then separately evaluate PageSpeed, CrUX, NLP, YouTube and Keyword Planner based on credentials, quotas and data availability. | P4 |
| blog-notebooklm | Begin with supplied notebook exports or excerpts, preserving source lineage. Consider a supported user-authorized connector after verification. Document any remaining capability gap. | P4 |
| blog-audio | Generate narration from the approved revision, with accessible transcript, voice/provider choice and approval for paid work. | P4 |

Platform output begins with Markdown and ChatGPT documents/files where tested. Use fixture-driven exports for MDX, Astro, Hugo, Jekyll, WordPress, Ghost, Eleventy, Gatsby and static HTML before claiming parity with upstream. File export and CMS publish are separate capabilities. Keep publishing optional with provider-specific permissions, an explicit destination, and a draft preview. Missing integration parity must be visible in a public compatibility matrix.

## 6. Data, tools and trust boundaries

Define versioned contracts before wiring tools together.

- **Brief and project context** — topic, audience, locale, platform, voice, supplied source IDs, and constraints. Validate allowed fields. Preserve explicit user instructions over imported profile content.
- **Evidence ledger** — claim ID, claim text, original URL, publisher, publication/access time where known, supporting locator, verification result and retrieval limitations. Verify substantive quantitative claims and time-sensitive assertions against primary sources where possible.
- **Draft revision** — owner-scoped ID, Markdown, parent revision, linked claim IDs, metadata and artifact hashes. Move structured content between components. Avoid executable shell arguments or arbitrary paths supplied by ChatGPT.
- **Review and delivery result** — revision ID, rubric version, category scores, critical findings, gate states, timestamps, artifact checksums and bounded failure reason. Tool results provide specific next human actions on failure.
- **Proposed tools** — start with analyze_draft, start_delivery and get_delivery by job ID. Use explicit schemas and validate sizes, inputs, owner and scope on every request. Add connection-specific read/write tools only with their integrations. Staging proves artifact retrieval from the tested ChatGPT surface before advertising downloads.
- Treat fetched pages, uploads, notebook text and tool results as untrusted data. Constrain fetches to validated URLs with checked redirects, limits and network isolation. Render with an isolated process, sanitized HTML and controlled network access. Preserve upstream test cases for unsafe paths, links, metadata, renderer input and review replay.
- Use OAuth with narrowly scoped grants for user data. Keep secrets outside the repository, manifests, chats and logs. Document what content goes to a model or provider, retention and deletion. Use owner checks for jobs and downloads. Add bounded external requests, timeouts, deduplication and spending limits before paid or batch work.

## 7. Implementation sequence

| Milestone | Work in order | Exit criteria |
|---|---|---|
| **P0. Establish the baseline** | Create a feature branch and preserve the pinned upstream snapshot. Install development dependencies in an isolated environment. Run upstream CI checks and the Python suite, recording results and known skips on Windows. Run representative upstream fixtures for Markdown, SEO scoring, a rendered post and an intentional review failure. Verify which ChatGPT tenants are available for tests. | Baseline report lists commands, output, upstream failures, and planned test surfaces. Test fixtures and results are reproducible without production credentials. |
| **P1a. Prove ChatGPT packaging** | Build a thin private OpenAI package with two workflows, one to draft a cited article and one to audit or revise uploaded Markdown. Include a compact summary of the rubric and at least one packaged reference or template. Use the documented local marketplace route for initial package testing. Separately prove web use through eligible workspace distribution or standalone skill upload and record which path worked. Exercise ordinary Chat or a Project with a copyable starter pack. | Both prompts route correctly, references are discoverable, the audit reads the supplied input, sourced claims are inspectable, and output is usable as Markdown even without file export. Verify missing web and file capabilities with honest fallback output. Record exact plan, workspace settings, surface and build tested. |
| **P1b. Editorial preview** | Add briefs, outlines, rewrite/update, fact check, SEO review and schema suggestions. Port the usable editorial references and presets. Ship private workspace skill packages and a GitHub-ready ZIP with an ordinary Chat/Project setup guide. | Fresh-install walkthrough succeeds. Every preview output says what was checked. Unsupported intent stays within the actual capability. No paid provider or credential needed for the basic workflow. |
| **[P2a. Strict backend slice](CHATGPT-VERIFIED-DELIVERY.md)** | Prove a single create-job tool call, the separate review call and one secure artifact retrieval. Port the analyzer and renderer by contract. Implement immutable revision state, structured review and gate results. Connect one source of licensed heroes and add screenshot checks. | Happy path yields all required files and reports, with independent review bound to hashes. Failed score, P0, revised artifact, unavailable rendering and unauthorized retrieval each produce the defined result. |
| **P2b. Durable delivery** | Add retry and repair behavior, idempotent submission, user-owned staging storage, expiry and deletion, metrics and job limits. Verify these through the packaged backend. | An operator can reproduce a local run. Two fixture users cannot access one another’s jobs. Browser artifacts render consistently and verified downloads work. A live ChatGPT Work run is a separate acceptance check for hosted deployments. |
| **P3. Editorial breadth** | Ship context profiles, planning, clusters, audits, discourse, localization and repurposing in order of dependency. Add platform outputs from fixtures and maintain the compatibility matrix. | Each feature group has a realistic sample and documented acceptance run. Multilingual outputs preserve links, formatting, and schema, with complete locale metadata. |
| **P4. Integration breadth** | Begin with export-based analytics and connectors to critical supported services. Add providers one at a time, including media and CMS features, only once cost, access, and fidelity are observable. Close or explicitly document remaining gaps. | Each enabled adapter has an auth and fallback story, a policy for cost and state changes, and a verified run. Before labeling full parity, every inventory row is delivered or has an explicitly accepted replacement. |
| **P5. Public GitHub source release** | Complete attribution, licensing review, installation docs, examples, issue templates, support and security policy, and reproducible releases. Record the fixture and live coverage separately. | GitHub artifacts are installable from a clean environment, source provenance is traceable, and remaining compatibility gaps are documented. The publisher handles repository creation and publication. |

The first implementation change should be P0 plus the narrow P1a slice. Stop that slice at two tested workflows and record the findings before migrating the remaining skills or setting up hosting. Estimate calendar effort after the surface test, using packaging and editorial work from P1, rendering/auth from P2, and each confirmed integration as separate estimates.

## 8. Verification and release readiness

- **Static and package checks.** Validate the manifest and skill frontmatter. Check unique skill names, package-relative links, artifact ZIP contents, provenance and pinned dependencies. Reject Claude path placeholders, unportable tool names and host-only setup instructions from the ChatGPT package.
- **Editorial evals.** Use fixed fixtures for a sourced quantitative claim, contradictory evidence, inaccessible sources, unrelated requests, rewrite with user voice, and locale-aware output. Inspect human-readable copy and validate structured fields separately. For each critical routing workflow, test across several fresh sessions and record results instead of using one successful run as evidence of reliability.
- **Deterministic and integration tests.** Cover scoring parity on known inputs, PDF/HTML rendering, screenshot generation, source/revision retention, idempotency, failed provider calls, expired artifact links and isolation across accounts. Failure tests run in controlled fixtures without paid calls or public writes.
- **Live compatibility evidence.** Record which Work, ordinary Chat and Project routes were tested. Verify browse, attached file access, reference discovery and downloads before claiming support for those capabilities. Combined workspace installation and hosted provider tests belong to the compatibility record for the GitHub release. [Test a plugin in ChatGPT](https://developers.openai.com/plugins/deploy/connect-chatgpt) · [ChatGPT Work and Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex) · [Projects in ChatGPT](https://help.openai.com/en/articles/10169521-projects-in-chatgpt) · [ChatGPT search](https://help.openai.com/en/articles/9237897-searching-the-web-with-chatgpt)
- **Performance and spend.** Measure article latency, rendering time, model calls, bytes exported, and per-job cost on pilot fixtures. Add time, input, batch, concurrency and spend limits before turning on unattended or paid processing. Use evidence from the beta to set published targets. Budget separately for backend reviewer API usage and provider fees.
- **Open source artifacts.** Retain upstream MIT copyright and license on reused material. Inventory NOTICE entries, notably Apache-2.0 attribution, FLOW’s CC BY 4.0 text and MIT code distinction, third-party fonts, stock media and any Blog Brain material imported. Add provenance for new examples and record separate terms where applicable. Preserve contribution and security reporting paths, tag releases and provide checksums for generated ZIPs. Publish a dependency and compatibility policy as part of the release.

## 9. Decisions to revisit at milestones

| Decision | Proposed default and when to revisit |
|---|---|
| App and repository name | Keep the working label internally. Set the public identity in P5, before reserving an externally visible slug or shipping artwork. |
| Plugin surface and artifact UX | Start with Work on the web and portable Markdown. P1a determines whether native downloads and private installation are reliable. P2a determines the remote artifact handoff. |
| Skill grouping | Start with a minimal set organized by writing and auditing. Split by real trigger overlap detected in evals and keep shared rubric versions aligned. |
| Reviewer runtime | Use a separate model call in the backend with frozen inputs and JSON output, using fixtures to compare reliability, cost and latency before choosing a model. |
| Provider and data retention | Defer hosting, authentication provider, renderer deployment shape, model and storage choices until P2a. Set explicit storage lifetime, deletion and spending defaults before staging real user content. |
| NotebookLM and external writes | Ship an export-based substitute first. Decide live parity after checking provider support, permission and maintenance. Apply the same test for CMS connections. |
| Public directory | Decide after the private pilot and backend shape are known. GitHub distribution can precede it. |
