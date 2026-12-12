# Build and verify a ChatGPT Blog preview

The source ZIP is the ChatGPT-first export of this migration. It includes the local plugin marketplace, editorial and hosted builders, and backend code with its tests. The checkout also retains the upstream Claude Code project for provenance and comparison.

## Build locally

```text
python plugins/build_chatgpt_release.py --output dist/chatgpt-blog-preview
python plugins/build_chatgpt_release.py --verify dist/chatgpt-blog-preview
```

The generated directory contains the source ZIP, combined editorial plugin ZIP, standalone skill ZIPs, the Markdown starter, the public directory review inputs, `release.json` and `SHA256SUMS`. The review ZIP is built from source fixtures using the Python standard library. The hosted package is built separately from a configured endpoint. Excluding hosted connection configuration keeps private identity and provider settings out of public artifacts. [Hosted package instructions](CHATGPT-HOSTED-DELIVERY.md)

## Verify from an extracted source ZIP

Create and activate a clean Python 3.11.5 or later virtual environment. Run the following from the extracted root:

```text
python -m pip install ".[test]"
python -m pip check
chatgpt-blog-delivery --help
python -m patchright install chromium
python plugins/editorial-pilot/build_preview.py
python -m pytest server/tests tests/test_blog_chart_generator.py tests/test_content_decay.py tests/test_discourse_research.py -q
```

With the test environment active, run `python plugins/validate_chatgpt_release.py DIST_DIRECTORY` against the generated release directory. The checker compares editorial and standalone ZIPs with the source archive, checks skill YAML and links to packaged files, and verifies the included license and notice files. Add `--hosted PATH_TO_HOSTED_ZIP` to check its skills and OAuth configuration against the same source release. These local checks cover the package produced by this project. Platform ingestion and tool discovery require their own acceptance run. [OpenAI packaging guide](https://developers.openai.com/plugins/build/plugins) [Agent Skills specification](https://agentskills.io/specification)

Use `--git-roundtrip` with Git installed to verify the standalone repository seed before publication. The validator stages the archived source in a temporary repository and compares the staged paths and checked-out bytes with the ZIP. It uses the package's Git attributes and ignore rules with user and system rules disabled. The workflow runs this check on Ubuntu and Windows.

The source ZIP includes its own Python project metadata. Install with `python -m pip install .` for the backend alone. The installed command can run from outside the extracted directory. Build the editorial ZIPs and Markdown starter from the extracted source tree.

Rebuild the release in a fresh directory with the same Python and ZIP compression runtime and compare `SHA256SUMS`. The Windows and Linux CI jobs install the extracted source, verify the command and installed resources, run the delivery and editorial tests, and compare checksums from two builds on each platform. Read the [provenance](CHATGPT-PROVENANCE.md) and [compatibility matrix](CHATGPT-COMPATIBILITY.md) before sharing a preview.

## Dependencies and compatibility

The backend requires CPython 3.11.5 or later. The release checks target Python 3.11 on Windows and Ubuntu. Verify any other interpreter and operating-system combination in the target environment before using it for delivery. The [migration checkpoint](CHATGPT-MIGRATION-STATUS.md) records the runs completed for each preview. [ChatGPT compatibility](CHATGPT-COMPATIBILITY.md) tracks the application surfaces and providers independently of Python.

`server/requirements.txt` pins direct runtime dependencies for both the source install and the container. Pip resolves transitive packages for the current platform. Archive checksum reproduction covers the packaged files. To reproduce an installed environment, keep the interpreter version, platform and resolved installation record alongside the archive checksum. Use the `[test]` extra for fixture validation.

Editorial package builds use the Python standard library and require no browser or API credentials. Rendered delivery uses the Chromium version fetched by the pinned Patchright package, and MP3 export uses an available FFmpeg executable. Provider features require their documented account and credentials. Check each feature on the [compatibility matrix](CHATGPT-COMPATIBILITY.md).

English readability scoring uses the bundled CMUdict corpus. The analyzer uses its approximate readability estimator if the dictionary is unavailable. [Corpus provenance](CHATGPT-PROVENANCE.md)

When changing a runtime pin, review its upstream release notes and license changes, build from the updated source, and install the extracted archive into a clean environment. Run `pip check`, the fixture suite and the package validator. Refresh the browser with Patchright when its pin changes. Exercise the features affected by the update and record the interpreter, operating system and observed limits before listing a new supported configuration. [Private security reporting](CHATGPT-SECURITY.md)

## Prepare the public GitHub repository

Use the extracted `chatgpt-blog-source-<version>.zip` as the repository root. It contains the ChatGPT-first `README.md`, application code, tests, GitHub workflow, issue forms, and root-level support, privacy and security policies. The publisher chooses the public repository, tag, maintainer contact and publication date. Record the tested platforms and remaining limitations with the release artifacts. [Migration checkpoint](CHATGPT-MIGRATION-STATUS.md) [Support policy](CHATGPT-SUPPORT.md) [Security policy](CHATGPT-SECURITY.md)

For GitHub release assets, use the complete public output of `plugins/build_chatgpt_release.py` so that the source and skill ZIPs, Markdown starter, release metadata and `SHA256SUMS` stay together. The hosted ZIP is specific to the connection settings supplied by an operator and belongs with that deployment. [Hosted setup](CHATGPT-HOSTED-DELIVERY.md)

The [compatibility matrix](CHATGPT-COMPATIBILITY.md) records optional hosted and provider validation. The [directory review packet](CHATGPT-DIRECTORY-REVIEW.md) remains available for a future submission.
