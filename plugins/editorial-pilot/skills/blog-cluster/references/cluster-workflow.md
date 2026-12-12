# Topic cluster plan and checkpoint

Use one pillar and one or more supporting groups. Give each article a stable ID, unique primary keyword or topic, title, template, and optional supporting keywords and contextual links. Include a word estimate only as a writing aid. A search-volume category is directional and should have provenance separate from the plan.

## Portable plan

```json
{
  "seed_keyword": "home composting",
  "pillar": {"id": "P", "title": "Home composting guide", "primary_keyword": "home composting",
             "template": "pillar-page"},
  "clusters": [
    {"name": "Setup", "intent": "informational", "posts": [
      {"id": "A1", "title": "Choosing a compost bin", "primary_keyword": "choose compost bin",
       "links_to": ["P"]}
    ]},
    {"name": "Maintenance", "intent": "informational", "posts": [
      {"id": "B1", "title": "How to fix wet compost", "primary_keyword": "fix wet compost",
       "links_to": ["P"]}
    ]}
  ]
}
```

The connected validator accepts the upstream nested plan format and ignores unused aggregate totals and display metadata. It computes the actual article order and link graph. The order begins with the pillar, then rotates through groups in their listed priority order. Posts within a group retain their listed order. The validator adds reciprocal links between the pillar and every supporting article and rejects duplicate topics, self-links and unknown post IDs. Treat the link graph as an editorial proposal.

## Checkpoint and links

Export the returned `checkpoint` as JSON after each draft. It contains a plan digest and ordered draft records with article IDs and Markdown digests. Keep the Markdown drafts separately. The checkpoint is user-owned progress, not server-side storage or evidence of publication. To identify a previous draft, pass the same bytes and ID. The tool returns the original record on a replay and rejects accidental replacement with different bytes.

If drafting fails or the batch is interrupted, call `pause_topic_cluster` with the plan, current checkpoint if present, and a `pause` containing the next unfinished `post_id` and a short `reason`. Save the returned checkpoint. An inspected paused checkpoint returns no next article, and draft recording rejects new articles from it. After the user reviews the reason and approves resuming, call `resume_topic_cluster` with the plan, paused checkpoint and recorded article ID. Save its output as the new checkpoint. It offers the same unfinished article and retains completed drafts. A plan revision can carry the pause forward when the same article remains next. Resolve the pause before changing which article is next.

If a session ends before a new checkpoint can be saved, reopen the last saved checkpoint and review the unfinished article before continuing. Checkpoint updates are portable files returned to the user.

Use a `public_url` only after the user has confirmed the article exists at that HTTPS URL. Completed draft files by themselves do not make URLs available. Provide already confirmed link destinations when writing the next article. The link review queue identifies earlier articles that may need a new link once a target becomes available. Verify whether a link already exists and propose a patch to the earlier article. Never silently edit a verified artifact.

For an approved plan revision, call `reconcile_topic_cluster` with `plan`, `revised_plan`, and the checkpoint for the original plan. It carries over the completed prefix with the same draft inputs and execution order. Changes to the seed, post brief or group intent can interrupt that prefix. Link edits are returned for editorial review, including removed links from retained drafts. Keep the original checkpoint and Markdown. Use the returned list to review and reuse saved drafts in the new order.

Record an attached UTF-8 file with `record_cluster_draft_file` to capture its exact bytes, including a BOM and line endings. To compare saved drafts, supply up to ten files through `inspect_topic_cluster_files` along with the plan, checkpoint, and `post_ids_by_file_id` mapping. For pasted Markdown, pass a post-ID-to-Markdown map in `saved_drafts` to `inspect_topic_cluster`. The report distinguishes matching and differing files, checkpoint entries without a supplied file, and supplied drafts outside the checkpoint. The comparison leaves the checkpoint and draft files intact.

To record an approved edit to a completed draft, call the same recording tool with the revised Markdown and the earlier digest in `expected_previous_sha256`. Use the checkpoint that currently records that digest. The tool returns the old and new digests and a checkpoint with the revised record. It keeps the confirmed URL unless you supply a newly confirmed URL. Keep both checkpoint versions and record the edited draft separately. A digest conflict means the supplied checkpoint and expected revision need reconciliation before recording.

When a supplied draft matches its checkpoint, the inspection tools compare its rendered links with the confirmed targets. Relative links use the source article's confirmed URL. A relative link without that base needs more evidence. The report lists checked edges in `link_checks`, and confirmed matches leave the review queue for that inspection. The check reads saved Markdown. Verify actual published links separately when needed.

Adapted from the upstream [cluster planning and execution skill](https://github.com/AgriciDaniel/claude-blog/blob/cb1e6b6006a902424e72820e25b5a5b37ab25825/skills/blog-cluster/SKILL.md), which incorporates Lutfiya Miller's semantic cluster engine contribution.
