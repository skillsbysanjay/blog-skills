import json

import httpx
from pydantic import HttpUrl
import pytest

from server.delivery_core import DeliveryError
from server.wordpress_taxonomy import (
    AppliedPost, ApplyReceipt, Assignment, WordPress, WordPressPlan, WordPressRollback,
    apply_plan, apply_rollback, main, preview_plan, preview_rollback,
)


SITE = HttpUrl("https://wordpress.example.org/blog/")
CHANGE = Assignment.model_validate({"post_id": 10, "additions": [
    {"taxonomy": "tags", "slug": "performance", "name": "Performance"},
    {"taxonomy": "categories", "slug": "engineering", "name": "Engineering"},
]})


@pytest.fixture
def mock_cms():
    assignments = {"tags": [2], "categories": [4]}
    terms = {"categories": [{"slug": "engineering", "id": 8, "name": "Engineering"}], "tags": []}
    writes = []

    def wordpress(request):
        assert request.url.host == "wordpress.example.org"
        endpoint = request.url.path.removeprefix("/blog/wp-json/wp/v2/")
        if request.method == "GET":
            if endpoint == "posts/10":
                return httpx.Response(200, json={"id": 10, **assignments})
            return httpx.Response(200, json=[item for item in terms[endpoint] if item["slug"] == request.url.params["slug"]])
        body = json.loads(request.content)
        writes.append((endpoint, body))
        if endpoint == "tags":
            created = {**body, "id": 9}
            terms["tags"].append(created)
            return httpx.Response(201, json=created)
        assert endpoint == "posts/10"
        assignments.update(body)
        return httpx.Response(200, json={"id": 10, **assignments})

    with httpx.Client(transport=httpx.MockTransport(wordpress)) as client:
        yield WordPress(client, SITE), assignments, writes


def test_wordpress_preview_and_apply_preserve_existing_terms_and_replay_safely(mock_cms):
    cms, live, writes = mock_cms
    preview = preview_plan(cms, [CHANGE])
    assert preview["status"] == "approval_required" and not writes
    changed = WordPressPlan.model_validate(preview["plan"])
    assert changed.posts[0].additions[1].existing_id == 8
    with pytest.raises(DeliveryError, match="approval digest"):
        apply_plan(cms, changed, "a" * 64)
    assert not writes
    applied = apply_plan(cms, changed, preview["approval_sha256"])
    assert applied["status"] == "complete"
    assert applied["posts"][0]["previous_assignments"] == {"tags": [2], "categories": [4]}
    assert live == {"tags": [2, 9], "categories": [4, 8]}
    assert writes == [
        ("tags", {"name": "Performance", "slug": "performance"}),
        ("posts/10", {"tags": [2, 9], "categories": [4, 8]}),
    ]
    repeat = apply_plan(cms, changed, preview["approval_sha256"])
    assert repeat["posts"][0]["status"] == "already_applied" and len(writes) == 2


def test_wordpress_stops_before_writing_if_assignments_changed(mock_cms):
    cms, live, writes = mock_cms
    preview = preview_plan(cms, [CHANGE])
    live["tags"] = [2, 7]
    result = apply_plan(cms, WordPressPlan.model_validate(preview["plan"]), preview["approval_sha256"])
    assert result["status"] == "stopped" and "changed after approval" in result["message"]
    assert not writes and live["tags"] == [2, 7]


def test_wordpress_refuses_to_follow_redirects_to_other_hosts():
    def wordpress(request):
        assert request.url.host == "wordpress.example.org"
        return httpx.Response(302, headers={"Location": "https://other.example.org/redirect"})

    with httpx.Client(transport=httpx.MockTransport(wordpress), follow_redirects=True) as client:
        with pytest.raises(DeliveryError, match="HTTP 302"):
            preview_plan(WordPress(client, SITE), [CHANGE])


def apply_test_change(cms):
    preview = preview_plan(cms, [CHANGE])
    result = apply_plan(cms, WordPressPlan.model_validate(preview["plan"]), preview["approval_sha256"])
    return ApplyReceipt.model_validate(result)


def test_wordpress_cli_rolls_back_verified_assignments_and_safely_replays(mock_cms, monkeypatch, tmp_path, capsys):
    cms, live, writes = mock_cms
    receipt = apply_test_change(cms)
    receipt_file = tmp_path / "apply.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")
    monkeypatch.setenv("BLOG_WORDPRESS_USER", "fixture-editor")
    monkeypatch.setenv("BLOG_WORDPRESS_APP_PASSWORD", "fixture-password")
    monkeypatch.setattr("server.wordpress_taxonomy.WordPress", lambda *_: cms)

    def run(*args):
        monkeypatch.setattr("sys.argv", ["wordpress_taxonomy", "--site", str(SITE), *args])
        main()
        return json.loads(capsys.readouterr().out)

    preview = run("--rollback-preview", str(receipt_file))
    assert preview["status"] == "approval_required"
    assert preview["plan"]["original_approval_sha256"] == receipt.approval_sha256
    assert len(writes) == 2
    plan_file = tmp_path / "restore.json"
    plan_file.write_text(json.dumps(preview["plan"]), encoding="utf-8")
    args = ("--rollback", str(plan_file))
    with pytest.raises(SystemExit, match="2"):
        run(*args, "--approve", "0" * 64)
    capsys.readouterr()
    assert len(writes) == 2

    args = (*args, "--approve", preview["approval_sha256"])
    assert run(*args)["posts"] == [{"post_id": 10, "status": "restored"}]
    assert live == {"tags": [2], "categories": [4]}
    assert writes[2:] == [("posts/10", {"tags": [2], "categories": [4]})]
    assert cms.term(CHANGE.additions[0]) == 9
    assert run(*args)["posts"] == [{"post_id": 10, "status": "already_restored"}]
    assert run("--rollback-preview", str(receipt_file)) == {
        "status": "nothing_to_restore", "excluded": [{"post_id": 10, "reason": "already_restored"}],
    }
    assert len(writes) == 3


def test_wordpress_rollback_rejects_drift_and_preserves_assignments(mock_cms):
    cms, live, writes = mock_cms
    receipt = apply_test_change(cms)
    preview = preview_rollback(cms, receipt)
    plan = WordPressRollback.model_validate(preview["plan"])
    live["tags"].append(21)
    with pytest.raises(DeliveryError, match="since the apply receipt"):
        preview_rollback(cms, receipt)
    result = apply_rollback(cms, plan, preview["approval_sha256"])
    assert result["status"] == "stopped" and not result["posts"]
    assert live["tags"] == [2, 9, 21] and len(writes) == 2


def test_wordpress_only_plans_rollback_for_verified_additions(mock_cms):
    cms, _, writes = mock_cms
    receipt = apply_test_change(cms)
    original = receipt.posts[0]
    receipt.posts = [original.model_copy(update={"status": "write_attempted"}),
                     AppliedPost(post_id=11, status="already_applied", previous_assignments=original.previous_assignments)]
    assert preview_rollback(cms, receipt) == {"status": "nothing_to_restore", "excluded": [
        {"post_id": 10, "reason": "write_attempted"}, {"post_id": 11, "reason": "already_applied"},
    ]}
    receipt.posts = []
    assert preview_rollback(cms, receipt) == {"status": "nothing_to_restore", "excluded": []}
    receipt.posts = [original.model_copy(update={"expected_assignments": original.previous_assignments})]
    with pytest.raises(DeliveryError, match="additive change"):
        preview_rollback(cms, receipt)
    with pytest.raises(DeliveryError, match="different WordPress site"):
        preview_rollback(cms, receipt.model_copy(update={"site": HttpUrl("https://different.example.org")}))
    assert len(writes) == 2


def test_wordpress_rollback_recovers_a_lost_write_response(mock_cms, monkeypatch):
    cms, live, writes = mock_cms
    receipt = apply_test_change(cms)
    preview = preview_rollback(cms, receipt)
    plan = WordPressRollback.model_validate(preview["plan"])
    set_terms = cms.set_terms

    def write_with_lost_response(post_id, payload):
        set_terms(post_id, payload)
        raise DeliveryError("The response was lost.")

    monkeypatch.setattr(cms, "set_terms", write_with_lost_response)
    result = apply_rollback(cms, plan, preview["approval_sha256"])
    assert result["status"] == "stopped"
    assert result["posts"] == [{"post_id": 10, "status": "write_attempted"}]
    assert live == {"tags": [2], "categories": [4]}
    repeat = apply_rollback(cms, plan, preview["approval_sha256"])
    assert repeat["posts"] == [{"post_id": 10, "status": "already_restored"}]
    assert len(writes) == 3
