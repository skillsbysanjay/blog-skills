# Hosted delivery setup

The application can run as an OAuth resource server behind an HTTPS proxy. The loopback mode remains available for development. Hosted installation and live ChatGPT testing are pending.

On 12 December 2026, the test workspace exposed **Add custom MCP server** with a **Tunnel** connection option. Platform tunnel creation rejected the requested workspace association with the available organization. The attempt created no tunnel. To continue this route, use an already linked Platform organization or have the workspace and Platform administrators request a reviewed association. A runtime key and live OAuth verification are still required after the association is approved. [Secure MCP Tunnel setup](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#associate-tunnels-with-the-right-organizations-and-workspaces)

## Configure the authorization server

Use a provider that supports the MCP authorization-code flow with PKCE S256 and issues RS256 OAuth access tokens with the `at+jwt` type. Set the token audience to the full MCP resource URL and issue scopes `blog:read` and `blog:write`. Use the exact redirect URI and client registration mode shown for the ChatGPT connection. [OpenAI authentication guide](https://developers.openai.com/plugins/build/auth)

Save a JSON file using actual HTTPS URLs:

```json
{
  "issuer": "https://identity.example.org",
  "resource": "https://blog-delivery.example.org/mcp",
  "jwks_url": "https://identity.example.org/oauth/jwks"
}
```

The server exposes protected resource metadata at `/.well-known/oauth-protected-resource/mcp`. Tool discovery lists each tool's scopes. Calls check the token signature, issuer, audience, validity window, subject and scope. Delivery records and retry keys are scoped to the issuer and subject. Metrics use a separate operator credential. Hosted tool calls use OAuth.

## Prepare the container

From the repository root, build the image:

```powershell
docker build --file server/Dockerfile --tag blog-editorial-beta:local .
```

The recipe installs matching Chromium, runs as UID 10001, and prepares a private state directory. Set `--build-arg ENABLE_MP3=1` for the optional FFmpeg encoder. The standard and MP3 images built on Docker Desktop's Linux engine. A local smoke test ran as UID 10001 with a read-only root filesystem and external networking disabled. Chromium produced a PDF, FFmpeg encoded MP3, and SQLite wrote to the mounted state directory. With the same runtime restrictions, the extracted-source suite passed 171 cases on the MP3 image. The standard image passed 170 and skipped its optional FFmpeg case.

The archived 0.64.0 source built the standard `linux/amd64` image from the packaged Dockerfile with Podman 4.9.3 in a separate Ubuntu 24.04.5 workspace under WSL2. The container ran as UID 10001 with a read-only root filesystem, networking disabled, all capabilities dropped, and a writable `/state` mount. A simulated reviewer produced a private ZIP with four screenshots. A second local identity could not obtain the archive, and job deletion invalidated the owner's signed link. A fresh container using the same state mount stopped at the one-call review limit with zero repair failures. The simulated provider received one request across both runs.

Each delivery runs in a separate subprocess with a deadline of the review timeout plus 180 seconds. The review window has its own limit. On Windows the supervisor uses a Job Object and starts Python through its native executable. On Linux it terminates the worker process group at the deadline. This timeout boundary is distinct from the operating-system privilege boundary.

The Chromium PDF renderer opens an offline browser context with page scripts and service workers disabled. Asset requests are restricted across the context, and local file URLs must resolve inside the draft folder. The visual review uses its own context for layout checks. Verify operating-system network and filesystem controls on the deployment host as well. [Browser context routing](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-route) [Offline emulation](https://playwright.dev/python/docs/emulation#offline)

The reviewer returns one JSON verdict on standard output. The worker accepts up to 32 KiB and stops the reviewer when it exceeds that limit. The review deadline covers reading the verdict and waiting for the reviewer to exit. Standard error is discarded by the worker. [Python subprocess I/O](https://docs.python.org/3.11/library/subprocess.html#subprocess.Popen.communicate)

The worker and reviewer receive project settings under `BLOG_REVIEW_*` and the internal Windows Python routing settings. Project credentials for the operator, providers, and Google grants stay in the server process environment. Put custom reviewer project settings under `BLOG_REVIEW_*` or supply them through its operator-managed command. The default subprocesses inherit the service account's filesystem and network permissions. [Subprocess environment behavior](https://docs.python.org/3.11/library/subprocess.html#subprocess.Popen)

Mount the OAuth JSON file read-only at `/run/blog/oauth.json`. Mount a private volume at `/state` for the database and editor inbox. Supply a persistent random `BLOG_DELIVERY_LOCAL_TOKEN` as a secret. It protects operator metrics and signs short-lived artifact URLs. Give Chromium writable temporary storage and adequate shared memory. Keep the container listener on the private side of the HTTPS proxy.

Pass these application arguments to the image:

```text
--bind-host 0.0.0.0 --database /state/delivery.sqlite3
--oauth-config /run/blog/oauth.json --review-timeout 660
--reviewer python -m server.human_review wait --inbox /state/review-inbox --wait-seconds 600
```

### Isolate article delivery on Linux

Pass `--worker-launcher /absolute/path/to/launcher` before `--reviewer` to use an operator-managed launcher for verified article delivery and repair. The first launcher argument is the absolute per-job scratch directory. The remaining arguments are the worker command. The server sends the request on standard input and reads the bounded results from that directory. A launcher that exits with an error interrupts the job. The worker timeout still applies.

This Bubblewrap example assumes the package lives at `/app`, Python in `/usr`, and the browser cache at `/opt/chromium`. Provision the separate review inbox before starting the server. If Python or its installed dependencies live elsewhere, mount those exact runtime paths read-only. Run the server as an unprivileged user on a host that permits the required user, mount, PID and network namespaces. [Bubblewrap documentation](https://github.com/containers/bubblewrap/blob/main/README.md)

```sh
#!/bin/sh
set -eu
work=$1
shift
exec /usr/bin/bwrap \
  --unshare-user --unshare-net --unshare-pid --unshare-ipc --die-with-parent --cap-drop ALL \
  --ro-bind /usr /usr --ro-bind /bin /bin --ro-bind /lib /lib --ro-bind-try /lib64 /lib64 \
  --ro-bind-try /etc/ld.so.cache /etc/ld.so.cache --ro-bind /etc/fonts /etc/fonts \
  --ro-bind /etc/passwd /etc/passwd --ro-bind /etc/group /etc/group \
  --proc /proc --dev /dev --tmpfs /tmp \
  --ro-bind /app /app --ro-bind /opt/chromium /opt/chromium \
  --bind /state/review-inbox /state/review-inbox --bind "$work" "$work" \
  --setenv HOME /tmp --chdir /app -- "$@"
```

The offline profile uses the file-based reviewer. Give the launcher and app files operator-controlled permissions. Keep the SQLite database, OAuth configuration and Google grants outside its mounts. Deployments that require a networked reviewer need a profile with an explicit egress policy. Run a public draft on the intended host and verify the worker's actual mounts and network namespace before processing private drafts.

For the optional OpenAI reviewer, make its dedicated usage database directory writable by the reviewer and persistent across workers and restarts. Keep it separate from the main delivery state. [Reviewer allowance setup](CHATGPT-VERIFIED-DELIVERY.md#optional-separate-model-review)

The local rehearsal used an unprivileged service on Ubuntu 24.04.5 under WSL2 and Bubblewrap 0.9.0. A probe beneath the launcher confirmed that the worker could write to its job scratch directory, the application mount was read-only, the private state directory was invisible, effective capabilities were zero, and the host loopback listener was unreachable. The MCP fixture rendered a draft, accepted a synthetic editor verdict through the mounted inbox, and downloaded and deleted the reviewed ZIP. A separate fixture confirmed that the worker timeout stopped a child running inside the sandbox. This profile still needs to be verified on the intended deployment host.

The extracted 0.64.0 release also completed a local Bubblewrap rehearsal of the optional OpenAI reviewer using a simulated Responses API. The reviewer ran as UID 1000, saw a read-only source mount and a separate network namespace with only loopback, and could write its dedicated usage database without seeing the delivery database directory. A one-call allowance produced a private ZIP with four screenshots. The other fixture identity was denied access, and deleting the job revoked the download link. A second service process reused the same usage database and received `review_daily_call_limit` with zero repair failures. The fixture recorded one provider request across the two processes. The live networked reviewer still needs verification on the intended host.

### Proxy and admission controls

Forward `/mcp`, `/.well-known/oauth-protected-resource/mcp`, and `/artifacts/` with the public Host preserved. Keep `/metrics` operator-only. Configure logs to exclude sensitive request fields and signed artifact query strings. The server accepts MCP POST bodies up to 10 MiB and allows 60 seconds to receive the complete body. The response is HTTP 413 when the body exceeds the size limit and HTTP 408 when the upload deadline expires. Set admission limits at the proxy. Verify a worker sandbox with separate operating-system permissions and an outbound network policy before using private drafts. [MCP transport setting](https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/src/mcp/server/fastmcp/server.py) [HTTP 408 and 413](https://www.rfc-editor.org/rfc/rfc9110.html#name-client-error-4xx)

### Caddy reverse proxy

This site block forwards the three public routes to a delivery server listening on the same host. Use the host in the OAuth resource URL and the backend's private bind address. Metrics still require the operator credential on the private listener. The access log drops request headers and the signed URL parameters. [Caddy reverse proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) [Caddy log filters](https://caddyserver.com/docs/caddyfile/directives/log)

```caddyfile
blog.example.org {
    log {
        format filter {
            wrap json
            fields {
                request>headers delete
                request>uri query {
                    delete signature
                    delete expires
                }
            }
        }
    }

    @delivery path /mcp /.well-known/oauth-protected-resource/mcp /artifacts/*
    handle @delivery {
        reverse_proxy 127.0.0.1:8765
    }
    handle {
        respond 404
    }
}
```

The local rehearsal used Caddy 2.11.9, a temporary loopback certificate, and a fixture JWKS. The packaged backend advertised the HTTPS resource URL, challenged missing and wrong-audience tokens, and enforced write scope. The owner submitted a draft, recovered the job with the same idempotency key, downloaded the reviewed archive, and deleted it. The downloaded files matched the SHA-256 hashes in the server report. A second identity could neither find the job nor obtain its archive. The public proxy returned 404 for metrics, and the private listener required the operator credential. The deleted archive's signed link returned 404. The final run inspected 76 access records and checked both service logs for fixture credentials and signed URL values. Live OAuth consent, ChatGPT workspace intake and deployed worker isolation remain acceptance checks.

The 0.68.0 rehearsal repeated these controls through Caddy 2.11.9 and used the extracted source ZIP. Two test identities presented tokens signed by the fixture issuer. Separate Chromium workers rendered the original draft, a rewrite, and a repair. A synthetic independent reviewer awarded 97 to the original and 94 to the rewrite. Gate 4 blocked the rewrite. After the original was deleted and the backend restarted, the repair scored 97 and passed against the frozen original score. The second identity could neither reuse the original baseline nor repair or download the first identity's draft. The owner downloaded the repaired archive, and its article, screenshots and comparison metadata matched the report. Deletion invalidated the signed links. The rehearsal checked 218 proxy access records and both backend logs for fixture credentials and signed URL parameters. Live OAuth consent and natural expiry through the deployed proxy still require workspace tests.

A separate 0.68.0 loopback TLS rehearsal let a real 120-second grant expire. The original link returned HTTP 200 at the pre-expiry checks and HTTP 404 after the advertised deadline. The verified job and archive hash persisted. The second identity was denied renewal. The owner obtained a new grant for byte-identical content. The expired grant remained invalid, and deletion revoked the replacement grant. All 75 proxy access records and both service logs were checked for fixture credentials and signed parameters. Real workspace download handoff and expiry on the deployed service remain pending.

### Storage and attachment settings

Expired jobs and archives are removed from the active SQLite database on startup and by a background pass every minute while the server is running. If SQLite reports an operational error, check the server log for cleanup warnings. The next scheduled pass retries cleanup. See the retention scope in the [privacy documentation](CHATGPT-PRIVACY.md).

The operator can preview and remove expired editor review packets with the `server.human_review prune` command. Set `--inbox` to the same mounted directory used by the reviewer and choose the retention period required for that inbox. [Editor packet retention](CHATGPT-VERIFIED-DELIVERY.md#retain-editor-packets)

For ChatGPT attachments, opt in with `--attachment-host` followed by the exact hostname used for the workspace's signed file downloads. Repeat the flag for each approved host. The server advertises the attachment tools only when configured. Those tools accept ChatGPT's file references and fetch them over pinned HTTPS without following redirects. Hostnames in the tests are fixtures. Confirm the real permitted hosts during the workspace test. [ChatGPT file inputs](https://developers.openai.com/plugins/reference#define-file-inputs)

The locale attachment audit `inspect_translation_group_files` requires `blog:read` and a confirmed page URL for each file ID. It parses up to ten UTF-8 HTML files, with the saved-HTML limits of 256 KiB per file and 1 MiB per call. The audit reads only the supplied files and compares their HTML head tags with the group.

The collection audit `inspect_translation_coverage_files` also requires `blog:read`. It builds the reusable coverage inventory from YAML frontmatter in up to ten attached Markdown drafts, limited to 256 KiB per file and 1 MiB per call.

The sitemap locale audit `inspect_translation_sitemap_files` requires `blog:read` and accepts up to four supplied URL sets. It checks the locale group's alternate links from those files.

The cluster tools `record_cluster_draft_file` and `inspect_topic_cluster_files` read UTF-8 Markdown with `blog:read`. The comparison accepts up to ten files, with at most 256 KiB per file and 1 MiB total. Both return portable checkpoint data and file digests.

`pause_topic_cluster` and `resume_topic_cluster` also use `blog:read`. They return a revised portable checkpoint without storing it on the server. Supply the latest saved checkpoint on later calls. Recording a new article against a paused checkpoint requires an explicit resume first.

Enable live site audits with `--audit-host` for each public HTTPS hostname the operator authorizes. This exposes `inspect_approved_blog_pages` to callers with `blog:read`. It checks robots.txt, honors crawl delays within the request budget, defers when a request-rate or visit-time rule applies, and reads up to four caller-approved URLs per request. Connections use validated public addresses and TLS, with no redirects, cookies or provider credentials. HTML responses are limited to 256 KiB. Keep the option unset on deployments that only accept supplied snapshots.

## Build the ChatGPT package

The hosted package combines the editorial skills and the verified delivery workflow. Pass a JSON file with the deployed MCP `resource`, the provider's `authorizationUrl` and `tokenUrl`, and a `client` object. Use the OAuth client registration mode supported by the connection. With DCR also supply `registrationUrl`. A provided client needs a public `clientId`. Enter any secret separately in the OpenAI connection settings. [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins#configure-mcp-authentication)

```powershell
python plugins/verified-delivery/build_plugin.py .venv/hosted-connection.json --output dist/blog-editorial-delivery.zip
```

Use real endpoints only for installation. The local archive test used fixture endpoints. It validated the portable manifests, the documented OpenAI OAuth extension separately, and reproducible ZIP contents. The unextended portable MCP schema does not accept the OpenAI-specific auth fields. The OpenAI Scan Tools and workspace connection still need live verification.

## Verify before workspace use

1. Confirm the image renders the public fixture and can recover its checked archive after restart.
2. Test discovery, consent, scopes and job ownership with two users over HTTPS.
3. Connect an approved ChatGPT test workspace. Run a public draft with a credited hero and a real editor verdict. Compare the downloaded ZIP with the recorded hashes.
4. Test expired links, a late verdict, rejected downloads, and deletion. Confirm the proxy logs contain neither tokens nor artifact grants.
5. Document actual compatibility and how to disable the test connection.

See [Verified delivery](CHATGPT-VERIFIED-DELIVERY.md) for local setup.
