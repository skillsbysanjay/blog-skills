import json

import httpx
import pytest

from server.cms_taxonomy import (
    CMSApplyReceipt, CMSPlan, RollbackPlan, TagAssignment, apply, apply_tag_rollback, preview, preview_tag_rollback,
)
from server.delivery_core import DeliveryError
from server.sanity_taxonomy import Sanity, main


POST = "drafts.first-article"
ASSIGNMENT = TagAssignment(post_id=POST, additions=[{"slug": "performance", "name": "Performance"}])


@pytest.fixture
def adapter():
    mutations = []
    post = {"_id": POST, "_rev": "rev001", "tags": [
        {"_type": "reference", "_ref": "existing", "_key": "editor-key", "_weak": True},
    ]}
    terms = {}
    conflicts = []

    def sanity(request):
        assert request.url.host == "projectone.api.sanity.io"
        assert request.headers["Authorization"] == "Bearer fixture"
        if request.method == "GET":
            assert request.url.params["perspective"] == "raw"
            query = request.url.params["query"]
            assert POST not in query and "performance" not in query
            if json.loads(request.url.params["$kind"]) == "post":
                assert json.loads(request.url.params["$id"]) == POST
                return httpx.Response(200, json={"result": post})
            return httpx.Response(200, json={"result": list(terms.values())})
        mutation, = json.loads(request.content)["mutations"]
        assert request.url.params["visibility"] == "sync"
        assert request.url.params["returnIds"] == "true"
        mutations.append(mutation)
        if "createIfNotExists" in mutation:
            term = mutation["createIfNotExists"]
            assert term["_type"] == "tag" and term["slug"]["current"] == "performance"
            terms[term["_id"]] = {"_id": term["_id"], "label": term["title"]}
            touched_id = term["_id"]
        else:
            patch = mutation["patch"]
            assert patch["id"] == POST
            if conflicts:
                post["_rev"] = conflicts.pop()
            if patch["ifRevisionID"] != post["_rev"]:
                return httpx.Response(409)
            if "insert" in patch:
                assert patch["insert"]["after"] == "tags[-1]"
                post["tags"] += patch["insert"]["items"]
                post["_rev"] = "rev002"
            else:
                unset, = patch["unset"]
                assert unset.startswith("tags[") and unset.endswith(":]")
                del post["tags"][int(unset.removeprefix("tags[").removesuffix(":]")):]
                post["_rev"] = "rev003"
            touched_id = patch["id"]
        return httpx.Response(200, json={"results": [{"id": touched_id}]})

    with httpx.Client(transport=httpx.MockTransport(sanity)) as client:
        yield Sanity(client, "projectone", "production", "fixture", post_type="post", tag_type="tag", relation="tags"), post, mutations, conflicts


def test_sanity_creates_a_stable_tag_and_appends_using_compare_and_set(adapter):
    cms, post, mutations, _ = adapter
    prepared = preview(cms, [ASSIGNMENT])
    assert mutations == []
    plan = CMSPlan.model_validate(prepared["plan"])
    result = apply(cms, plan, prepared["approval_sha256"])
    assert result["status"] == "complete"
    replay = apply(cms, plan, prepared["approval_sha256"])
    assert replay["posts"][0]["status"] == "already_applied"
    assert len(mutations) == 2
    assert post["tags"][0] == {"_type": "reference", "_ref": "existing", "_key": "editor-key", "_weak": True}
    assert post["tags"][1]["_ref"] == result["created_tags"][0]["id"]


def test_sanity_reports_concurrent_revision_conflict_without_retrying_mutation():
    calls = []

    def sanity(request):
        if request.method == "POST":
            calls.append(json.loads(request.content)["mutations"])
            return httpx.Response(409, json={"error": {"description": "revision conflict"}})
        if json.loads(request.url.params["$kind"]) == "post":
            return httpx.Response(200, json={"result": {"_id": POST, "tags": [], "_rev": "rev001"}})
        return httpx.Response(200, json={"result": [{"_id": "performance-tag", "label": "Performance"}]})

    with httpx.Client(transport=httpx.MockTransport(sanity)) as client:
        cms = Sanity(client, "projectone", "production", "fixture", post_type="post", tag_type="tag", relation="tags")
        reviewed = preview(cms, [ASSIGNMENT])
        result = apply(cms, CMSPlan.model_validate(reviewed["plan"]), reviewed["approval_sha256"])
    assert result["status"] == "stopped" and "409" in result["message"]
    assert result["posts"][0]["status"] == "write_attempted" and len(calls) == 1


def apply_fixture(cms):
    prepared = preview(cms, [ASSIGNMENT])
    result = apply(cms, CMSPlan.model_validate(prepared["plan"]), prepared["approval_sha256"])
    assert result["status"] == "complete"
    return CMSApplyReceipt.model_validate(result)


def test_sanity_cli_restores_the_exact_draft_array_with_a_revision_bound_unset(adapter, tmp_path, monkeypatch, capsys):
    cms, post, mutations, _ = adapter
    original = list(post["tags"])
    receipt = apply_fixture(cms)
    receipt_file = tmp_path / "apply.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr("server.sanity_taxonomy.Sanity", lambda *args, **kwargs: cms)

    def cli(*args):
        monkeypatch.setattr("sys.argv", ["sanity_taxonomy", "--project-id", "projectone", "--dataset", "production", *args])
        main()
        return json.loads(capsys.readouterr().out)

    prepared = cli("--rollback-preview", str(receipt_file))
    assert prepared["plan"]["operation"] == "sanity_taxonomy_rollback"
    assert prepared["plan"]["posts"][0]["restore_tags"] == ["existing"]
    plan_file = tmp_path / "rollback.json"
    plan_file.write_text(json.dumps(prepared["plan"]), encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        cli("--rollback", str(plan_file), "--approve", "0" * 64)
    capsys.readouterr()
    assert len(mutations) == 2

    approved = ("--rollback", str(plan_file), "--approve", prepared["approval_sha256"])
    assert cli(*approved)["posts"] == [{"post_id": POST, "status": "restored"}]
    assert post["tags"] == original
    assert mutations[-1] == {"patch": {"id": POST, "ifRevisionID": "rev002", "unset": ["tags[1:]"]}}
    assert cms.lookup_tag(ASSIGNMENT.additions[0]) == receipt.posts[0].expected_tags[-1]
    assert cli(*approved)["posts"] == [{"post_id": POST, "status": "already_restored"}]
    assert len(mutations) == 3


def test_sanity_rollback_rejects_a_different_dataset_or_a_stale_revision(adapter):
    cms, post, mutations, _ = adapter
    receipt = apply_fixture(cms)
    wrong = receipt.binding.model_copy(update={"target": {**receipt.binding.target, "dataset": "staging"}})
    with pytest.raises(DeliveryError, match="target settings"):
        preview_tag_rollback(cms, receipt.model_copy(update={"binding": wrong}))
    prepared = preview_tag_rollback(cms, receipt)
    post["_rev"] = "new-editor-revision"
    plan = RollbackPlan.model_validate(prepared["plan"])
    result = apply_tag_rollback(cms, plan, prepared["approval_sha256"], cms.restore)
    assert result["status"] == "stopped" and result["posts"] == []
    assert len(mutations) == 2


def test_sanity_rollback_aborts_on_a_compare_and_set_conflict_at_write_time(adapter):
    cms, post, mutations, conflicts = adapter
    prepared = preview_tag_rollback(cms, apply_fixture(cms))
    plan = RollbackPlan.model_validate(prepared["plan"])
    conflicts.append("racing-edit")
    result = apply_tag_rollback(cms, plan, prepared["approval_sha256"], cms.restore)
    assert result["status"] == "stopped" and "409" in result["message"]
    assert result["posts"] == [{"post_id": POST, "status": "write_attempted"}]
    assert len(post["tags"]) == 2 and len(mutations) == 3
    assert apply_tag_rollback(cms, plan, prepared["approval_sha256"], cms.restore)["posts"] == []
    assert len(mutations) == 3


def test_sanity_can_restore_an_empty_tag_array_without_deleting_the_field(adapter):
    cms, post, mutations, _ = adapter
    post["tags"] = []
    prepared = preview_tag_rollback(cms, apply_fixture(cms))
    plan = RollbackPlan.model_validate(prepared["plan"])
    result = apply_tag_rollback(cms, plan, prepared["approval_sha256"], cms.restore)
    assert result["posts"] == [{"post_id": POST, "status": "restored"}]
    assert post["tags"] == [] and mutations[-1]["patch"]["unset"] == ["tags[0:]"]
