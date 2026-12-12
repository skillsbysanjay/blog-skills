# Source provenance

ChatGPT Blog was developed from [AgriciDaniel/claude-blog](https://github.com/AgriciDaniel/claude-blog) on the `chatgpt-rewrite` branch. Its starting upstream commit is [cb1e6b6](https://github.com/AgriciDaniel/claude-blog/commit/cb1e6b6). The original code's MIT license and copyright remain in [LICENSE](../LICENSE).

The ChatGPT skill instructions, MCP server, tests and packaging are part of the port. The source release includes upstream Python utilities for scoring, rendering, preflight, voice learning, analytics comparison, discussion research, chart generation and speech helpers. It retains the golden article fixture, locale profiles and relevant reference material where used.

- The packaged FLOW framework and prompt library retain Daniel Agrici's CC BY 4.0 credit. The source archive preserves the reviewed reference hashes in `skills/blog-flow/references/flow-prompts.lock`. The packaged skill compares the files with that lock before including them.
- The [upstream notices](../NOTICE) record retained credits, including impeccable and last30days-skill. Keep relevant notices and examples with derivatives.
- The public directory review ZIP uses the upstream golden article with its inline links removed and a synthetic solid-color PNG created by the local delivery test, with credit `Generated for this test` and license `CC0-1.0`. Provider-generated media, credited stock images and user-supplied workspace files follow their own usage terms and stay in the corresponding delivery workflow.
- Runtime dependencies and the optional Chromium and FFmpeg installations are governed by their own terms. Archive builds do not redistribute their binaries. The container recipe downloads dependencies when the operator builds the image.
- The backend release and container include the Carnegie Mellon Pronouncing Dictionary (CMUdict 0.6) from the NLTK Data corpus. The packaged data and README are copied unchanged from the official `cmudict.zip` with SHA-256 `d07cca47fd72ad32ea9d8ad1219f85301eeaf4568f8b6b73747506a71fb5afd6`. The README beside the dictionary retains the Carnegie Mellon University copyright and redistribution terms. [Corpus record](https://github.com/nltk/nltk_data/blob/gh-pages/packages/corpora/cmudict.xml)

Refer to the [release guide](CHATGPT-RELEASE.md) for the exact build and verification steps. Public naming and publisher identity remain subject to the maintainer's publication decision.
