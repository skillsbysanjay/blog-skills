import json

import httpx
from pydantic import ValidationError
import pytest

from server.delivery_core import DeliveryError
from server.google_indexing import IndexingPlan, approve_indexing, preview_indexing, publish_indexing


def plan(**values):
    return IndexingPlan.model_validate({
        "url": "https://example.com/jobs/editor", "action": "URL_UPDATED", "revision": "revision-4",
        "schema_markup": '{"@graph":[{"@type":"JobPosting","title":"Editor"}]}', **values,
    })


def test_preview_refuses_general_articles_and_unverified_removal_action():
    with pytest.raises(DeliveryError, match="JobPosting"):
        preview_indexing(plan(schema_markup='{"@type":"BlogPosting"}'))
    with pytest.raises(ValidationError):
        plan(action="URL_DELETED")
    result = preview_indexing(plan(action="URL_DELETED", observed_removal="410"))
    assert result["status"] == "approval_required" and result["eligibility"] == "JobPosting"
    assert result["plan"]["observed_removal"] == "410"


def test_live_broadcast_must_be_in_video_object_and_digest_covers_revision():
    markup = '{"@type":"VideoObject","publication":{"@type":"BroadcastEvent","isLiveBroadcast":true}}'
    approved = preview_indexing(plan(schema_markup=markup))
    with pytest.raises(DeliveryError, match="exact plan"):
        approve_indexing(plan(schema_markup=markup, revision="revision-5"), approved["approval_sha256"])
    with pytest.raises(DeliveryError, match="live BroadcastEvent"):
        preview_indexing(plan(schema_markup=markup.replace("true", "false")))


def test_publish_sends_exact_approved_notification_once(tmp_path):
    draft = plan()
    approval = preview_indexing(draft)["approval_sha256"]
    calls = []

    class Credentials:
        token = None

        def refresh(self, _transport):
            self.token = "fixture"

    def google(sent):
        calls.append(sent)
        assert str(sent.url) == "https://indexing.googleapis.com/v3/urlNotifications:publish"
        assert json.loads(sent.content) == {"url": str(draft.url), "type": draft.action}
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        ledger = tmp_path / "index-ledger.sqlite3"
        with pytest.raises(DeliveryError, match="exact plan"):
            publish_indexing(client, draft, "mismatch", Credentials(), ledger)
        assert publish_indexing(client, draft, approval, Credentials(), ledger)["status"] == "notification_received"
        with pytest.raises(DeliveryError, match="already attempted"):
            publish_indexing(client, draft, approval, Credentials(), ledger)
    assert len(calls) == 1
