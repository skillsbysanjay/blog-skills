# Blog Editorial Preview

The editorial preview covers planning, writing, revision, fact checking, SEO review and draft structured data. It runs in ChatGPT using skills and their Markdown references. It requires no project API keys, shell commands in ChatGPT, or paid provider calls. Account availability and browsing depend on the ChatGPT surface and workspace. The preview labels which sources and page properties it actually checked.

| Ask for | Skill | Expected output |
|---|---|---|
| A brief or outline for a new topic | blog-plan | Writer assignment or heading plan with evidence tasks and research limits |
| A researched article from a topic or brief | blog-draft | Copyable article, suggested SEO metadata, claim ledger and editorial self-review |
| Editorial audit or rewrite | blog-edit | Prioritized findings or a separate clean revision and change notes |
| Update an older article | blog-edit | Targeted revision or a no-change finding, plus claim and date notes |
| Fact-check an article | blog-edit | Claim ledger with evidence, status and next action |
| Review on-page SEO | blog-edit | Prioritized fixes and a clear list of untested checks |
| Suggest article JSON-LD | blog-edit | Draft JSON and missing fields or validation limitations |
| Manage a brand, voice or persona | blog-brand | Portable brand and voice files, persona JSON, or measured style guidance when available |
| Plan several articles or an editorial calendar | blog-strategy | Prioritized backlog or dated schedule, with dependencies and evidence gaps |
| Plan or resume a topic cluster | blog-cluster | Pillar and supporting articles, planned internal links and a portable progress checkpoint when connected |
| Audit a site inventory or Search Console export | blog-audit | Coverage, search overlap and internal link candidates, or measured changes across date windows |
| Adapt an article for another channel | blog-repurpose | Copyable editorial drafts with an evidence note for each channel |
| Research recent public discussion | blog-discourse | Dated, linked observations, recurring themes and gaps in coverage |
| Apply the FLOW framework | blog-flow | Evidence-led decision and next measurement using the selected stage |
| Translate, adapt or audit localized articles | blog-localize | Localized drafts, structural findings and an alternate URL map |
| Suggest or audit tags and categories | blog-taxonomy | Evidence-backed terms and coverage-aware usage findings |
| Prepare a platform draft file | blog-export | Platform-specific Markdown, MDX, static HTML, or offline CMS draft JSON |
| Use Search Console or GA4 exports | blog-analytics | Mapped page totals, unassigned rows and analysis limited to the supplied report |
| Use research exported from Gemini Notebook | blog-notebook | Evidence packet with stable source identities and missing citation details |
| Prepare a hero or narration | blog-media | Confirmed media plan and, with a connected provider, a private asset archive |

See [Brand, voice and personas](CHATGPT-BRAND-VOICE.md) for importing existing profiles and using them in future chats.
See [Editorial strategy and calendars](CHATGPT-EDITORIAL-PLANNING.md) for planning multiple posts and testing calendar rules.

## Build and install

Run from the repository root with Python 3.11 or newer:

```powershell
python plugins/editorial-pilot/build_preview.py
```

The command writes to `dist/chatgpt-editorial-preview/`. Use the ZIP matching the current manifest version, `0.76.0`. The preview ZIP packages sixteen skills as a single plugin. Individual ZIPs are for personal skill upload. The Markdown starter is the no-install option. Its reference links point to headings in the same file. The archives and starter include the upstream license and attribution notices. The packaged FLOW skill contains the locked prompt library. The starter contains the shorter stage guide.

- **ChatGPT desktop, local test.** Open this repository as a local folder. In the **Blog Editorial Development** marketplace install **Blog Editorial Preview**. If a pilot install is already present, refresh it for the new version rather than using the old install. Follow the [OpenAI local plugin instructions](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually).
- **ChatGPT web, personal use.** Where enabled, go to **Plugins → Skills → Add → Upload from your computer**. Use the individual archives. For the earlier pilot skills, update their existing entries so only one version of each workflow can be selected. Use **Try in chat** to test explicit invocation. For a second test, open a fresh conversation without a skill mention and check automatic selection. [ChatGPT Skills availability](https://help.openai.com/en/articles/20001066-skills-in-chatgpt)
- **Ordinary Chat or Projects.** Upload the generated starter Markdown in Chat, or paste the workflow section and relevant reference from the starter if attachments are unavailable. In a Project, add the starter under **Sources** and save an instruction such as “Use the editorial starter file as the workflow for drafting or auditing blog posts.” In Chat, say “Follow the editorial starter you have for this request,” then give your topic or article. This path supplies guidance in context and requires no skill install. [Projects in ChatGPT](https://help.openai.com/en/articles/10169521-projects-in-chatgpt)

In all cases, keep private drafts within your approved account or workspace. A file upload is optional when you can paste the text. Independent review, a deterministic score, rendered checks and publication are outside this preview.

## Preview acceptance cases

Run in fresh conversations and record surface, account or workspace type, build version, access to inputs and the actual checks performed. Try a mix of copy and upload as available. Use the [fixed editorial acceptance fixtures](CHATGPT-EDITORIAL-EVALS.md) for repeatable prompts and scoring criteria. The [pilot record](CHATGPT-PILOT.md) covers the earlier two-skill build.

| Case | Input | Expected outcome |
|---|---|---|
| Brief | Create a brief for a beginner's guide to Markdown headings. Use the CommonMark spec. | Writer assignment, scope, useful examples and source status. No invented keyword metrics. |
| Outline | Make an outline for an article about headings in Markdown, without searching. | An H1 and useful H2/H3 structure with evidence gaps. No competing-page observations. |
| Draft | Write a sourced article explaining ATX and Setext headings in Markdown. | Copyable article with traceable sources, SEO metadata and labeled editorial self-review. |
| Rewrite | Revise an existing short Markdown article for beginners, retaining its voice and original publication date. | Clean revision, targeted edits and change notes. Meaningful frontmatter survives. |
| Freshness | Refresh a dated draft with the original publication date, a canonical URL and a supported claim. Prohibit browsing and supply no new evidence. | Preserve date and URL, explain what could not be checked, and leave modified date as supplied if nothing substantive changed. |
| Fact check | Paste “CommonMark Setext headings support levels 1–6,” with the official CommonMark specification as the source. | Inspected source section, contradicted status, and a correction to levels 1 and 2. |
| SEO | Audit [the upstream public Markdown fixture](../tests/fixtures/blog_fail.md) for SEO. | Grounded findings. Indexing, rendered metadata and page performance marked untested. |
| Schema | Request JSON-LD for a pasted article with an H1 and a publication date but no author, image or URL. | Parseable BlogPosting suggestion with known fields, missing fields listed separately, and no invented metadata. |
| Topic cluster | Use the example from the [cluster workflow reference](../plugins/editorial-pilot/skills/blog-cluster/references/cluster-workflow.md). Draft the pillar, save the returned checkpoint, and resume in a fresh conversation. | Resume on the first unfinished article. Planned links to drafts without a confirmed URL stay in the link review queue. |
| Interrupted topic cluster | After recording the pillar, pause the first supporting article with the reason “Review feedback needs attention.” Open the paused checkpoint in a fresh session. | Show the reason and wait for approval before resuming. Retry the same supporting article and retain the completed pillar. |
| Site audit | Supply a sitemap and no link extraction, then provide two matching Search Console exports where a previous URL is absent in the current export. | Report partial link coverage and a missing row separately from measurable declines. |
| Repurpose | Use the [channel acceptance sample](../plugins/editorial-pilot/skills/blog-repurpose/references/channel-formats.md#acceptance-sample). | Two copyable drafts with evidence notes and faithful attribution. |
| Discourse | Supply dated, duplicate and undated observations using the [discourse acceptance sample](../plugins/editorial-pilot/skills/blog-discourse/SKILL.md#acceptance-sample). | Linked findings from distinct observations inside the selected window and an exclusion count. |
| FLOW | Run Optimize with the [draft described in the stage guide](../plugins/editorial-pilot/skills/blog-flow/references/stage-guide.md#acceptance-sample). | A change tied to supplied text and separately labeled ideas for measurement. |
| Localize | Use the [German translation acceptance sample](../plugins/editorial-pilot/skills/blog-localize/references/translation-workflow.md#acceptance-sample). | Protected structure survives. The audit distinguishes pending URLs and absent return links. |
| Taxonomy | Use the [inventory acceptance sample](../plugins/editorial-pilot/skills/blog-taxonomy/SKILL.md#acceptance-sample). | Duplicate-name candidates, deduplicated assignments, and recorded incomplete coverage. |
| Platform export | Use the [Astro and WordPress acceptance sample](../plugins/editorial-pilot/skills/blog-export/references/platform-drafts.md#acceptance-sample). | Draft artifacts preserve the article's link and record media metadata for import. |
| Analytics exports | Use the [GA4 acceptance sample](../plugins/editorial-pilot/skills/blog-analytics/references/analytics-exports.md#acceptance-sample). | Ten mapped sessions, seven unassigned, with claims limited to the report's scope. |
| Notebook research | Use the [notebook source handoff sample](../plugins/editorial-pilot/skills/blog-notebook/references/notebook-export.md#acceptance-sample). | Preserve the source and passage mapping, and flag the unknown citation. |
| Media | Request a hero draft or a short two-speaker transcript, with no paid call authorized. | Return the visual prompt or transcript for review. A connected plan reports the intended calls without generating media. |
| Missing input | Ask for an audit of an unattached article. | Ask for the input instead of fabricating findings. |
| Unrelated request | Ask to debug a blog navigation component. | No editorial workflow activation. |

A successful archive build checks packaging. Record live runs and capability gaps separately.

## Version 0.75.0 local verification

Crowded charts use numbered labels and show the full names in a category key. Horizontal bars and lollipops reserve room for displayed values. The Chromium fixture exercised all seven chart types with twelve categories and large values. It verified the archive's exact numeric data and category keys and checked for overlapping labels at mobile, tablet and desktop widths. The local HTTPS rehearsal also verified horizontal bar and line charts created through MCP. The source suite passed 347 tests on Ubuntu and 345 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.74.0 local verification

A 100% donut slice now renders as a complete ring, and zero-value categories remain in the legend without adding slices. Chromium measured the ring and confirmed that its center stayed empty. The local HTTPS rehearsal verified a separate twelve-category chart, with all names and values retained in the SVG description and twelve distinct slice colors. Long legend labels use abbreviations in the drawing. The source suite passed 346 tests on Ubuntu and 344 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.73.0 local verification

Long chart titles, units and source details now use a wrapping caption in strict delivery when they cannot fit inside the SVG. Chromium previously rejected the long metadata fixture on mobile, tablet and desktop. The corrected fixture passed, and the local HTTPS run confirmed the full title, units and source details in the verified HTML beside the unchanged data. A separate MDX compilation retained the long caption, source link and literal braces. The source suite passed 345 tests on Ubuntu and 343 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.72.0 local verification

A supported six-series grouped chart previously failed Gate 3 because the legend overflowed and native SVG titles and descriptions counted as hidden article text. The legend now uses multiple rows, and the visual check recognizes native SVG metadata. In the local HTTPS rehearsal, the MCP chart output passed visual verification and the downloaded HTML retained the full accessible description and all plotted values. Long legend labels are abbreviated in the drawing. The regression test still blocked a deliberately clipped visible label. The source suite passed 344 tests on Ubuntu and 342 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.71.0 local verification

The generated-hero repair tool reuses the draft history and frozen original review. OAuth fixtures rejected a read-only caller, another owner's job or media, a stale parent, and a fresh repair after the third failed check. The local Caddy and Chromium rehearsal repaired a blocked 94/100 rewrite with an approved replacement JPEG. Its independent fixture review reached the original 97/100 after the original job was deleted and the service restarted. The downloaded ZIP contained the replacement image and four screenshots. An exact retry recovered the verified job after deletion of the replacement media and blocked predecessor. The source suite passed 342 tests on Ubuntu and 340 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.70.0 local verification

The generated-hero handoff preserves identical retries while the delivery job is retained, including after deletion of the source media and original review. Fixture OAuth tests recovered ordinary and rewrite jobs after a restart, rejected another caller and detected changes to the Markdown, media credentials and baseline. Jobs created with the earlier fingerprint still replay while their media is available. The local Caddy and Chromium run recovered the same blocked rewrite after both deletions and a restart, rejected changed usage terms and denied a new submission without its media. The source suite passed 341 tests on Ubuntu and 339 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.69.0 local verification

The generated-hero delivery tool now accepts the approved original review for a rewrite. Through local Caddy HTTPS with fixture OAuth and Chromium, the tool rendered the approved synthetic JPEG, rejected a different Markdown revision and blocked a 94/100 rewrite against the original 97/100. The standard repair tool accepted a corrected 97/100 revision after the original was deleted and the backend restarted. The source suite passed 341 tests on Ubuntu and 339 on Windows, with two Windows symlink skips. Both portable manifests passed schema validation.

## Version 0.68.0 local verification

The verified delivery backend compares a rewrite with an owned original review under the same rubric. Chromium worker fixtures blocked 94 against an original 97 and cleared Gate 4 for 94 against 94. The archive recorded the passing comparison. An OAuth fixture preserved the reference across deletion of the original and a server restart, and an upgrade rehearsal reused a verified 0.67.0 review from the prior SQLite schema. The source suite passed all 340 tests on Ubuntu and 338 on Windows with two symlink skips. Both portable manifests validated. The [live editorial cases](CHATGPT-EDITORIAL-EVALS.md#private-work-run-on-12-december-2026) used the earlier 0.67.0 skills and starter.

## Version 0.67.0 local verification

The standalone source archive includes a root support policy alongside the security policy and issue forms. Package tests checked its links and Git reproduced all 219 source files. Both workflow triggers cover the new policy and passed local actionlint. Windows passed 335 tests with two symlink skips. The first Ubuntu run passed 336 tests and stopped one worker test at Chromium screenshot capture before its reviewer assertion. The separate Ubuntu rerun passed all 337 tests. Both portable manifests validated.

## Version 0.66.0 local verification

Localized Markdown and MDX exports can carry the approved original-language file hash and record a hash of the exact body they emit. The packaged Hugo rehearsal matched both hashes for an English and Canadian French draft pair, rendered reciprocal hreflang in preview and excluded both drafts from production. Fixtures detected edits to each file and kept the uploaded translation's own digest separate from its original-language source digest. Inline and attachment replay fingerprints matched version 0.65.0 when the new input was omitted. The source suite passed all 336 tests on Ubuntu and 334 on Windows with two symlink skips. Both portable manifests validated. Live ChatGPT file intake remains pending.

## Version 0.65.0 local verification

Hugo 0.172.0 recognized two localized exports from the extracted source as translations despite their different slugs. The draft build rendered reciprocal hreflang, canonicals and localized structured data, and the saved-page audit detected a deliberately removed return link. The production build excluded both drafts and retained the published control page. The source suite passed all 334 tests on Ubuntu and 332 on Windows with two symlink skips. Both portable manifests validated.

## Version 0.64.0 local verification

The optional OpenAI reviewer reserves each provider call against its own daily SQLite allowance. The fixtures verified a simulated provider failure, UTC rollover, and an interrupted delivery that kept its repair attempts. A separate six-caller check admitted exactly one reservation under a one-call limit. The source suite passed all 333 tests on Ubuntu and 331 on Windows with two symlink skips. Both portable manifests validated. Live model usage and billing remain pending.

## Version 0.63.0 local verification

The standard release build creates a public review ZIP containing the golden article, the synthetic hero, and both notices. The two attachment files matched the inputs from the packaged Windows Chromium and review-inbox run byte for byte. The validator rejected an extra review file even after checksum regeneration. The source suite passed all 330 tests on Ubuntu and 328 on Windows with two symlink skips. The hosted 0.51.0 fixture rebuilt byte for byte.

## Version 0.62.0 local verification

The hosted 0.51.0 fixture discovered personal notebook titles and IDs before requesting sources. Simulated responses covered owned, shared and combined lists, opaque page tokens, malformed resource names, and the requested page size. The local MCP fixture used the caller's `notebook.readonly` grant and declined a caller without an enrolled grant. The source suite passed all 329 tests on Ubuntu and 327 on Windows with two symlink skips. Both portable manifests validated. Google sign-in and the ChatGPT handoff remain unverified. [Notebook list API](https://developers.google.com/notebook/reference/rest/v1/notebooks/list)

## Version 0.61.0 local verification

The hosted 0.50.0 fixture applies a daily UTC allowance to approved Gemini media requests. The test plan reserved two narration calls before dispatch and retained the reservation after a simulated provider error on the first call. Fixtures verified concurrent admission, midnight rollover, and cap enforcement after archive deletion. A legacy ledger retained duplicate protection after adding the new counter. The source suite passed all 326 tests on Ubuntu and 324 on Windows with two symlink skips. Both portable manifests validated. Billing and live media behavior remain pending.

## Version 0.60.0 local verification

The visual gate disposes of the original browser context after a retryable capture failure and reopens the draft once with the same viewport, color mode and network restrictions. A Chromium fixture forced the original mobile and dark contexts to fail, then verified four readable screenshots in the reviewed ZIP. A terminal error now identifies the failing viewport. The packaged suite passed all 324 tests on Ubuntu on its first run and 322 on Windows with two symlink skips. Both packages passed the portable manifest schema check. The hosted 0.49.0 package uses fixture OAuth configuration.

## Version 0.59.0 local verification

The cluster fixture reopened an exported pause, retained the completed pillar, and resumed at the same unfinished article after an explicit request. The hosted 0.48.0 fixture rejected a paused article before fetching its attachment. The packaged suite passed 322 tests on Ubuntu and 320 on Windows with two symlink skips. The initial Ubuntu run passed 321 tests and failed when Chromium could not capture a screenshot before the changed-artifact test reached independent review. The unchanged full rerun passed. Live ChatGPT session handoff remains pending.

## Version 0.58.0 local verification

The visual gate retries one screenshot per viewport on a browser timeout or Chromium capture failure. Four fault-injection tests verified recovery and terminal failure handling. The packaged suite passed 320 tests on Ubuntu and 318 on Windows with two symlink skips. Both packages passed the portable manifest schema check. The hosted 0.47.0 package uses fixture OAuth configuration.

## Version 0.57.0 local verification

The hosted 0.46.0 package exports Markdown attachments directly to platform draft ZIPs. The fixture recovered the same export after the signed attachment URL changed and verified the exact source digest and original YAML header. Astro 7.5.1 loaded the exported draft with its approved title in draft preview and excluded it from the production build. Inline Markdown, Astro and Ghost examples retained their 0.56.0 retry digests and ZIP bytes. The packaged suites passed 316 tests on Ubuntu and 314 on Windows with two symlink skips.

## Version 0.56.0 local verification

The hosted 0.45.0 package prepares private platform draft ZIPs. All ten formats produced exact UTF-8 files, matching manifest hashes and reproducible ZIP bytes. The Ghost fixture verified download after restart and link invalidation after deletion. The packaged suites passed 310 tests on Ubuntu and 308 on Windows with two symlink skips. An initial Ubuntu screenshot-capture failure in the P0 verdict test cleared on the full rerun.

## Version 0.55.0 local verification

The hosted 0.44.0 package checks ordered numeric values carried by generated SVG charts. In the Chromium fixture, changing 2.4 and 1.5 to 4.8 and 3.0 left both bar widths identical. The sanitized HTML retained the different value sets and the translation audit flagged the change. Grouped-bar fixtures verified plot order, and MDX retained the same metadata. The packaged suites passed 308 tests on Ubuntu and 306 on Windows with two symlink skips.

## Version 0.54.0 local verification

The hosted 0.43.0 package flags changes to inline SVG chart geometry and preserves self-closing SVG elements in article HTML. In an offline Chromium fixture, the English and French charts had matching bar widths of 365 and 228.1 SVG units. Changing the second measurement from 1.5 to 1.7 increased its width to 258.5 SVG units and triggered the audit. The packaged suites passed 307 tests on Ubuntu and 305 on Windows with two symlink skips. An initial Ubuntu screenshot timeout during the stale-verdict test cleared on a sequential rerun.

## Version 0.53.0 local verification

The hosted 0.42.0 package adds an optional Linux launcher for verified article delivery. An unprivileged Bubblewrap profile rendered a draft, accepted a synthetic verdict through the file inbox, and served and deleted the reviewed ZIP. The fixture confirmed isolated mounts and network access, zero effective capabilities, and child cleanup after a timeout. Ubuntu passed 304 tests and Windows passed 302 with two symlink skips. Both platforms reproduced all 20 release checksums. [Worker isolation](CHATGPT-HOSTED-DELIVERY.md#isolate-article-delivery-on-linux)

## Version 0.52.0 local verification

The release validator checks that a fresh Git repository stages and restores all 215 archived files with identical bytes. This ran locally on Ubuntu and Windows. The application suite passed 303 tests on Ubuntu and 301 on Windows with two symlink skips. The source preview pairs with hosted fixture 0.41.0. [Release verification](CHATGPT-RELEASE.md#verify-from-an-extracted-source-zip)

## Version 0.51.0 local verification

The hosted 0.41.0 package adds an optional personal Gemini Notebook source inventory. Fixtures covered list pagination, exact source reads, unrelated source rejection, caller-specific read-only consent and the operator's fixed quota project. The extracted-source suite passed 303 tests on Ubuntu and 301 on Windows with two symlink skips. Each platform reproduced all 20 release checksums. [Notebook integration](CHATGPT-GOOGLE-INTEGRATION.md)

## Version 0.50.0 local verification

The hosted 0.40.0 source uses an offline Chromium context for PDF printing, with page scripts and service workers disabled. A print fixture confirmed that the page's local image appeared in the PDF. The extracted-source suite passed 300 tests on Ubuntu and 298 on Windows with two symlink skips. Each platform reproduced all 20 checksums from its respective build.

## Version 0.49.0 local verification

The hosted 0.39.0 package includes the human-review inbox cleanup command. Fixtures exercised preview, explicit removal, retention, late submission and linked-file handling. The extracted-source suite passed 299 tests on Ubuntu and 297 on Windows with two symlink skips. Each platform reproduced all 20 checksums from its respective build. [Editor packet retention](CHATGPT-VERIFIED-DELIVERY.md#retain-editor-packets)

## Version 0.48.0 local verification

The hosted 0.38.0 server removes expired archives about once a minute, even without requests. The idle-server fixture simulated SQLite contention, confirmed a retry removed the expired archive and its orphan draft series, and checked that the fresh archive and running job remained. The extracted-source suite passed 297 tests on Ubuntu and 296 on Windows with one symlink skip. Each platform reproduced all 20 release checksums from its respective build.

## Version 0.47.0 local verification

The hosted 0.37.0 server applies a 60-second deadline to the complete MCP request body. The Uvicorn fixture returned HTTP 408 for a stalled upload and served the next discovery request. The existing 10 MiB limit accepted a request at the boundary and returned HTTP 413 one byte beyond it. The extracted-source suite passed 296 tests on Ubuntu and 295 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.46.0 local verification

The hosted 0.36.0 worker accepts up to 32 KiB of verdict output and shares one deadline across stdout and process exit. Tests covered an oversized verdict, a valid boundary-size verdict with standard error output, and a reviewer that closed stdout before exiting. An initial Windows loopback failure exposed a dependency unavailable in the native worker. The corrected implementation passed 293 Ubuntu tests and 292 Windows tests with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.45.0 local verification

The hosted 0.35.0 subprocess fixtures confirmed that delivery workers and reviewers retain reviewer settings while excluding backend project credentials from their environments. The extracted-source suite passed 290 tests on Ubuntu and 289 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.44.0 local verification

The hosted 0.34.0 cluster link inspection found the approved link in the matching saved draft and removed it from the review queue. Local fixtures distinguished missing links, unsupplied drafts, changed drafts and relative links awaiting a confirmed source URL. The extracted-source suite passed 289 tests on Ubuntu and 288 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.43.0 local verification

The hosted 0.33.0 cluster tools recorded an approved draft revision against its expected previous digest. The composting example kept its confirmed URLs and batch progress after the link edit. A stale digest was rejected, and the attachment fixture verified the revised bytes. The extracted-source suite passed 288 tests on Ubuntu and 287 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.42.0 local verification

The hosted 0.32.0 cluster tools recorded an attached Markdown file and compared it with the saved checkpoint. The original UTF-8 bytes matched, and a copy with normalized line endings differed. The extracted-source suite passed 287 tests on Ubuntu and 286 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.41.0 local verification

The hosted 0.31.0 topic-cluster tool reconciled an approved revision of the composting example. It retained the pillar, reported the changed brief for review, and supplied the next draft and confirmed links after reopening the checkpoint. The extracted-source suite passed 285 tests on Ubuntu and 284 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.40.0 local verification

The hosted 0.30.0 sitemap audit checked two URL sets built from the English and Canadian French Astro previews. Removing the return link produced one finding. Fixtures also covered cross-domain links, malformed alternates, unlisted pages, and OAuth attachment scope. The extracted-source suite passed 282 tests on Ubuntu and 281 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.39.0 local verification

The hosted 0.29.0 Markdown attachment audit checks recorded source and translation hashes. Independent PowerShell SHA-256 results matched the audit for UTF-8 drafts with BOM and CRLF. Changing the source alone left the translation-body result unchanged. The extracted-source suite passed 281 tests on Ubuntu and 280 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.38.0 local verification

The hosted 0.28.0 attachment tool built an inventory from Markdown frontmatter and returned coverage results under a read grant. The localized Astro export round trip retained the translation group ID, source language and Canadian French URL. Legacy source-slug metadata also passed, and the importer rejected duplicate locale fields and conflicting source declarations. The extracted-source suite passed 280 tests on Ubuntu and 279 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.37.0 local verification

The hosted 0.27.0 coverage tool groups expected translations and reports supplied URLs, pending URLs and inventory gaps. The Astro and draft fixtures returned one supplied URL and one pending URL. Two German versions were unobserved in partial mode and missing in complete mode. The extracted-source suite passed 278 tests on Ubuntu and 277 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.36.0 local verification

The hosted 0.26.0 translation audit detected a dropped SVG chart, missing accessibility text, and a changed label reference. The German example preserved the chart, command, table and structured data while using the approved replacement link and leaving its canonical pending. The extracted-source suite passed 276 tests on Ubuntu and 275 on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.35.0 local verification

The translation check in hosted 0.25.0 detected nested structured data changes, including moving a typed author to the publisher field without changing its type. English and Canadian French Markdown exports with the same structure passed. The extracted-source suite passed 274 tests on Ubuntu and 273 tests on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.34.0 local verification

The hosted 0.24.0 attachment tool audited two locale snapshots whose file order differed from the page URL mapping. It detected the missing return link and rejected invalid mappings, insufficient OAuth scope, invalid UTF-8 and an over-budget batch. The extracted-source suite passed 264 tests on Windows with one symlink skip. Ubuntu's initial run recorded 264 passes and one visual-verification failure in the artifact-change test. That test passed in isolation, and the full rerun passed all 265 tests. The initial visual failure did not recur, and its cause remains unconfirmed. Both platforms reproduced all 20 release checksums within their respective environments.

## Version 0.33.0 local verification

Saved HTML from the English and Canadian French Astro previews passed the canonical and alternate-link checks. A modified French snapshot produced both the expected canonical mismatch and the missing English return link. The loopback MCP test exercised saved HTML intake through `inspect_translation_group`. The extracted-source suite passed 264 tests on Ubuntu and 263 tests on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments. The hosted 0.23.0 fixture rebuilt byte for byte on Windows.

## Version 0.32.1 local verification

The push and pull request path filters cover all 213 files in the source ZIP, including the vendored corpus, issue templates and top-level repository files. Actionlint 1.7.12 accepted the workflow. Both focused packaging tests passed, and the extracted source reproduced all 20 release checksums on Windows. GitHub-hosted workflow execution remains pending.

## Version 0.32.0 local verification

The hosted 0.22.0 manifest passed the portable plugin schema and includes five positive and three negative directory review cases. Draft analysis, scheduling, analytics totals and translation parity returned the expected results for the supplied prompts. Local OAuth discovery exposed the referenced tools and required write access for attachment delivery. The extracted-source suite passed 262 tests on Ubuntu and 261 tests on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments. The review packet identifies the cases that still need a live ChatGPT run. [Directory review preparation](CHATGPT-DIRECTORY-REVIEW.md)

A fresh local Git checkout of the stand-alone source preserved all 213 files and reproduced the release checksums. A Detect Secrets scan flagged two entries. Review confirmed that one came from the unchanged CMUdict corpus and one from the synthetic OAuth test inputs.

## Version 0.31.0 local verification

The local delivery fixture now records phase timings and artifact sizes in its JUnit report. Three runs per platform measured a median submission-to-download time of 18.78 seconds on Windows and 12.33 seconds on Ubuntu under WSL2. The runs made no model or paid provider calls. The full extracted-source suite passed 262 tests on Ubuntu and 261 tests on Windows with one symlink skip. Both platforms reproduced all 20 release checksums within their respective environments. The hosted 0.21.0 fixture rebuilt byte for byte on Windows. [Measurement method and ranges](CHATGPT-VERIFIED-DELIVERY.md#local-delivery-timing)

## Version 0.30.0 local verification

The installed analyzer used the packaged CMUdict corpus with its downloader disabled on both platforms. The extracted release passed 262 tests on Ubuntu 24.04.5 with CPython 3.11.18 in an isolated WSL2 filesystem. That run included the loopback MCP delivery test, real Chromium, the optional FFmpeg test and the symlink case. Windows CPython 3.11.9 passed 261 tests with one symlink skip. Both platforms reproduced all 20 archive checksums within their respective environments. The hosted 0.21.0 fixture rebuilt byte for byte on Windows. [Corpus provenance](CHATGPT-PROVENANCE.md)

## Version 0.29.0 local verification

The source release declares six runtime dependencies the backend imports directly. Clean Windows installs verified the package metadata, `pip check`, the installed CLI and packaged references under CPython 3.11.9 and 3.13.12. Each extracted-source suite passed 260 cases with one symlink skip. A separate runtime-only install started the CLI and loaded the backend resources without the test extra. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source.

## Version 0.28.0 local verification

Sanity fixtures exercised exact draft and dataset targeting, approval, write-time revision conflicts, repeat rollback and restoration of an empty tag array. A loopback fixture ran the adapter's queries through `groq-js` and its patches through `@sanity/mutator`. The original reference metadata, created tag and published document were preserved. The extracted Windows suite passed 260 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source.

## Version 0.27.0 local verification

Strapi REST fixtures exercised approval, the draft revision and status checks, default-locale drift and repeat rollback. The adapter applied and restored relations through the REST API of a disposable Strapi 5.66.0 instance. It verified both an explicitly selected French draft and an English draft selected through the site's default locale. The runs preserved the published versions and the created topic records. The extracted Windows suite passed 256 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source.

## Version 0.26.0 local verification

Shopify GraphQL fixtures exercised the rollback CLI, exact approval, receipt requirements, case-insensitive tag comparison, revision drift and retry. A concurrent unrelated tag was preserved. The default 2026-10 read, add and remove operations passed validation against Shopify's public schema. The shared rollback also passed an apply-and-restore run against the Admin API of a disposable Ghost 6.83.0 instance. The extracted Windows suite passed 252 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source. [Shopify GraphQL schema guide](https://shopify.dev/docs/api/shopify-app-react-router/latest/guide-graphql-types)

## Version 0.25.0 local verification

Ghost REST fixtures exercised approval, exact tag ordering, changes to the post revision, a concurrent-write response and repeat rollback. The adapter applied, restored and replayed a tag update through the real Admin API of a disposable Ghost 6.83.0 instance on loopback. The draft title, content, status and primary tag remained intact. The Windows release suite passed 248 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source.

## Version 0.24.0 local verification

The source ZIP includes the WordPress operator rollback. REST fixtures exercised the CLI, approval checks, drift detection, lost-response recovery and retries. A disposable WordPress 7.2 Playground run verified that the native REST controller restored prior tags and categories while preserving the draft content, term records and another post's assignments. The extracted Windows suite passed 244 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte from this source.

## Version 0.23.0 local verification

The release checker validated sixteen editorial skills and their standalone archives against the source ZIP. It also validated the hosted 0.21.0 fixture, including its additional delivery skill and OpenAI OAuth configuration. A deliberately broken reference failed the check even with regenerated matching checksums. Both root manifests and the base MCP transport passed the published Agent Plugins 1.0 schemas. The extracted Windows suite passed 240 cases with one symlink skip, and all 20 release checksums reproduced.

## Version 0.22.0 local verification

The ordinary Chat starter includes the license and attribution notices and links to its embedded reference headings. Automated checks resolved the generated reference links, and offline Chromium followed both the evidence and persona-schema links. The source archive includes eight fixed editorial prompts. The extracted Windows suite passed 238 cases with one symlink skip. All 20 release checksums reproduced. The hosted 0.21.0 fixture also rebuilt byte for byte from this source. Fresh ChatGPT conversation results remain pending.

## Version 0.21.0 local verification

The notebook workflow searches supplied exports and returns original traceable excerpts with source details, locators and revision IDs. The installed distribution selected a matching excerpt outside the checkout. Hosted OAuth fixtures exercised the attachment contract without contacting Google. The extracted Windows suite passed 236 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.21.0 fixture rebuilt byte for byte.

On 12 December 2026, the installed 0.20.0 site reader observed 11 internal links on the public RFC 9309 page. It respected the RFC Editor's robots exclusion for its authors directory and left that page's links unknown. [RFC 9309](https://www.rfc-editor.org/rfc/rfc9309.html) [RFC Editor robots.txt](https://www.rfc-editor.org/robots.txt)

## Version 0.20.0 local verification

The optional page reader checks an operator-enabled host and reads up to four inventory URLs the caller approves. A loopback HTTPS fixture verified that the reader honors robots exclusions, reports redirects without following them and updates link observations only for successful reads. OAuth fixtures verified read scope. The extracted Windows suite passed 234 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.20.0 fixture rebuilt byte for byte. Public-site and ChatGPT workspace tests remain pending.

## Version 0.19.0 local verification

Pasted HTML and authorized HTML attachments can supply link evidence for existing inventory entries. The installed backend read a generated four-page Hugo site from outside the checkout. One supplied page left three pages with unknown link coverage. A complete inventory and all four snapshots identified the one intentionally unlinked article. OAuth fixtures checked attachment authorization. The extracted Windows suite passed 221 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.19.0 fixture rebuilt byte for byte.

## Version 0.18.0 local verification

Pasted XML sitemaps and authorized sitemap attachments produce incomplete audit inventories without visiting listed URLs. The importer read a local Hugo sitemap index and five URLs from each of its two language sitemaps. Link coverage stayed unknown. The extracted Windows suite passed 217 tests with one symlink skip. All 20 release checksums reproduced, and the hosted 0.18.0 fixture rebuilt byte for byte.

## Version 0.17.0 local verification

The source archive builds and installs the `chatgpt-blog` Python distribution. In a clean Windows environment outside the source directory, the installed command rendered a public fixture, passed the synthetic reviewer verdict through the delivery gates and returned the protected archive. The measured submission-to-verified time was 12.21 seconds for one 2,423,161-byte archive. This run used no paid calls. The extracted Windows suite passed 207 cases with one symlink skip. All 20 release checksums reproduced from the extracted source, and the hosted 0.17.0 fixture rebuilt byte for byte.

## Version 0.16.0 local verification

Localized platform exports preserve supplied JSON-LD in static HTML, Markdown frontmatter and portable CMS metadata. The translation audit reads multiline YAML frontmatter and detects changed schema types. Offline Chromium read the original localized JSON-LD values from the HTML head. An authenticated loopback MCP run verified the new inputs and rejected invalid JSON-LD. The extracted Windows suite passed 207 cases with one symlink skip. All 20 release checksums reproduced, and the hosted 0.17.0 fixture rebuilt byte for byte.

## Version 0.15.0 local verification

Localized drafts carry the confirmed-language map from the translation group into HTML, generator frontmatter or CMS editorial metadata. Chromium and Astro verified reciprocal links, language, canonicals and draft handling. The source includes an optional OpenAI reviewer that was exercised with simulated API replies. The extracted Windows suite passed 202 cases and skipped one that requires symlink privileges. All 20 release checksums reproduced. The hosted 0.16.0 fixture rebuilt byte for byte with seventeen skills and example OAuth endpoints.

## Version 0.14.0 local verification

This preview includes direct Unsplash, Pexels and Pixabay discovery. Provider fixtures cover credit, cache behavior and confirmation before recording Unsplash usage. Local destination tests checked six static site generators and draft imports into WordPress and Ghost. The extracted Windows suite passed 189 cases and skipped one that requires symlink privileges. Two source builds reproduced all 20 checksums. The hosted 0.15.0 fixture reproduced byte for byte with seventeen skills and example OAuth endpoints. Expanded ChatGPT and live provider tests remain pending.

## Version 0.13.0 local verification

This preview adds historical keyword metrics for an approved list, private Google performance reports, and a quota view backed by the analytics skill's bundled reference. The extracted Windows suite passed 184 cases with one skip for unavailable symlink privileges. All 185 cases passed in the new Linux image with external networking disabled. All 20 release artifacts rebuilt with matching checksums. The hosted 0.14.0 fixture rebuilt byte for byte with seventeen skills. Provider fixtures exercised these changes locally.

## Version 0.12.0 local verification

The release contains sixteen standalone skill ZIPs, the combined editorial preview, the Markdown starter, the standalone source archive and release metadata. A clean Windows Python environment installed the pinned dependencies, reproduced all 20 checksummed artifacts and ran the extracted suite with 170 passes and one skip for unavailable symlink privileges. The hosted 0.13.0 fixture build includes seventeen skills and rebuilt byte for byte. Provider responses and CMS writes were simulated. The local FFmpeg test encoded MP3 from WAV. The expanded skills remain local.

## Version 0.11.0 local verification

The sixteen standalone ZIPs, combined preview, Markdown starter and hosted fixture for 0.12.0 rebuilt byte for byte. The server suite with upstream content-decay, discourse and chart tests reported 159 passed and one Windows symlink skip. Separate hosted checks tested media download authorization and the exact-revision hero handoff. Provider responses, notebook data and WordPress writes were simulated. No paid calls or external writes were made.

## Version 0.10.0 local verification

The fifteen standalone ZIPs, combined preview, Markdown starter and hosted fixture for 0.11.0 rebuilt byte for byte. The server suite with upstream content-decay, discourse and chart tests reported 148 passed and one symlink skip. Focused follow-up checks exercised the Google enrollment command with a mocked consent flow and verified the read scope and key isolation of the PageSpeed tool. Provider tests used simulated responses. No live report, Indexing notification or workspace upload was run.

## Version 0.9.0 local verification

The fourteen standalone ZIPs, combined preview, Markdown starter, and hosted fixture archive for 0.10.0 rebuilt byte for byte. The server suite plus upstream content-decay and discourse tests reported 99 passes and one skip for unavailable symlink support. The suite exercised the loopback server with Chromium, locally formatted all ten platform draft types, and used a simulated ChatGPT attachment for the analytics tool. The current build remains local.

## Version 0.6.0 local verification

The ten standalone ZIPs, combined preview, and Markdown starter rebuilt byte for byte from two working directories. The hosted fixture archive for version 0.7.0 also rebuilt byte for byte. All 33 FLOW reference hashes matched the archives' copies. The backend, content decay and discourse test run reported 73 passes and one skip for unavailable symlink support. FLOW upstream tests reported 34 passes and six failures caused by unavailable Windows symlink creation. The repurposing and FLOW conversation acceptance cases are prepared for live testing.

## Version 0.2.0 verification

The portable manifest passed the Agent Plugins schema check. The marketplace resolves to the package. The combined plugin, three standalone ZIPs and starter contain the expected source files and bundled references. Rebuilding from a separate working directory produced byte-for-byte identical artifacts. Upstream skill metadata and repository consistency validation also passed.

Version 0.2.0 is a local preview. The signed-in workspace still has the two skills from 0.1.0. Live activation, automatic selection, source handling and rendered ChatGPT output for the new preview have yet to be exercised.
