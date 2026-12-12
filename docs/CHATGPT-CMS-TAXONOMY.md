# CMS taxonomy synchronization

The WordPress command accepts numeric post IDs and separate tag or category assignments. Ghost, Shopify, Strapi and Sanity use the shared reviewed plan format below. All five adapters use exact target binding, reviewable additions and post-write checks.

## WordPress

The ChatGPT skill prepares additive suggestions. The operator CLI reads the intended site's current assignments, creates a reviewable plan and applies an explicitly approved plan. Use a WordPress Application Password over HTTPS with only the required post and taxonomy permissions. Set `BLOG_WORDPRESS_USER` and `BLOG_WORDPRESS_APP_PASSWORD` privately. [WordPress REST authentication](https://developer.wordpress.org/rest-api/using-the-rest-api/authentication/)

### Preview

Confirm the WordPress installation URL before any authenticated read. Save the skill's proposed assignments or enter them yourself:

```json
[
  {
    "post_id": 123,
    "additions": [
      {"taxonomy": "tags", "slug": "performance", "name": "Performance"},
      {"taxonomy": "categories", "slug": "engineering", "name": "Engineering"}
    ]
  }
]
```

```powershell
python -m server.wordpress_taxonomy --site https://example.com/blog/ --preview assignments.json
```

Review the exact site, affected post IDs, prior term lists, existing term IDs, and terms the CLI intends to create. Save the exact returned `plan` object and the approval digest separately. A missing `existing_id` means the term was absent at preview. [WordPress posts](https://developer.wordpress.org/rest-api/reference/posts/) [WordPress tags](https://developer.wordpress.org/rest-api/reference/tags/) [WordPress categories](https://developer.wordpress.org/rest-api/reference/categories/)

### Apply and verify

After explicit approval of the reviewed site and changes:

```powershell
python -m server.wordpress_taxonomy --site https://example.com/blog/ --apply approved-plan.json --approve EXACT_APPROVAL_SHA256
```

The CLI rechecks assignments and terms, sends only changed taxonomy arrays with existing assignments included, and verifies every changed post. A repeated plan recognizes already-applied assignments. Save the original apply output as `apply-receipt.json`, including a `stopped` result if the CLI reported one. The output records the site, approval digest and prior and expected assignments.

### Restore assignments

Use your own saved apply receipt. The CLI can build a rollback plan from posts marked `verified` in either a completed or a stopped apply. It lists already-applied, unverified and already-restored posts as exclusions. Review unverified attempts against the live site before deciding how to repair them. Receipts from releases before 0.24.0 lack the site and approval fields required for this command.

```powershell
python -m server.wordpress_taxonomy --site https://example.com/blog/ --rollback-preview apply-receipt.json
```

Review the site, post IDs and both sets of assignments. Save the exact returned `plan` object as `rollback-plan.json`. Use the rollback preview's approval digest after explicit approval of the restoration.

```powershell
python -m server.wordpress_taxonomy --site https://example.com/blog/ --rollback rollback-plan.json --approve ROLLBACK_APPROVAL_SHA256
```

The command checks all affected posts before making any change. It checks each post again before writing, then reads back its restored assignments. It stops if it sees assignments outside either reviewed state. A retry recognizes posts already restored. Treat a `write_attempted` result as uncertain until you check the current assignments. The operation only restores assignments. Created terms remain available for other posts. Run both apply and rollback during a period without competing edits to those posts, since the WordPress REST update cannot compare and set assignments atomically. [WordPress post updates](https://developer.wordpress.org/rest-api/reference/posts/#update-a-post)

## Ghost, Shopify, Strapi and Sanity

Create an assignment file with the provider's post ID and additions. Shopify tag names use letters, numbers and hyphens.

```json
[
  {"post_id": "PROVIDER_POST_ID", "additions": [{"slug": "performance", "name": "Performance"}]}
]
```

| Provider | Local preview command and access |
|---|---|
| Ghost | `python -m server.ghost_taxonomy --site https://admin.example.com --preview assignments.json`. Configure `BLOG_GHOST_ADMIN_KEY`. Ghost preserves the primary tag and uses `updated_at` for collision detection. [Updating Ghost posts](https://docs.ghost.org/admin-api/posts/updating-a-post) |
| Shopify | `python -m server.shopify_taxonomy --site https://store-name.myshopify.com --preview assignments.json`. Configure `BLOG_SHOPIFY_ADMIN_TOKEN` with article access. Use an Article GID such as `gid://shopify/Article/123`. The mutation only appends tags. [Shopify tagsAdd](https://shopify.dev/docs/api/admin-graphql/latest/mutations/tagsAdd) |
| Strapi 5 | `python -m server.strapi_taxonomy --site https://cms.example.com --posts articles --tags tags --preview assignments.json`. Configure `BLOG_STRAPI_API_TOKEN`. Pass the collection IDs, relation field, and relevant locale and tag field options for the project's schema. It connects relations in the draft version. [Strapi relations](https://docs.strapi.io/cms/api/rest/relations) |
| Sanity | `python -m server.sanity_taxonomy --project-id PROJECT_ID --dataset DATASET --preview assignments.json`. Configure `BLOG_SANITY_API_TOKEN` and the project's document types, reference-array field, tag title and slug fields. Use an exact document ID, including `drafts.` when editing a draft. The patch preserves existing array items and requires the reviewed document revision. [Sanity mutations](https://www.sanity.io/docs/http-reference/mutation) |

Review the preview and save its `plan` object. With authorization, repeat the same provider command and target options using `--apply approved-plan.json --approve EXACT_APPROVAL_SHA256`. Keep the resulting before and expected assignments for recovery. The adapters are fixture-tested. Live authorized runs remain pending.

### Restore Ghost tags

Save the original Ghost apply output as `apply-receipt.json`. The rollback preview uses verified posts and reads their current ordered tags and `updated_at` value. Receipts from 0.25.0 onward include the exact Ghost target, original apply approval digest and verified revision. A post with a newer revision requires manual review even if its tags still match. The preview lists uncertain and already-restored posts separately. [Ghost post updates](https://docs.ghost.org/admin-api/posts/updating-a-post)

```powershell
python -m server.ghost_taxonomy --site https://admin.example.com --rollback-preview apply-receipt.json
```

Review the site, API version, post IDs and ordered tag lists. Save the returned `plan` object as `rollback-plan.json` and use the new digest after approving the restoration. Supply the same `--api-version` option if the original apply used a version override.

```powershell
python -m server.ghost_taxonomy --site https://admin.example.com --rollback rollback-plan.json --approve ROLLBACK_APPROVAL_SHA256
```

The command checks all planned posts before writing. Each update uses Ghost's revision check and restores the original tag order, including the primary tag. It verifies the result and recognizes already-restored posts on retry. Tag records created during apply remain available. Review any reported `write_attempted` result against the current post before further changes.

### Restore Shopify article tags

Save the original apply output as `apply-receipt.json`. Use a receipt from 0.25.0 or later with a verified `updatedAt` timestamp, and use the same store and API version. The preview stops if the revision or assignments have changed since verification. It lists unverified and already-restored articles separately. [Shopify Article fields](https://shopify.dev/docs/api/admin-graphql/latest/objects/Article)

```powershell
python -m server.shopify_taxonomy --site https://store-name.myshopify.com --rollback-preview apply-receipt.json
```

Review the original and current tag sets and save the returned `plan` object as `rollback-plan.json`. Use the new digest after approving the plan.

```powershell
python -m server.shopify_taxonomy --site https://store-name.myshopify.com --rollback rollback-plan.json --approve ROLLBACK_APPROVAL_SHA256
```

The adapter compares tag names without regard to case. It rechecks the article, sends only tags added by the recorded apply, and reads back the resulting tag set. The `tagsRemove` mutation accepts only the article ID and tags, so the revision check and removal are separate operations. Run the command during a period without competing edits to those articles. If verification stops after a write attempt, check the article before making further changes. [Shopify tagsRemove](https://shopify.dev/docs/api/admin-graphql/latest/mutations/tagsRemove)

### Restore Strapi draft relations

Use the original apply receipt and the same site, collection IDs, relation field and locale options. A receipt needs a verified revision. For a localized post whose original command omitted `--locale`, the receipt must also record the resolved locale. Version 0.27.0 captures it during apply. If an older receipt lacks that locale, review the specific draft manually. [Strapi locale parameter](https://docs.strapi.io/cms/api/rest/locale)

```powershell
python -m server.strapi_taxonomy --site https://cms.example.com --posts articles --tags topics --relation topics --locale fr --tag-locale fr --rollback-preview apply-receipt.json
```

Review the exact target and relations, then save the returned `plan` object as `rollback-plan.json`. With explicit approval, pass the new digest.

```powershell
python -m server.strapi_taxonomy --site https://cms.example.com --posts articles --tags topics --relation topics --locale fr --tag-locale fr --rollback rollback-plan.json --approve ROLLBACK_APPROVAL_SHA256
```

The adapter rechecks the draft's revision, locale and tag order before sending a partial `disconnect` for the recorded additions. The write targets the draft, and the tag documents remain available. Strapi's REST relation update separates the read from the write. Run the operation during a period without competing edits and check any reported `write_attempted` result before retrying. [Strapi relations](https://docs.strapi.io/cms/api/rest/relations#disconnect) [Strapi draft updates](https://docs.strapi.io/cms/api/rest/status#update-a-draft-without-publishing-it)

### Restore Sanity tag references

Keep the original apply receipt with its verified revision. Use the original project, dataset and schema options. The preview checks the exact document ID, so a receipt for a `drafts.` document targets that draft. Review the ordered arrays and save the returned `plan` object as `rollback-plan.json`.

```powershell
python -m server.sanity_taxonomy --project-id PROJECT_ID --dataset DATASET --rollback-preview apply-receipt.json
```

After explicit approval, apply the reviewed plan with the new digest.

```powershell
python -m server.sanity_taxonomy --project-id PROJECT_ID --dataset DATASET --rollback rollback-plan.json --approve ROLLBACK_APPROVAL_SHA256
```

The patch removes only the verified appended references using Sanity's revision precondition. It preserves the original array entries, order and metadata. Created tag documents remain available, and a previously absent tag field can remain as an empty array. Repeat runs recognize a restored array. Review any write marked `write_attempted` before making further changes. [Sanity patches](https://www.sanity.io/docs/content-lake/http-patches#unset) [Sanity mutation API](https://www.sanity.io/docs/http-reference/mutation)
