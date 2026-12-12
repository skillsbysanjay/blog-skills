---
name: blog-verify-delivery
description: Submit an article to Blog Verified Delivery for independent review, HTML and PDF export, screenshots and gate checks. Use when the user explicitly asks for verified delivery, requests the status of a submitted delivery, or wants to repair a blocked delivery. Ordinary drafting and editorial audits use the editorial skills.
---

# Verified blog delivery

Use the connected Blog Verified Delivery tools. If the tools are unavailable, explain that verified delivery needs the connection. A draft or same-chat review remains an editorial result.

1. Ask for the final UTF-8 Markdown article, its slug, and a credited PNG, JPEG or WebP hero. Use a supplied or known license. Do not infer credit or permission. The article frontmatter must include title, description, author, publication date and canonical URL. Use a lowercase slug that matches its frontmatter. Supply only the final article and hero to the tool.
2. Prefer the attached Markdown and hero with `start_delivery_with_files` when both are available and the tool is registered. For a client that already has textual Markdown and Base64 hero bytes, use `start_delivery`. Do not ask ordinary ChatGPT users to encode a picture manually when file tools are missing. Explain the capability gap.
3. For verified delivery of a rewrite, ask for the original verified job if the user has one. With their approval, pass its job ID and token as `review_baseline` on the start tool. If that baseline is unavailable, explain the result and ask for a comparable original or explicit approval to submit without a comparison. Use a unique idempotency key per submission and reuse it when recovering that same transport attempt. Keep the job token private. A running job still needs rendering, review or verification. Check `get_delivery` for the actual result before claiming completion.
4. If a job is blocked, use its gate findings to explain exactly what needs correction. Use `repair_delivery_with_files` for attachments, `repair_delivery` for inline input, or `repair_delivery_with_media_hero` for a generated hero approved for the corrected Markdown. Use the latest failed job's ID and token and a new idempotency key. An interrupted job can be retried through the same repair path. If its repair budget is exhausted, explain the unresolved findings.
5. Say that the package is verified only after the tool reports `verified`. Create a private short-lived browser link with `create_download_link` for the user's download. Do not include job credentials in editorial output, public links or the post itself. Renew the download link if it expires and the job is still available.
