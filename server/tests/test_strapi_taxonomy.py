import json

import httpx
from pydantic import HttpUrl
import pytest

from server.cms_taxonomy import (
    CMSApplyReceipt, CMSPlan, RollbackPlan, TagAssignment, apply, apply_tag_rollback, preview, preview_tag_rollback,
)
from server.delivery_core import DeliveryError
from server.strapi_taxonomy import Strapi, main


POST = "a" * 24
PRIOR = "b" * 24
ADDED = "c" * 24
SITE = HttpUrl("https://strapi.example.org")
ASSIGNMENT = TagAssignment(post_id=POST, additions=[{"slug": "research", "name": "Research"}])


def test_strapi_preview_and_connect_are_draft_only_and_keep_the_current_relations():
    writes = []
    tags = []
    post = {"locale": "en", "documentId": POST, "publishedAt": None,
            "updatedAt": "2026-12-01T11:12:00Z", "topics": [{"documentId": PRIOR}]}

    def strapi(request):
        assert request.headers["Authorization"] == "Bearer fixture"
        assert request.url.params["status"] == "draft"
        path = request.url.path
        if request.method == "GET":
            if path == "/api/topics":
                assert request.url.params["filters[code][$eq]"] == "research"
                return httpx.Response(200, json={"data": tags})
            assert request.url.params["locale"] == "en"
            return httpx.Response(200, json={"data": post})
        body = json.loads(request.content)
        writes.append((request.method, path, body))
        if path == "/api/topics":
            tags.append({"documentId": ADDED, **body["data"]})
            return httpx.Response(201, json={"data": tags[0]})
        assert request.url.params["locale"] == "en" and request.method == "PUT"
        post["topics"] += body["data"]["topics"]["connect"]
        return httpx.Response(200, json={"data": post})

    with httpx.Client(transport=httpx.MockTransport(strapi)) as client:
        cms = Strapi(client, SITE, "fixture", posts="articles", tags="topics", relation="topics",
                     name_field="label", slug_field="code", locale="en")
        plan = preview(cms, [ASSIGNMENT])
        assert writes == []
        result = apply(cms, CMSPlan.model_validate(plan["plan"]), plan["approval_sha256"])
        assert result["status"] == "complete"
        repeated = apply(cms, CMSPlan.model_validate(plan["plan"]), plan["approval_sha256"])
        assert repeated["posts"][0]["status"] == "already_applied"
    assert writes == [
        ("POST", "/api/topics", {"data": {"label": "Research", "code": "research"}}),
        ("PUT", f"/api/articles/{POST}", {"data": {"topics": {"connect": [{"documentId": ADDED}]}}}),
    ]
    assert post["topics"] == [{"documentId": PRIOR}, {"documentId": ADDED}]


@pytest.fixture
def localized_adapter():
    draft = {"locale": "fr", "documentId": POST, "publishedAt": None,
             "updatedAt": "2026-12-01T11:12:00Z", "topics": [{"documentId": PRIOR, "locale": "fr"}]}
    existing = {"documentId": ADDED, "locale": "fr", "label": "Research", "code": "research", "publishedAt": None}
    writes = []

    def strapi(request):
        assert request.url.params["status"] == "draft"
        if request.url.path == "/api/topics":
            assert request.method == "GET" and request.url.params["locale"] == "fr"
            return httpx.Response(200, json={"data": [existing]})
        assert request.url.path == f"/api/articles/{POST}"
        if request.method == "PUT":
            assert request.url.params["locale"] == "fr"
            relation = json.loads(request.content)["data"]["topics"]
            writes.append(relation)
            if "connect" in relation:
                draft["topics"].extend(relation["connect"])
            else:
                assert set(relation) == {"disconnect"}
                draft["topics"] = [tag for tag in draft["topics"] if tag not in relation["disconnect"]]
            draft["updatedAt"] = "2026-12-01T11:13:00Z"
        return httpx.Response(200, json={"data": draft})

    with httpx.Client(transport=httpx.MockTransport(strapi)) as client:
        cms = Strapi(client, SITE, "fixture", posts="articles", tags="topics", relation="topics",
                     name_field="label", slug_field="code", tag_locale="fr")
        yield cms, draft, writes


def apply_fixture(cms):
    proposed = preview(cms, [ASSIGNMENT])
    result = apply(cms, CMSPlan.model_validate(proposed["plan"]), proposed["approval_sha256"])
    assert result["status"] == "complete"
    return CMSApplyReceipt.model_validate(result)


def test_strapi_cli_restores_only_recorded_draft_relations_in_resolved_locale(localized_adapter, tmp_path, monkeypatch, capsys):
    cms, draft, writes = localized_adapter
    receipt = apply_fixture(cms)
    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr("server.strapi_taxonomy.Strapi", lambda *args, **kwargs: cms)

    def cli(*args):
        monkeypatch.setattr("sys.argv", ["strapi_taxonomy", "--site", str(SITE), "--posts", "articles", "--tags", "topics", *args])
        main()
        return json.loads(capsys.readouterr().out)

    preview_result = cli("--rollback-preview", str(receipt_file))
    assert preview_result["plan"]["posts"][0]["expected"]["resolved_locale"] == "fr"
    assert len(writes) == 1
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(preview_result["plan"]), encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        cli("--rollback", str(plan_file), "--approve", "0" * 64)
    capsys.readouterr()
    assert len(writes) == 1
    args = ("--rollback", str(plan_file), "--approve", preview_result["approval_sha256"])
    assert cli(*args)["posts"] == [{"post_id": POST, "status": "restored"}]
    assert cli(*args)["posts"] == [{"post_id": POST, "status": "already_restored"}]
    assert writes == [{"connect": [{"documentId": ADDED, "locale": "fr"}]},
                      {"disconnect": [{"documentId": ADDED, "locale": "fr"}]}]
    assert draft["topics"] == [{"documentId": PRIOR, "locale": "fr"}]


def test_strapi_rollback_rejects_a_changed_default_even_if_the_tags_and_timestamp_match(localized_adapter):
    cms, draft, writes = localized_adapter
    receipt = apply_fixture(cms)
    reviewed = preview_tag_rollback(cms, receipt)
    plan = RollbackPlan.model_validate(reviewed["plan"])
    draft["locale"] = "en"
    with pytest.raises(DeliveryError, match="changed locale"):
        preview_tag_rollback(cms, receipt)
    stopped = apply_tag_rollback(cms, plan, reviewed["approval_sha256"], cms.restore)
    assert stopped["status"] == "stopped" and "changed locale" in stopped["message"]
    assert len(writes) == 1


def test_strapi_rollback_requires_the_original_schema_and_draft_revision(localized_adapter):
    cms, draft, writes = localized_adapter
    receipt = apply_fixture(cms)
    target = receipt.binding.model_copy(update={"target": {**receipt.binding.target, "relation": "labels"}})
    with pytest.raises(DeliveryError, match="target settings"):
        preview_tag_rollback(cms, receipt.model_copy(update={"binding": target}))
    reviewed = preview_tag_rollback(cms, receipt)
    plan = RollbackPlan.model_validate(reviewed["plan"])
    draft["updatedAt"] = "2026-12-01T11:14:00Z"
    stopped = apply_tag_rollback(cms, plan, reviewed["approval_sha256"], cms.restore)
    assert stopped["status"] == "stopped" and "changed since the verified apply" in stopped["message"]
    assert len(writes) == 1


def test_strapi_rollback_refuses_a_post_without_confirmed_draft_status(localized_adapter):
    cms, draft, writes = localized_adapter
    receipt = apply_fixture(cms)
    reviewed = preview_tag_rollback(cms, receipt)
    contract = RollbackPlan.model_validate(reviewed["plan"])
    del draft["publishedAt"]
    result = apply_tag_rollback(cms, contract, reviewed["approval_sha256"], cms.restore)
    assert result["status"] == "stopped" and result["posts"] == []
    assert len(writes) == 1
