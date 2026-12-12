---
name: blog-media
description: Find credited stock photos, prepare or generate a blog hero image, or create narration from an approved article revision. Use for covers, read-aloud audio, summaries or two-speaker dialogue.
---

# Prepare a blog hero or narration

Read [media inputs and downloads](references/media-workflow.md). Use the article revision the user approved. Use `analyze_draft` with the exact Markdown to obtain its revision digest when the tools are available. Ask for the source article when needed.

- For a hero, use a credited uploaded or approved stock image if supplied. Preserve its source and reuse terms. If the user asks for native ChatGPT generation and it is available, use the image output and label its origin. For connected Gemini generation, prepare a specific visual prompt and alt text. Review the resulting image before asserting that the proposed alt text describes it. Check the applicable usage terms before strict delivery.
- For audio, offer summary, full read-aloud or two-speaker dialogue. Prepare a transcript from the article and preserve its meaning and cautions. Ask the user to approve the exact transcript and voices. Return the transcript alongside audio when generation succeeds.

For a requested stock search, use `search_openverse_hero_images` or `search_stock_hero_images` for the requested configured provider. Show the provider link, creator credit, original photo page and applicable license. Review the selected source and reuse terms before using the image. For an Unsplash preview, use its returned provider-hosted display URL where supported. When the user approves using that exact Unsplash photo, call `record_unsplash_hero_use` once with its ID. A preview or shortlisting alone requires no tracking call. For a local hero attachment, use a file the user has permission to supply.

For an edit, use `inspect_blog_media_reference` to identify the attachment and put that digest in the plan. With explicit approval to send the image, use `generate_blog_media_with_reference` with the same attachment.

With connected tools, run `prepare_blog_media` first. Show what will be sent, the model, voices if used, request count and applicable pricing estimate or source. Wait for the user's explicit approval before invoking `generate_blog_media` with the exact plan and digest. Keep the initial approval when recovering from a network interruption. If generation fails, inspect the job result before preparing any new paid attempt.

If the job reports `daily_call_limit`, tell the user when the allowance resets and keep the approved plan. Stop this attempt. Only submit again when the user still wants the job and the allowance is available.

Use `get_delivery` and `create_download_link` for the private media archive. When using a generated hero for strict delivery, use `start_delivery_with_media_hero` with the same Markdown revision and a user-confirmed usage license. For a rewrite, pass the authorized original verified job as `review_baseline` when available. For an editorial handoff, preserve the file and attribution. If generation tools are unavailable, provide the exact visual brief or narration transcript and identify the missing capability.

To repair a blocked or interrupted delivery with a generated hero, use `repair_delivery_with_media_hero`. Pass the latest job ID and token in `previous_delivery`, the media job approved for the corrected Markdown, the confirmed usage license and a fresh idempotency key.
