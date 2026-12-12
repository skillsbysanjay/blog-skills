# Verified delivery prototype

P2a connects the upstream deterministic analyzer, renderer and preflight checks to a local Streamable HTTP MCP server. The editorial preview can still produce an article and report without the server. The server accepts an article and credited hero, then returns either a verified ZIP or a blocked-job report.

## Run locally

From the migration checkout, use its Python environment and install the backend requirements. If you are using an extracted ChatGPT Blog release, install it with `python -m pip install .` in your virtual environment and use that environment's Python in the examples.

```powershell
.\.venv\Scripts\python.exe -m pip install -r server/requirements.txt
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.venv/chromium'
.\.venv\Scripts\python.exe -m patchright install chromium
```

Generate a local token and provide a reviewer command you control. The reviewer must run independently of the client making the delivery request. Never expose the token or server to a public network.

```powershell
$env:BLOG_DELIVERY_LOCAL_TOKEN = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
.\.venv\Scripts\python.exe -m server.mcp_delivery --reviewer C:\path\to\reviewer-executable
```

The installed `chatgpt-blog-delivery` command accepts the same arguments as `python -m server.mcp_delivery`. The default database path is `.venv/delivery-jobs.sqlite3`. To change it, pass `--database PATH` before `--reviewer`. Keep the database in a private directory. A kernel lock limits each database to one running server. Use the same server token across restarts when recovering retry keys. The URL is `http://127.0.0.1:8765/mcp`. The same server token protects the aggregate job counts at `/metrics`. Use the local token as an HTTP bearer credential. Supply a different port with `--port` before `--reviewer`. The reviewer is an operator-provided executable plus arguments. Article data reaches it on stdin as JSON and is never interpolated into a shell command.

## Test more than one caller

Provide `--user-tokens PATH` before `--reviewer` to load a private JSON object mapping each local username to a unique random bearer token of at least 32 characters. The reserved local operator keeps the token in `BLOG_DELIVERY_LOCAL_TOKEN`. Only the operator can read aggregate metrics. Jobs and retry keys are scoped to the authenticated caller, so another caller cannot inspect, delete, or mint download links for the job even if they obtain its job token.

With multiple callers enabled, direct HTTP artifact requests use the caller token in the Authorization header and the job token in X-Blog-Job-Token. Signed browser links are short-lived bearer grants. Anyone with the link can download until it expires or the job is deleted. This is a local test mode. The hosted connection still needs a production identity provider.

## Tool and reviewer contracts

| Operation | Inputs and result |
|---|---|
| analyze_draft | Markdown inlined as text up to 256 KiB. Returns the upstream mechanical analysis, which is separate from the editorial verdict. |
| start_delivery | A request object with a lowercase kebab-case slug matching the article's frontmatter, Markdown, the Base64 hero image, credit, and license. The hero must be a PNG, JPEG or WebP at least 1200×630, no larger than 5 MiB or 16 megapixels. The tool starts one background attempt and immediately returns a job ID and private job token. Supply an optional random idempotency_key to recover the same job and token after a transport retry. |
| repair_delivery | Submit a replacement draft and the ID and token of its latest blocked or interrupted job. The new job stays in the original draft history. Use a fresh idempotency key for the new revision. |
| repair_delivery_with_media_hero | Repair the latest blocked or interrupted job using a generated hero approved for the corrected Markdown. Pass the prior job ID and token in `previous_delivery`. The same repair limit and retry rules apply. |
| get_delivery | Job ID and its token. Returns running while delivery is in progress, or the gate report and verdict when it finishes. A verified result includes the artifact URL and archive digest. Unknown, expired and unauthorized jobs return not_found. |
| delete_delivery | Delete a finished job by ID and token. It removes the stored report, archive, and download access. The editor inbox has separate retention. |
| create_download_link | Authorize with the job token and receive a browser URL that expires in at most two minutes. The URL grants download access only. |
| export_blog_platform_draft | Store a private ZIP with the formatted platform draft and metadata. The hosted tool requires `blog:write`. Read the finished job and obtain a signed ZIP URL with `blog:read`. |
| export_blog_platform_draft_file | Store a platform draft ZIP directly from an authorized UTF-8 Markdown attachment. The tool requires `blog:write` and a configured attachment host in hosted mode. It records the source SHA-256 and preserves original frontmatter for review. |
| Download | In single-caller mode, GET the artifact URL using the job token as the HTTP bearer credential. In multi-caller mode, use the caller and job headers described above. The ZIP is only available for verified jobs. The MCP server token alone cannot download the ZIP. |

Each draft history allows three failed verification runs. Status includes the failure count and whether the current job can be repaired. Replaying the same transport request returns its original job. An interrupted worker with no gate verdict does not count as a failed verification. Deleting earlier attempts does not reset the count.

When the operator enables an exact attachment hostname, ChatGPT can use `start_delivery_with_files` and `repair_delivery_with_files` with Markdown and a hero supplied as attachments. The same gates and repair limits apply. Attachment tools accept UTF-8 Markdown up to 256 KiB and the same 5 MiB hero limit. They reject redirects, private destinations and incomplete downloads. A retry with the same attachment IDs and request metadata recovers the original job without re-fetching temporary download URLs.

For a verified rewrite, pass the original delivery's `job_id` and `job_token` in `review_baseline` on `start_delivery`, `start_delivery_with_files`, or `start_delivery_with_media_hero`. The original must belong to the same caller, be available at submission, and have a verified review under the current rubric. The server freezes the original revision hash, rubric version and score with the rewrite. Gate 4 blocks delivery if the new independent review scores lower, even when it scores 90 or higher. Successful archives and blocked reports record the comparison. Repairs inherit the frozen baseline across restarts and expiry or deletion of the original. The rewrite stores only the comparison metadata about the original.

The reviewer receives the rubric, verdict JSON schema, revision digest, and the Base64 bytes of the Markdown, rendered files, hero and credit, and four screenshots. Its response is one JSON object with the unchanged revision digest, bounded integer scores, a P0 list, and review notes. The backend calculates the total and blocks scores below 90, any P0, malformed or stale verdicts, and changes to the verified files. It packages the frozen bytes and includes their SHA-256 hashes with the delivery and review reports.

The hero credit and license come from the requester's supplied metadata. The service checks their presence and the supplied image. The browser renderer blocks remote requests. The asset integrity gate can separately inspect links in the article. For the initial slice supply a self-contained article and hero. An article referencing a local asset the backend does not receive will fail verification.

## Run with a local editor

Start the server with the bundled human reviewer and keep the inbox on a private local filesystem that supports hard links. Set the server review timeout slightly longer than the editor deadline so the reviewer can return the verdict.

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.venv/chromium'
$env:BLOG_DELIVERY_LOCAL_TOKEN = .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
$reviewInbox = Join-Path (Get-Location) '.venv/review-inbox'
$deliveryPython = (Resolve-Path '.venv/Scripts/python.exe').Path
& $deliveryPython -m server.mcp_delivery --review-timeout 660 --reviewer $deliveryPython -m server.human_review wait --inbox $reviewInbox --wait-seconds 600
```

1. Call `start_delivery` from a local MCP client and retain its job ID and token. Poll `get_delivery` for the result. Starting a delivery no longer ties up the client while the editor reviews it.
2. Open the newly created case folder under the inbox once `review-packet.zip` appears. The packet includes the exact artifacts, their hashes, the rubric, the review schema, and an unscored verdict template.
3. Have a separate editor inspect the artifacts and save a completed copy of `verdict-template.json` outside the ZIP. Keep its revision digest, fill in all five numeric scores, list any P0 findings, and add review notes.
4. Submit the completed verdict from a separate terminal. Replace the example folder and filename with the actual paths.

   ```powershell
   .\.venv\Scripts\python.exe -m server.human_review submit '.venv/review-inbox/<case-folder>' '.venv/editor-verdict.json'
   ```

5. Poll until the job is verified or blocked. A verified result contains an artifact URL that accepts the job token as its bearer credential.

The submit command rejects older revision digests, late decisions, and duplicate submissions. The backend enforces the score and severity requirements, and an unanswered packet times out. Job status and downloads are accessible until expiry. The server removes expired job records and archives at startup, on new submissions and about once a minute while running.

### Retain editor packets

Each inbox case includes a copy of the draft that the editor reviewed and may include a submitted verdict. Choose how many additional hours to retain cases after their review deadline. For example, preview the cases eligible under a 24-hour policy.

```powershell
python -m server.human_review prune --inbox .venv/review-inbox --retain-hours 24
```

Add `--apply` to remove the listed cases from the private inbox. The command only removes complete case folders containing the generated packet and optional verdict. It skips linked files, linked directories, and folders with editor-created files. A malformed packet or filesystem error is reported with a nonzero exit status. Inspect malformed or partial cases and copies outside the inbox under the operator's retention policy. Delivery deletion and expiry apply to the job database.

## Optional separate model review

Operators can select the OpenAI Responses reviewer for a server whose submitters have approved sending their delivery artifacts for paid review. Set `BLOG_REVIEW_OPENAI_API_KEY` through the operator's secret store and select a base model that supports image input, PDF input and Structured Outputs. The model ID is an explicit operator choice. [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create) · [File inputs](https://developers.openai.com/api/docs/guides/file-inputs) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

```powershell
$deliveryPython = (Resolve-Path '.venv/Scripts/python.exe').Path
$reviewUsage = Join-Path (Resolve-Path '.venv').Path 'openai-review-usage.sqlite3'
& $deliveryPython -m server.mcp_delivery --reviewer $deliveryPython -m server.openai_review --model '<model-id>' --usage-db $reviewUsage --confirm-external-review
```

The reviewer verifies the input digest, then sends the rubric and frozen Markdown, HTML, PDF, credit record, hero and screenshots in one request with response storage disabled. It uses no conversation history or tools. The default output limit is 4,096 tokens and the operator can set `--max-output-tokens` from 256 to 8,192. There is no automatic retry after a provider error, refusal or incomplete response. The backend validates the verdict, checks its digest and applies the score and P0 gates before release. Use the human reviewer for private or offline jobs that must stay on the operator's machine.

Set `--usage-db` to an absolute path in a private, persistent directory writable by the reviewer. All reviewer processes using that database share a default allowance of 12 OpenAI review calls per UTC day. Set `--daily-call-limit` to change the allowance or use zero to block all dispatch. The reviewer reserves a call after validating the evidence and before contacting the provider. Failed or interrupted requests keep their reservation. Exhaustion interrupts delivery before any transfer and preserves the draft's repair attempts. The SQLite database records daily call counts. Keep the provider project budget separate from this call limit.

## Verify the local slice

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path (Get-Location) '.venv/chromium'
.\.venv\Scripts\python.exe -m pytest server/tests -q
```

The tests use the public upstream golden article with links removed to avoid external network dependencies. They use real Chromium rendering, the local human reviewer adapter with a synthetic editor decision, and a separate synthetic reviewer process for negative cases. The test scores exercise the delivery contract without assessing editorial quality.

This service binds to loopback. It stores up to six jobs and their archives in a private SQLite database, with one active job at a time. Finished jobs expire after 30 minutes. An interrupted job gets a terminal diagnostic after restart. Access uses local bearer credentials. A hosted beta still needs per-user authentication, worker isolation, browser-compatible downloads and a verified connection to ChatGPT Work. The local artifact route has yet to be exercised in ChatGPT. See [OpenAI's MCP server guide](https://developers.openai.com/plugins/build/mcp-server) for the hosted transport and authentication requirements.

## Local verification result

The P2a suite passed seven integration cases on Windows with Patchright Chromium. They exercised MCP initialization, analysis, all five delivery gates, a protected artifact download, exact artifact hashes, refusal of a low score, refusal of a P0 finding, refusal of a stale review, a missing PDF, and a change after the review snapshot. The human review adapter completed a full job with a synthetic editor entry. The tests also rejected duplicate decisions and verdicts submitted after expiry.

## Local delivery timing

Preview 0.31.0 ran three fresh test processes on Windows with CPython 3.11.9 and three on Ubuntu 24.04.5 under WSL2 with CPython 3.11.18. Each used the same link-free golden draft, synthetic hero, real Chromium and a synthetic decision submitted through the local human-review command. The Ubuntu measurements ran in a loopback-only network namespace. Times are medians with observed ranges in parentheses.

| Phase | Windows | Ubuntu under WSL2 |
| --- | ---: | ---: |
| Analyze draft | 1.11 s (1.07–1.13) | 1.04 s (0.99–1.06) |
| Standalone HTML/PDF render command | 2.87 s (2.76–2.89) | 1.70 s (1.70–1.83) |
| Submit to review packet | 14.61 s (14.59–55.14) | 9.53 s (8.96–23.46) |
| Submit to verified result | 18.20 s (17.96–58.59) | 11.86 s (11.12–25.56) |
| Submit to completed archive download | 18.78 s (18.44–59.08) | 12.33 s (11.58–26.03) |
| Protected archive GET | 25 ms (21–38) | 29 ms (29–33) |
| Verified ZIP | 2,423,129 bytes | 4,595,376 bytes (4,595,372–4,595,377) |

The render command measures HTML and PDF generation, including process startup. The review-packet timing also includes visual checks, screenshots and polling. Completion timings include the integration test's retry and authorization checks and its synthetic editor submission. The four compressed screenshots account for most of the archive size difference.

Each sample made zero model or paid provider calls and incurred zero provider charges. The separate model-review fixture checks that a request contains only the approved evidence and that the reviewer sends one HTTP request. Its response is simulated. ChatGPT drafting latency, live review tokens, external provider costs and hosted throughput still need authorized measurement. The current backend exposes one active delivery per instance, six stored jobs, bounded input sizes, and a 1–900 second review timeout. Configure a budget before enabling paid review. [Delivery contracts](#tool-and-reviewer-contracts) [Model review](#optional-separate-model-review)

From the extracted source with the test dependencies and Chromium installed, repeat the following in three fresh processes. Use a different XML path for each run.

```text
python -m pytest server/tests/test_delivery.py::test_loopback_mcp_delivery_and_protected_download -q -o junit_family=xunit1 --junitxml=delivery-sample.xml
```

The XML properties hold the phase durations and exact artifact sizes. For a separate render sample, time `python scripts/blog_render.py --md ARTICLE --out-dir OUTPUT --hero hero.png --pdf-engine playwright --json` with the fixture's Markdown and hero from the review packet. The measured fixture used fresh output directories. Local sample records are under `.venv/chatgpt-release-031/windows-measurements/` and `.venv/chatgpt-linux-029/0.31.0-measurements/`.
