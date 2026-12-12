---
name: blog-taxonomy
description: Suggest tags and categories for an article or audit a blog's existing terms and assignments. Use for taxonomy suggestions, duplicate candidates, or tag coverage.
---

# Suggest or audit blog taxonomy

For suggestions, use the supplied article and taxonomy. Extract the central topics from its title, headings and recurring concepts. Propose a small set of terms a reader would use to navigate the site. Prefer the closest existing term where it describes the same concept. Distinguish existing terms from proposed additions and show supporting article sections. Prefer a category that fits the blog's current hierarchy.

For an audit, request the term inventory and post assignments. Use `inspect_blog_taxonomy` when connected. The inventory contains:

- `terms` with `kind` (`tag` or `category`), stable CMS `id`, `name` and `slug`.
- `posts` with `post_id` and known assignments under `terms`, each specifying `kind` and `id`. An empty list means the post was checked and had no assignments. An omitted list marks unchecked assignments.
- `complete_posts` to declare assignment coverage of the agreed site scope. `thin_below` is optional and defaults to three known posts.

Report observed usage counts, missing evidence, unknown term references and similar-name candidates. Treat thin and unused findings as candidates for editorial review. Use complete assignments before making site-wide claims. Compare intent and navigation before suggesting consolidation. Return a proposal the editor can review.

When the user asks for a WordPress synchronization proposal, return JSON assignments with a numeric `post_id` and `additions`. Each addition has `taxonomy` (`tags` or `categories`), `slug` and `name`. Confirm the intended site. The operator reads the current baseline and reviews the generated diff before approving any external write. Keep credentials outside the chat.

For Ghost, Shopify, Strapi or Sanity, use the provider-specific string `post_id` and omit `taxonomy` from each addition. Preserve tags already assigned to the post. Ask for the exact site or dataset and resolve the current revision with the operator preview.

## Acceptance sample

Two tags are named “Web Tools” and “WEB tools.” A single post is assigned the first tag twice and another post has unchecked assignments. Report one known post for the first tag, a duplicate-name candidate, and incomplete usage coverage. Keep changes as proposals.
