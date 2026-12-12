import json

import httpx
from pydantic import HttpUrl, ValidationError
import pytest

from server.cms_taxonomy import (
    CMSApplyReceipt, CMSPlan, RollbackPlan, TagAssignment, apply, apply_tag_rollback, preview, preview_tag_rollback,
)
from server.delivery_core import DeliveryError
from server.shopify_taxonomy import Shopify, main


ID = "gid://shopify/Article/123"
TOKEN = "fixture-admin-token"
SITE = HttpUrl("https://store-name.myshopify.com")
ASSIGNMENT = TagAssignment(post_id=ID, additions=[
    {"slug": "growth", "name": "growth"}, {"slug": "search", "name": "Search"},
])


@pytest.fixture
def adapter():
    state = {"tags": ["Growth", "Archive"], "updatedAt": "2026-12-01T12:00:00Z"}
    mutations = []
    concurrent_tags = []

    def shopify(request):
        assert str(request.url) == "https://store-name.myshopify.com/admin/api/2026-10/graphql.json"
        assert request.headers["X-Shopify-Access-Token"] == TOKEN
        body = json.loads(request.content)
        assert body["variables"]["id"] == ID
        if "mutation" not in body["query"]:
            return httpx.Response(200, json={"data": {"article": {"id": ID, **state}}})
        assert "Search" not in body["query"]
        tags = body["variables"]["tags"]
        if "tagsAdd" in body["query"]:
            operation = "tagsAdd"
            state["tags"].extend(tag.upper() for tag in tags)
        else:
            assert "tagsRemove" in body["query"] and "articleUpdate" not in body["query"]
            operation = "tagsRemove"
            state["tags"].extend(concurrent_tags)
            state["tags"] = [tag for tag in state["tags"] if tag not in tags]
        mutations.append((operation, body["variables"]))
        state["updatedAt"] = "2026-12-01T12:01:00Z"
        return httpx.Response(200, json={"data": {operation: {"node": {"id": ID}, "userErrors": []}}})

    with httpx.Client(transport=httpx.MockTransport(shopify)) as client:
        yield Shopify(client, SITE, TOKEN), state, mutations, concurrent_tags


def test_shopify_appends_only_new_case_insensitive_tags_with_variables(adapter):
    cms, _, mutations, _ = adapter
    reviewed = preview(cms, [ASSIGNMENT])
    assert mutations == []
    result = apply(cms, CMSPlan.model_validate(reviewed["plan"]), reviewed["approval_sha256"])
    assert result["status"] == "complete" and result["posts"][0]["status"] == "verified"
    again = apply(cms, CMSPlan.model_validate(reviewed["plan"]), reviewed["approval_sha256"])
    assert again["posts"][0]["status"] == "already_applied"
    assert mutations == [("tagsAdd", {"id": ID, "tags": ["Search"]})]


def test_shopify_rejects_nonshop_hosts_before_using_the_token():
    with httpx.Client() as client, pytest.raises(ValueError, match="primary Shopify domain"):
        Shopify(client, HttpUrl("https://example.com"), TOKEN)


def apply_fixture(cms):
    reviewed = preview(cms, [ASSIGNMENT])
    applied = apply(cms, CMSPlan.model_validate(reviewed["plan"]), reviewed["approval_sha256"])
    return CMSApplyReceipt.model_validate(applied)


def test_shopify_cli_restores_by_removing_only_recorded_additions(adapter, monkeypatch, tmp_path, capsys):
    cms, state, mutations, _ = adapter
    receipt = apply_fixture(cms)
    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr("server.shopify_taxonomy.Shopify", lambda *_: cms)

    def cli(*args):
        monkeypatch.setattr("sys.argv", ["shopify_taxonomy", "--site", str(SITE), *args])
        main()
        return json.loads(capsys.readouterr().out)

    reviewed = cli("--rollback-preview", str(receipt_file))
    assert reviewed["plan"]["operation"] == "shopify_taxonomy_rollback"
    assert reviewed["plan"]["posts"][0]["restore_tags"] == ["Archive", "Growth"]
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(reviewed["plan"]), encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        cli("--rollback", str(plan_file), "--approve", "0" * 64)
    capsys.readouterr()
    assert len(mutations) == 1
    args = ("--rollback", str(plan_file), "--approve", reviewed["approval_sha256"])
    assert cli(*args)["posts"] == [{"post_id": ID, "status": "restored"}]
    assert state["tags"] == ["Growth", "Archive"]
    assert mutations[-1] == ("tagsRemove", {"id": ID, "tags": ["SEARCH"]})
    assert cli(*args)["posts"] == [{"post_id": ID, "status": "already_restored"}]
    assert len(mutations) == 2


def test_shopify_rollback_stops_on_revision_drift(adapter):
    cms, state, mutations, _ = adapter
    receipt = apply_fixture(cms)
    reviewed = preview_tag_rollback(cms, receipt)
    plan = RollbackPlan.model_validate(reviewed["plan"])
    state["updatedAt"] = "2026-12-01T12:02:00Z"
    with pytest.raises(DeliveryError, match="changed since the verified apply"):
        preview_tag_rollback(cms, receipt)
    result = apply_tag_rollback(cms, plan, reviewed["approval_sha256"], cms.restore)
    assert result["status"] == "stopped" and result["posts"] == []
    assert len(mutations) == 1


def test_shopify_removal_preserves_an_unrelated_tag_added_during_the_mutation(adapter):
    cms, state, mutations, concurrent_tags = adapter
    reviewed = preview_tag_rollback(cms, apply_fixture(cms))
    plan = RollbackPlan.model_validate(reviewed["plan"])
    concurrent_tags.append("Unrelated")
    result = apply_tag_rollback(cms, plan, reviewed["approval_sha256"], cms.restore)
    assert result["status"] == "stopped" and "Verification disagreed" in result["message"]
    assert result["posts"] == [{"post_id": ID, "status": "write_attempted"}]
    assert state["tags"] == ["Growth", "Archive", "Unrelated"]
    assert mutations[-1] == ("tagsRemove", {"id": ID, "tags": ["SEARCH"]})


def test_shopify_rollback_requires_a_verified_revision_and_the_original_target(adapter):
    cms, _, mutations, _ = adapter
    receipt = apply_fixture(cms)
    wrong_target = receipt.binding.model_copy(update={"target": {"api_version": "2026-07"}})
    with pytest.raises(DeliveryError, match="recorded CMS provider"):
        preview_tag_rollback(cms, receipt.model_copy(update={"binding": wrong_target}))

    reviewed = preview_tag_rollback(cms, receipt)
    reviewed["plan"]["posts"][0]["restore_tags"].append("New selection")
    with pytest.raises(ValidationError, match="verified additive changes"):
        RollbackPlan.model_validate(reviewed["plan"])
    receipt.posts[0].verified_revision = None
    with pytest.raises(DeliveryError, match="lacks a verified additive change"):
        preview_tag_rollback(cms, receipt)
    assert len(mutations) == 1
