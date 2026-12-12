import json

import httpx
import jwt
from pydantic import HttpUrl
import pytest

from server.cms_taxonomy import (
    CMSApplyReceipt, CMSPlan, RollbackPlan, TagAssignment, apply, apply_tag_rollback,
    preview, preview_tag_rollback,
)
from server.delivery_core import DeliveryError
from server.ghost_taxonomy import Ghost, main


POST = "1" * 24
PRIMARY = "2" * 24
NEW = "3" * 24
KEY_ID = "4" * 24
SECRET = "5" * 64
SITE = HttpUrl("https://ghost.example.org")
ASSIGNMENT = TagAssignment(post_id=POST, additions=[{"slug": "performance", "name": "Performance"}])


@pytest.fixture
def adapter():
    post = {"id": POST, "updated_at": "2026-12-01T12:00:00Z", "tags": [{"id": PRIMARY}]}
    terms = []
    writes = []
    conflicts = []

    def server(request):
        assert request.url.host == "ghost.example.org"
        token = request.headers["Authorization"].removeprefix("Ghost ")
        assert jwt.get_unverified_header(token)["kid"] == KEY_ID
        assert jwt.decode(token, bytes.fromhex(SECRET), algorithms=["HS256"], audience="/admin/")
        assert request.headers["Accept-Version"] == "v6.0"
        path = request.url.path.removeprefix("/ghost/api/admin")
        if request.method == "GET":
            if path == f"/posts/{POST}/":
                assert request.url.params["include"] == "tags"
                assert request.url.params["fields"] == "id,updated_at"
            return httpx.Response(200, json={"tags": terms} if path == "/tags/" else {"posts": [post]})
        body = json.loads(request.content)
        writes.append((path, body))
        if path == "/tags/":
            terms.append({**body["tags"][0], "id": NEW})
            return httpx.Response(201, json={"tags": terms})
        patch = body["posts"][0]
        assert path == f"/posts/{POST}/" and request.method == "PUT"
        if conflicts:
            post["updated_at"] = conflicts.pop()
        if patch["updated_at"] != post["updated_at"]:
            return httpx.Response(409)
        post.update(tags=patch["tags"], updated_at="2026-12-01T12:01:00Z")
        return httpx.Response(200, json={"posts": [post]})

    with httpx.Client(transport=httpx.MockTransport(server)) as client:
        yield Ghost(client, SITE, f"{KEY_ID}:{SECRET}"), post, writes, conflicts


def test_ghost_preview_adds_public_tag_after_the_existing_primary_and_replays(adapter):
    ghost, post, writes, _ = adapter
    prepared = preview(ghost, [ASSIGNMENT])
    assert not writes
    plan = CMSPlan.model_validate(prepared["plan"])
    with pytest.raises(DeliveryError, match="approval digest"):
        apply(ghost, plan, "0" * 64)
    assert not writes
    done = apply(ghost, plan, prepared["approval_sha256"])
    assert done["status"] == "complete"
    assert done["posts"][0]["before"]["tags"] == [PRIMARY]
    assert post["tags"] == [{"id": PRIMARY}, {"id": NEW}]
    assert writes[1] == (f"/posts/{POST}/", {"posts": [{
        "updated_at": "2026-12-01T12:00:00Z", "tags": [{"id": PRIMARY}, {"id": NEW}],
    }]})
    repeat = apply(ghost, plan, prepared["approval_sha256"])
    assert repeat["posts"][0]["status"] == "already_applied" and len(writes) == 2


def test_ghost_detects_concurrent_edit_even_with_same_tag_list(adapter):
    ghost, post, writes, _ = adapter
    prepared = preview(ghost, [ASSIGNMENT])
    post["updated_at"] = "2026-12-01T12:02:00Z"
    stopped = apply(ghost, CMSPlan.model_validate(prepared["plan"]), prepared["approval_sha256"])
    assert stopped["status"] == "stopped" and "changed after approval" in stopped["message"]
    assert not writes


def apply_fixture(ghost):
    prepared = preview(ghost, [ASSIGNMENT])
    result = apply(ghost, CMSPlan.model_validate(prepared["plan"]), prepared["approval_sha256"])
    return CMSApplyReceipt.model_validate(result)


def test_ghost_cli_restores_original_order_and_replays_without_writing(adapter, monkeypatch, tmp_path, capsys):
    ghost, post, writes, _ = adapter
    secondary = "6" * 24
    post["tags"].append({"id": secondary})
    receipt = apply_fixture(ghost)
    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text(receipt.model_dump_json(), encoding="utf-8")
    monkeypatch.setenv("BLOG_GHOST_ADMIN_KEY", f"{KEY_ID}:{SECRET}")
    monkeypatch.setattr("server.ghost_taxonomy.Ghost", lambda *_: ghost)

    def cli(*args):
        monkeypatch.setattr("sys.argv", ["ghost_taxonomy", "--site", str(SITE), *args])
        main()
        return json.loads(capsys.readouterr().out)

    prepared = cli("--rollback-preview", str(receipt_file))
    assert prepared["plan"]["original_approval_sha256"] == receipt.approval_sha256
    assert prepared["plan"]["posts"][0]["restore_tags"] == [PRIMARY, secondary]
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(prepared["plan"]), encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        cli("--rollback", str(plan_file), "--approve", "0" * 64)
    capsys.readouterr()
    assert len(writes) == 2

    args = ("--rollback", str(plan_file), "--approve", prepared["approval_sha256"])
    assert cli(*args)["posts"] == [{"post_id": POST, "status": "restored"}]
    assert post["tags"] == [{"id": PRIMARY}, {"id": secondary}]
    assert writes[2] == (f"/posts/{POST}/", {"posts": [{
        "updated_at": receipt.posts[0].verified_revision, "tags": [{"id": PRIMARY}, {"id": secondary}],
    }]})
    assert ghost.lookup_tag(ASSIGNMENT.additions[0]) == NEW
    assert cli(*args)["posts"] == [{"post_id": POST, "status": "already_restored"}]
    assert cli("--rollback-preview", str(receipt_file)) == {
        "status": "nothing_to_restore", "excluded": [{"post_id": POST, "reason": "already_restored"}],
    }
    assert len(writes) == 3


def test_ghost_rollback_rejects_revision_drift_with_unchanged_tags(adapter):
    ghost, post, writes, _ = adapter
    receipt = apply_fixture(ghost)
    prepared = preview_tag_rollback(ghost, receipt)
    post["updated_at"] = "2026-12-01T12:03:00Z"
    with pytest.raises(DeliveryError, match="changed since the verified apply"):
        preview_tag_rollback(ghost, receipt)
    plan = RollbackPlan.model_validate(prepared["plan"])
    stopped = apply_tag_rollback(ghost, plan, prepared["approval_sha256"], ghost.write)
    assert stopped["status"] == "stopped" and not stopped["posts"]
    assert len(writes) == 2


def test_ghost_rollback_excludes_uncertain_writes_and_rejects_wrong_sites(adapter):
    ghost, _, writes, _ = adapter
    receipt = apply_fixture(ghost)
    alternate = receipt.binding.model_copy(update={"site": HttpUrl("https://other.example.org")})
    with pytest.raises(DeliveryError, match="recorded CMS provider"):
        preview_tag_rollback(ghost, receipt.model_copy(update={"binding": alternate}))
    receipt.posts[0].status = "write_attempted"
    assert preview_tag_rollback(ghost, receipt) == {
        "status": "nothing_to_restore", "excluded": [{"post_id": POST, "reason": "write_attempted"}],
    }
    assert len(writes) == 2


def test_ghost_rollback_stops_when_admin_api_rejects_a_concurrent_write(adapter):
    ghost, post, writes, conflicts = adapter
    prepared = preview_tag_rollback(ghost, apply_fixture(ghost))
    plan = RollbackPlan.model_validate(prepared["plan"])
    conflicts.append("2026-12-01T12:03:00Z")
    stopped = apply_tag_rollback(ghost, plan, prepared["approval_sha256"], ghost.write)
    assert stopped["status"] == "stopped" and "409" in stopped["message"]
    assert stopped["posts"] == [{"post_id": POST, "status": "write_attempted"}]
    assert post["tags"] == [{"id": PRIMARY}, {"id": NEW}]
    assert len(writes) == 3
    assert apply_tag_rollback(ghost, plan, prepared["approval_sha256"], ghost.write)["posts"] == []
    assert len(writes) == 3
