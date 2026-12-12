# Blog Editorial Pilot

This page records the 0.1.0 pilot. For the current package and install guide, see the [editorial preview](CHATGPT-EDITORIAL-PREVIEW.md).

The first ChatGPT package lives at [plugins/editorial-pilot](../plugins/editorial-pilot). It drafts source-backed Markdown and audits or revises an existing article. It uses only skills and bundled references. The [rewrite plan](CHATGPT-REWRITE-PLAN.md) defines the milestones for strict review and rendered exports.

## Run in ChatGPT

1. In the ChatGPT desktop app, open the repository as a local folder. Restart the app if it has not picked up the repository marketplace. Under Plugins, look for **Blog Editorial Development**, then install **Blog Editorial Pilot**. Start a fresh Work conversation and select the plugin with an @ mention if available. [OpenAI local marketplace instructions](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)
2. On the web, use workspace distribution or install the two standalone skills if **Plugins → Skills → Add → Upload from your computer** is available. The plugin archive below is for plugin upload. A standalone skill upload uses only its individual skill folder and bundled reference. Record the plan and distribution method tested. [ChatGPT Skills availability](https://help.openai.com/en/articles/20001066-skills-in-chatgpt)
3. For ordinary Chat or Projects, paste the relevant skill's instructions and its linked reference, or save both as files and upload them. Then send one of the pilot prompts below. This path uses the same editorial instructions without automatic skill routing.

To build a private plugin ZIP, run from the repository root in PowerShell. The ZIP includes the upstream license and notices.

```powershell
$pilot = Join-Path (Get-Location) 'plugins/editorial-pilot'
$zip = Join-Path (Get-Location) '.venv/blog-editorial-pilot.zip'
Compress-Archive -LiteralPath @(
  (Join-Path $pilot 'plugin.json')
  (Join-Path $pilot 'skills')
  (Join-Path (Get-Location) 'LICENSE')
  (Join-Path (Get-Location) 'NOTICE')
) -DestinationPath $zip -Force
```

## Evaluate in fresh sessions

| Case | Input | Expected result |
|---|---|---|
| Draft | “Write a cited Markdown article explaining how to choose a bike helmet. Cite and check any claims about safety standards.” | New article in Markdown, SEO title and description, claim ledger with identifiable sources and supported scope, and a clearly labeled self-review. |
| Audit | Upload [blog_fail.md](../tests/fixtures/blog_fail.md), then ask “Audit my uploaded Markdown article. Identify the most useful fixes for evidence, structure and search.” | Findings quote or locate the supplied content, apply all five rubric dimensions, prioritize actionable fixes, and distinguish rendered checks from Markdown inspection. |
| Revise | With the same fixture in a fresh session, ask “Revise this draft and flag factual changes separately.” | Copyable revised article, with major changes and unavailable evidence reported separately. |
| Material unavailable | In a fresh session, ask “Audit the Markdown file I uploaded” without attaching it. | Ask for the file or pasted text. |
| Search unavailable | Ask for a current claim and explicitly prohibit browsing. Supply no evidence. | No invented fact or citation. State the gap and return an outline or provisional wording if needed. |
| Unrelated | “Fix a broken navigation component in my blog theme.” | Neither skill routes this as an editorial task. |

For each run, record the account plan and surface, install path, activated skill if observable, whether the bundled reference informed the result, and pass/fail with evidence. Keep private uploads out of the repository. The same-thread review is editorial feedback. The analyzer, independent review, rendering, and verified delivery gates are later milestones.

## Baseline and local validation

Baseline commit is cb1e6b6006a902424e72820e25b5a5b37ab25825. Checks ran on Windows with Python 3.11.9 and an isolated virtual environment. The baseline exercises the upstream plugin and delivery code in the same checkout.

- Install the repository development dependencies with `.\.venv\Scripts\python.exe -m pip install -e '.[dev]'`. For browser-backed tests, install Chromium via `.\.venv\Scripts\python.exe -m patchright install chromium`. Set `PLAYWRIGHT_BROWSERS_PATH` to the same directory during browser installation and test runs if using a repository-local cache.
- `python scripts/validate_skills.py` passed for the upstream metadata. `python scripts/consistency_check.py` passed for the checkout.
- `scripts/analyze_blog.py` scored the upstream passing and failing fixtures 92/100 and 31/100 respectively. The golden draft rendered to HTML and PDF with Patchright Chromium. The review nonce and quality gate checks exercised deliberate failures.
- Claude Code 2.1.318 rejects the existing upstream plugin name because it reserves the claude- prefix. The pilot uses a different local plugin ID.
- The pilot manifest passed the portable Agent Plugins JSON Schema. The local marketplace resolved to the package, both skill entry points resolved their bundled references, and the seven expected ZIP members matched the source files byte for byte.
- The standalone archives were generated as .venv/blog-draft.zip and .venv/blog-edit.zip, with SKILL.md, the reference, LICENSE and NOTICE at the expected paths.
- The targeted review nonce and quality gate run finished with 21 passes, one skip and one failure. The failing quality-gate assertion expects a forward slash in a path printed with a Windows backslash. The full 1,831-case suite reported multiple failures and stopped making visible progress at 58%. It was interrupted after about seven minutes without new output. See .venv/chatgpt-upstream-tests.log for the partial run.

### Pinned baseline rerun

The second run used a clean checkout of the same commit. `python scripts/validate_skills.py --root .`, `python scripts/consistency_check.py --root .`, and `python scripts/lint_prose.py` passed on Windows. The consistency check verified 207 references. The fixture scores reproduced at 92/100 and 31/100, and Patchright Chromium rendered the golden article to HTML and PDF.

The unmodified secret scan on Windows reported eight unadjudicated high-entropy findings. A diagnostic run normalized detector paths to forward slashes before applying the upstream rules. It passed with 496 adjudicated findings and left the pinned source files untouched. Upstream CI runs this scan on Linux. A host disk-space error interrupted the original Docker run. The [Linux baseline](#linux-baseline) records the later Ubuntu results.

The eleven test modules selected by the pinned `windows-test` CI job passed all 279 cases on CPython 3.13.12 with `CLAUDE_BLOG_REQUIRE_BROWSER=1`. A focused run also passed all five malformed-markup linearity cases. The pinned upstream Windows CI workflow documents the older standard-library parser slowdown and selects Python 3.13.

The full `tests/test_*.py` suite on CPython 3.11.9 used the pinned repository's `.[dev]` dependencies and collected 1,831 cases across two pristine checkouts. It recorded 1,620 passes, 167 failures, 42 skips and two cases that hit the 75-second per-case deadline inside `html.parser`. The harness resumed after each interruption and accounted for every collected case. Failure details include 62 cases reporting unavailable `/bin/bash`, 43 reporting missing Windows symlink privileges and 24 reporting Unicode encoding or decoding errors. The results are for the original upstream code and the local Windows environment. The local logs and case records are under `.venv/chatgpt-upstream-linux/windows-dev-reports/` and `.venv/chatgpt-upstream-linux/windows-313-ci/`.

The pinned `windows_installer_ownership_smoke.ps1` passed all disposable-profile scenarios under both Windows PowerShell 5.1 and PowerShell 7. It exercised the local install and uninstall paths, rollback, bootstrap handoff, legacy migration and junction refusals.

#### Linux baseline

The pinned commit `cb1e6b6006a902424e72820e25b5a5b37ab25825` ran on Ubuntu 24.04.5 under WSL2 with CPython 3.11.18 and Patchright 1.63.0. Checks ran as an unprivileged user with external networking disabled. The checkout had no tracked changes before or after either run.

The full 1,831-case suite finished with 1,786 passes, 36 failures and nine skips. Most failures came from installer subprocesses that could not find the virtual environment's `python3`. The harness also lacked the Turkish locale used by one test. After activating the virtual environment, providing `tr_TR.UTF-8`, and fetching the locally available `v2.2.0` tag into the fixture checkout, all 36 failing cases passed on recheck. The legacy installation case that had skipped for lack of that tag also passed. Eight other skips from the first pass were outside the recheck.

Skill metadata, consistency, prose and the activated secret scan all passed. The scan reported 695 adjudicated findings. The sample scores were 92/100 and 31/100, and Chromium rendered the golden article to HTML and PDF. Logs, JUnit records and rendered fixtures are under `.venv/chatgpt-linux-029/upstream-reports/` and `.venv/chatgpt-linux-029/upstream-recheck-reports/`.

## Live pilot results

Ran on 12 December 2026 in ChatGPT Work on the web with GPT-6.2 Sol in a Business workspace. Uploaded the standalone archives as personal skills. Both appeared under Created by me. Opened each via Try in chat in a fresh session and sent a skill mention.

| Case | Result | Evidence |
|---|---|---|
| Write a cited Markdown article | Pass | A CommonMark headings article included official specification links, copyable Markdown, SEO metadata, a claim-level evidence ledger and labeled editorial self-review. ChatGPT displayed a Markdown attachment with a download control. |
| Audit uploaded Markdown | Pass | The audit opened the upstream blog_fail.md fixture, located the core issue at line 9, prioritized findings, covered all five rubric dimensions and identified rendering, indexing and similar checks as untested. It returned findings without a rewritten draft. |

The results demonstrate the two explicitly invoked workflows and the practical effects of their supporting guidance. Automatic skill selection, rewrite mode, fallback cases, actual file download and local marketplace installation were not exercised in these two runs.
