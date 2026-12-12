---
name: blog-export
description: Prepare an approved article as a platform draft file or offline CMS draft payload for Markdown, Next.js, Astro, Hugo, Jekyll, Eleventy, Gatsby, WordPress, Ghost, or static HTML.
---

# Export an article for a platform

Use [platform format and review notes](references/platform-drafts.md). Ask for the article and target platform when needed. Use the latest approved revision and record its supplied metadata. Confirm which layout, schema, or frontmatter conventions apply when the user shares an example.

When the user requests a downloadable file from an attached Markdown draft, use `export_blog_platform_draft_file` when available. Pass the selected attachment, the target platform and the approved metadata. Supply the expected source SHA-256 if the user gave one. For a draft supplied in the conversation, use `export_blog_platform_draft` with the body separate from frontmatter.

Use the returned job ID and token with `create_download_link` and share the private ZIP link and the draft filename. The ZIP contains editorial metadata and review notes. For an attached draft it also records the source hash and preserves any original YAML header as a separate review file. Reuse the same idempotency key when retrying the same approved request.

For a preview or copyable result, use `format_blog_platform_draft` when available and return its content and filename. Use the editorial metadata to flag project-specific mappings. With only the reference available, prepare a copyable draft and label the selected format.

Keep approved links, evidence, dates, and contributor credits. Leave unknown URLs and fields pending. Keep any project-dependent template code for inspection. If platform constraints would lose an important part of the approved article, preserve the original and explain how to review the exported draft.

The user receives a local draft file or payload. Browse or connect to a live CMS only when doing a separate, authorized integration workflow.
