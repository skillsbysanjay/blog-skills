"""Validate cluster imports and resume without redoing finished drafts."""

import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from server.cluster_plan import (
    BatchPause, Checkpoint, ClusterPlan, check_cluster_drafts, cluster_map, cluster_status, pause_batch,
    reconcile_checkpoint, record_draft, resume_batch,
)
from server.delivery_core import DeliveryError


@pytest.fixture
def plan():
    root = Path(__file__).resolve().parents[2]
    reference = root / "plugins/editorial-pilot/skills/blog-cluster/references/cluster-workflow.md"
    source = reference.read_text(encoding="utf-8").split("```json\n", 1)[1].split("```", 1)[0]
    data = json.loads(source)
    return ClusterPlan.model_validate({**data, "total_posts": 999, "generated_at": "unused"})


def test_import_resumes_in_order_with_only_confirmed_links(plan):
    initial = cluster_status(plan)
    assert [item["post_id"] for item in initial["order"]] == ["P", "A1", "B1"]
    assert initial["next_post"]["id"] == "P"

    first = record_draft(plan, None, "P", "# Pillar")
    checkpoint = Checkpoint.model_validate_json(json.dumps(first["checkpoint"]))
    assert first["known_links_for_next"] == []
    assert all(item["action"] == "await_confirmed_url" for item in first["link_review_queue"])

    registered = record_draft(plan, checkpoint, "P", "# Pillar", "https://example.com/compost/")
    assert registered["drafted"] == 1
    assert registered["known_links_for_next"] == [
        {"from": "A1", "to": "P", "target_url": "https://example.com/compost/"},
    ]
    second = record_draft(plan, Checkpoint.model_validate(registered["checkpoint"]), "A1", "# Choosing a bin")
    assert second["next_post"]["id"] == "B1"
    last = record_draft(plan, Checkpoint.model_validate(second["checkpoint"]), "B1", "# Wet compost")
    assert last["next_post"] is None and last["drafted"] == 3


def test_batch_pause_survives_export_and_resumes_at_same_article(plan):
    completed = record_draft(plan, None, "P", "# Pillar", "https://example.com/compost/")
    previous = Checkpoint.model_validate(completed["checkpoint"])
    pause = BatchPause(post_id="A1", reason="The draft did not pass editorial review.")
    paused = pause_batch(plan, previous, pause)
    restored = Checkpoint.model_validate_json(json.dumps(paused["checkpoint"]))
    assert paused["checkpoint"]["pause"] == pause.model_dump()
    assert restored.drafts == previous.drafts and previous.pause is None
    assert cluster_status(plan, restored)["next_post"] is None
    assert paused["known_links_for_next"] == []
    assert pause_batch(plan, restored, pause) == paused
    for article in ("A1", "B1"):
        with pytest.raises(DeliveryError, match="batch is paused"):
            record_draft(plan, restored, article, "# Another draft")
    with pytest.raises(DeliveryError, match="recorded in its pause"):
        resume_batch(plan, restored, "B1")
    assert resume_batch(plan, restored, "A1") == completed


def test_batch_pause_cannot_skip_an_article_or_be_discarded_by_reconciliation(plan):
    with pytest.raises(DeliveryError, match="next unfinished article"):
        pause_batch(plan, None, BatchPause(post_id="A1", reason="Failed review"))
    completed = record_draft(plan, None, "P", "# Pillar")
    paused = pause_batch(plan, Checkpoint.model_validate(completed["checkpoint"]),
                         BatchPause(post_id="A1", reason="Failed review"))
    checkpoint = Checkpoint.model_validate(paused["checkpoint"])
    link_revision = plan.model_copy(deep=True)
    link_revision.clusters[0].posts[0].links_to.append("B1")
    revised = reconcile_checkpoint(plan, link_revision, checkpoint)
    assert revised["next_post"] is None and revised["checkpoint"]["pause"] == paused["checkpoint"]["pause"]
    reordered = plan.model_copy(update={"clusters": list(reversed(plan.clusters))})
    with pytest.raises(DeliveryError, match="Resolve the recorded pause"):
        reconcile_checkpoint(plan, reordered, checkpoint)


def test_refuses_placeholder_wrong_order_changed_bytes_and_plan_changes(plan):
    with pytest.raises(DeliveryError, match="next article"):
        record_draft(plan, None, "A1", "# Wrong order")
    with pytest.raises(DeliveryError, match="placeholders"):
        record_draft(plan, None, "P", "# Pillar\n\n[INTERNAL-LINK: future]")
    first = record_draft(plan, None, "P", "# Pillar")
    checkpoint = Checkpoint.model_validate(first["checkpoint"])
    with pytest.raises(DeliveryError, match="different bytes"):
        record_draft(plan, checkpoint, "P", "# Changed")
    with pytest.raises(DeliveryError, match="different plan revision"):
        cluster_status(plan.model_copy(update={"seed_keyword": "New topic"}), checkpoint)


def test_checks_duplicate_terms_and_unknown_link_ids(plan):
    post = plan.clusters[0].posts[0]
    original = post.primary_keyword
    post.primary_keyword = "  HOME  COMPOSTING "
    with pytest.raises(DeliveryError, match="distinct primary"):
        cluster_status(plan)
    post.primary_keyword = original
    post.links_to = ["missing"]
    with pytest.raises(DeliveryError, match="distinct IDs"):
        cluster_status(plan)


def test_map_is_valid_xml_and_escapes_titles(plan):
    plan.pillar.title = "Coffee & <tea>"
    raw = cluster_map(plan)
    tree = ElementTree.fromstring(raw)
    assert tree.tag.endswith("svg")
    assert "Coffee &amp; &lt;tea&gt;" in raw
    assert "<tea>" not in raw


def test_reconcile_preserves_an_unchanged_prefix_and_resumes_at_the_changed_draft(plan):
    checkpoint = None
    for post_id in ("P", "A1", "B1"):
        checkpoint = Checkpoint.model_validate(record_draft(
            plan, checkpoint, post_id, f"# {post_id}", f"https://example.com/{post_id.lower()}",
        )["checkpoint"])
    revised = plan.model_copy(deep=True)
    revised.clusters[0].intent = "commercial investigation"
    result = reconcile_checkpoint(plan, revised, checkpoint)
    assert result["previous_plan_sha256"] == checkpoint.plan_sha256
    assert result["checkpoint"]["plan_sha256"] != checkpoint.plan_sha256
    assert result["checkpoint"]["drafts"] == [checkpoint.drafts[0].model_dump()]
    assert [(row["post_id"], row["reason"]) for row in result["saved_drafts_to_review"]] == [
        ("A1", "draft_inputs_changed"), ("B1", "earlier_draft_needs_review"),
    ]
    assert result["next_post"]["id"] == "A1" and result["next_post"]["group_intent"] == "commercial investigation"
    next_checkpoint = Checkpoint.model_validate(result["checkpoint"])
    next_result = record_draft(revised, next_checkpoint, "A1", "# Revised A1")
    assert next_result["next_post"]["id"] == "B1" and next_result["drafted"] == 2
    assert len(checkpoint.drafts) == 3


def test_reconcile_routes_moved_drafts_and_retired_links_to_review(plan):
    first = record_draft(plan, None, "P", "# Pillar", "https://example.com/p")
    second = record_draft(plan, Checkpoint.model_validate(first["checkpoint"]), "A1", "# Setup", "https://example.com/a1")
    last = record_draft(plan, Checkpoint.model_validate(second["checkpoint"]), "B1", "# Maintenance")
    checkpoint = Checkpoint.model_validate(last["checkpoint"])
    revised = plan.model_copy(update={"clusters": [plan.clusters[1]]})
    result = reconcile_checkpoint(plan, revised, checkpoint)
    assert result["drafted"] == 1 and result["next_post"]["id"] == "B1"
    assert [row["reason"] for row in result["saved_drafts_to_review"]] == [
        "removed_from_plan", "execution_order_changed",
    ]
    assert result["removed_links_to_review"] == [
        {"from": "P", "to": "A1", "target_url": "https://example.com/a1", "action": "review_removed_link"},
    ]
    with pytest.raises(DeliveryError, match="different plan revision"):
        reconcile_checkpoint(revised, plan, checkpoint)


def test_reconcile_keeps_existing_drafts_when_adding_link_only_revisions(plan):
    first = record_draft(plan, None, "P", "# Pillar")
    second = record_draft(plan, Checkpoint.model_validate(first["checkpoint"]), "A1", "# Setup")
    checkpoint = Checkpoint.model_validate(second["checkpoint"])
    revised = plan.model_copy(deep=True)
    revised.clusters[0].posts[0].links_to.append("B1")
    result = reconcile_checkpoint(plan, revised, checkpoint)
    assert result["drafted"] == 2 and result["next_post"]["id"] == "B1"
    assert result["checkpoint"]["drafts"] == second["checkpoint"]["drafts"]
    assert result["saved_drafts_to_review"] == []
    assert {"from": "A1", "to": "B1", "target_url": None, "action": "await_confirmed_url"} in result["link_review_queue"]


def test_saved_draft_check_distinguishes_partial_and_changed_evidence(plan):
    pillar = "\ufeff# Pillar\r\n"
    first = record_draft(plan, None, "P", pillar)
    second = record_draft(plan, Checkpoint.model_validate(first["checkpoint"]), "A1", "# Setup")
    checkpoint = Checkpoint.model_validate(second["checkpoint"])
    checked = check_cluster_drafts(plan, checkpoint, {"P": pillar, "B1": "# Unrecorded"})
    assert [(row["post_id"], row["status"]) for row in checked["draft_checks"]] == [
        ("P", "matches"), ("A1", "unobserved"), ("B1", "unrecorded"),
    ]
    changed = check_cluster_drafts(plan, checkpoint, {"P": pillar.replace("\r\n", "\n"), "A1": "# Setup"})
    assert [row["status"] for row in changed["draft_checks"]] == ["differs", "matches"]
    assert changed["checkpoint"] == second["checkpoint"] and changed["next_post"]["id"] == "B1"
    with pytest.raises(DeliveryError, match="post ID from the plan"):
        check_cluster_drafts(plan, checkpoint, {"unknown": "# Other"})


def test_approved_revision_updates_one_record_and_preserves_batch_progress(plan):
    old_draft = "# Pillar"
    first = record_draft(plan, None, "P", old_draft, "https://example.com/compost")
    second = record_draft(plan, Checkpoint.model_validate(first["checkpoint"]), "A1", "# Setup", "https://example.com/bin")
    saved = Checkpoint.model_validate(second["checkpoint"])
    previous = saved.drafts[0].markdown_sha256
    approved = "# Pillar\n\n[Choose a bin](https://example.com/bin)"
    result = record_draft(plan, saved, "P", approved, expected_previous_sha256=previous)
    revision = result["draft_revision"]
    revised = Checkpoint.model_validate(result["checkpoint"])
    assert revision == {"post_id": "P", "previous_sha256": previous,
                        "current_sha256": revised.drafts[0].markdown_sha256}
    assert revised.drafts[0].confirmed_url == "https://example.com/compost"
    assert revised.drafts[1:] == saved.drafts[1:] and result["next_post"]["id"] == "B1"
    assert record_draft(plan, saved, "P", approved, expected_previous_sha256=previous) == result
    assert saved.drafts[0].markdown_sha256 == previous
    with pytest.raises(DeliveryError, match="expected draft digest"):
        record_draft(plan, revised, "P", "# Stale competing edit", expected_previous_sha256=previous)
    with pytest.raises(DeliveryError, match="expected draft digest"):
        record_draft(plan, saved, "B1", "# Unrecorded article", expected_previous_sha256=previous)


def test_link_review_uses_only_matching_drafts_and_resolves_confirmed_relative_links(plan):
    pillar = """---
related: "[not a rendered link](/bin)"
---
# Pillar

[Choose a bin][bin]

[bin]: ../bin#sizes
"""
    setup = "# Setup\n\n```md\n[Not a rendered link](https://example.com/guide/)\n```"
    first = record_draft(plan, None, "P", pillar, "https://example.com/guide/")
    second = record_draft(plan, Checkpoint.model_validate(first["checkpoint"]), "A1", setup, "https://example.com/bin")
    checkpoint = Checkpoint.model_validate(second["checkpoint"])
    result = check_cluster_drafts(plan, checkpoint, {"P": pillar, "A1": setup})
    links = {(row["from"], row["to"]): row["status"] for row in result["link_checks"]}
    assert links == {("P", "A1"): "present", ("P", "B1"): "await_confirmed_url", ("A1", "P"): "missing"}
    assert all(row["status"] != "present" for row in result["link_review_queue"])
    assert result["checkpoint"] == second["checkpoint"]

    result = check_cluster_drafts(plan, checkpoint, {"P": pillar + "\nChanged."})
    links = {(row["from"], row["to"]): row["status"] for row in result["link_checks"]}
    assert links[("P", "A1")] == "draft_differs" and links[("A1", "P")] == "unobserved"

    no_url = checkpoint.model_copy(deep=True)
    no_url.drafts[0].confirmed_url = None
    result = check_cluster_drafts(plan, no_url, {"P": pillar})
    assert next(row for row in result["link_checks"] if row["to"] == "A1")["status"] == "source_url_needed"
