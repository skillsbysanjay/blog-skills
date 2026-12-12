# Hero images and narration

The `blog-media` skill can hand off a user-supplied credited hero, prepare a native ChatGPT image request where available, or prepare an optional Gemini job. Audio uses an approved transcript for a summary, read-aloud or two-speaker dialogue.

## Enable connected generation

Set `BLOG_GEMINI_MEDIA_KEY` through the server's existing private environment configuration to enable `generate_blog_media`. The hosted tool requires `blog:write`. People with that scope can spend this provider project's quota. Use the operator's project quotas and budget settings. Test with simulated responses before enabling the key. [Gemini image generation](https://aistudio.google.com/docs/image-generation) [Gemini speech generation](https://aistudio.google.com/docs/speech-generation)

`prepare_blog_media` reports the model, payload, output format, call count and audio estimate. The skill asks the user to approve the exact transfer and cost before requesting generation. The server checks the plan digest, records the attempt before any Gemini calls and allows a single in-flight job. It keeps successful ZIPs private and uses the same expiry and signed-download controls as editor delivery. Retries with an unchanged approval recover the existing job. The attempt ledger persists after archive expiry.

Use `--media-daily-call-limit COUNT` before `--reviewer` to change the default allowance of 24 Gemini media calls per UTC day. Set it to zero to block provider dispatch while retaining plan previews. The allowance is shared by all callers using the same delivery database. Before dispatch, the worker reserves the entire approved call count against the current UTC day. Failed or interrupted provider attempts keep their reservations, and deleting an archive leaves the daily count intact. A plan denied by the cap makes zero Gemini calls and reports `daily_call_limit` and the next UTC reset time. Keep provider-side billing and quota controls for the actual project, especially when more than one deployment uses its key.

## Read the result

A hero ZIP contains the fitted JPEG and a provider credit. Usage terms require confirmation before using this asset in verified delivery. `start_delivery_with_media_hero` checks the exact Markdown revision and the caller's ownership of the media job. For a verified rewrite, supply the approved original in `review_baseline` to keep the review comparison with this handoff. [Delivery contracts](CHATGPT-VERIFIED-DELIVERY.md#tool-and-reviewer-contracts)

Keep the same `idempotency_key` and tool arguments when retrying. For deliveries started with source version 0.70.0 or later, an exact retry recovers the delivery while its job record is retained, even after the source media or original review is deleted. Deliveries created by earlier versions still need the source media to verify a retry.

If strict delivery is blocked or interrupted, use `repair_delivery_with_media_hero` with the corrected Markdown, the hero job approved for that exact revision, the confirmed usage license, and the latest delivery's `job_id` and `job_token` in `previous_delivery`. Give the repair a new idempotency key. The repair inherits the draft's review baseline and remaining attempts.

An audio ZIP contains WAV or optional MP3, the approved text transcript and metadata with the draft and asset digests. MP3 requires a server FFmpeg build with the libmp3lame encoder. Pass `--build-arg ENABLE_MP3=1` when building the optional container. Listen to a real provider result when evaluating pronunciation and fidelity.

To edit an image, enable attachment intake and include the image digest returned by `inspect_blog_media_reference` in the preview. After approval, submit the original attachment to `generate_blog_media_with_reference`. The server checks the image bytes before paying for the provider request. [Gemini image editing](https://aistudio.google.com/docs/image-generation)

Start with `--enable-openverse` to offer optional Openverse stock search. It returns candidates with catalog licenses and their original source pages. Review the chosen source and license, then attach the downloaded image with its credit. [Openverse API](https://api.openverse.org/v1/)

## Search a stock provider directly

`search_stock_hero_images` uses the explicitly selected configured provider and requires `blog:read` on a hosted server. It returns landscape candidates with author credit, source pages and license links. Use the source page to review applicable reuse restrictions and preserve its credit in the editor. Choose one provider per query.

| Provider | Enable and use |
|---|---|
| Unsplash | Set `BLOG_UNSPLASH_ACCESS_KEY` and `BLOG_UNSPLASH_APP_NAME` to the registered application's attribution slug. Display an API preview with the returned Unsplash-hosted image URL and credited links. After the user confirms actual use of a photo, call `record_unsplash_hero_use` with that photo ID and `blog:write`. It resolves and calls the official tracking link once. An uncertain outcome needs review before another tracking call. [Unsplash API documentation](https://unsplash.com/documentation) |
| Pexels | Set `BLOG_PEXELS_API_KEY`. Display a prominent Pexels link and credit the photographer with the original photo page. [Pexels API guidelines](https://www.pexels.com/api/documentation/#guidelines) |
| Pixabay | Set `BLOG_PIXABAY_API_KEY`. Follow the original page for acquisition and license review. Use images from your own storage for permanent embedding. The 24-hour cache stores normalized public metadata in a dedicated SQLite file next to the delivery database. Its 256-entry limit preserves existing results until expiry when the cache fills. [Pixabay API documentation](https://pixabay.com/api/docs/) |

The search adapters return metadata and source links. Attach a reviewed local image separately for verified delivery when its terms permit that use. Unsplash usage tracking is a provider API operation, separate from image discovery and article publication. Provider responses are exercised with local fixtures. Live quotas, approved usage and ChatGPT asset handoff remain to be verified.

Live Gemini runs and native ChatGPT asset transfer remain unverified.
