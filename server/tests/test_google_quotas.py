from typing import get_args

import pytest
from pydantic import ValidationError

from server.google_quotas import QuotaService, QuotaView, quota_view


@pytest.fixture
def recorded_ga4_report():
    return {
        "status": "ok", "provider": "ga4",
        "range": {"property": "1234567", "start": "2026-11-01", "end": "2026-11-30"},
        "quota_observed_at": "2026-12-12T04:20:00+00:00",
        "quota": {"tokensPerDay": {"remaining": 0}, "tokensPerHour": {"consumed": 2, "remaining": 90},
                  "concurrentRequests": {}},
        "rows": [{"landing_page": "/private-landing-page", "sessions": 3}],
    }


def test_published_quota_catalogue_has_source_and_scope_for_each_service():
    view = quota_view(QuotaView())
    assert view["source"] == "published_provider_limits"
    assert set(view["services"]) == set(get_args(QuotaService))
    assert all(item["source"].startswith("https://") for item in view["services"].values())
    assert "ga4_quota_snapshot" not in view and view["provider_requests_made"] == 0
    assert {row["scope"] for row in view["services"]["search-console"]["published_limits"]} == {"site", "user", "project"}
    assert quota_view(QuotaView(service="crux"))["services"]["crux"]["published_limits"][0] == {
        "scope": "project, shared by both APIs", "window": "minute", "unit": "queries", "limit": 150,
    }
    assert quota_view(QuotaView(service="pagespeed"))["services"]["pagespeed"]["published_limits"] == []


def test_quota_view_preserves_supplied_zeroes_and_filters_private_report_rows(recorded_ga4_report):
    view = quota_view(QuotaView.model_validate({"service": "ga4", "ga4_report": recorded_ga4_report}))
    assert list(view["services"]) == ["ga4"]
    assert view["ga4_quota_snapshot"] == {
        "property": "1234567", "source": "supplied_ga4_report", "category": "Core", "status": "available",
        "observed_at": "2026-12-12T04:20:00+00:00", "counters": {
            "tokensPerDay": {"remaining": 0}, "tokensPerHour": {"consumed": 2, "remaining": 90},
        },
    }
    assert "/private-landing-page" not in str(view)


def test_quota_view_rejects_unrelated_scope_and_keeps_absent_ga4_counts_unknown(recorded_ga4_report):
    with pytest.raises(ValidationError, match="GA4 or all-services"):
        QuotaView.model_validate({"service": "crux", "ga4_report": recorded_ga4_report})
    with pytest.raises(ValidationError):
        QuotaView.model_validate({"ga4_report": recorded_ga4_report | {"provider": "search-console"}})
    old = recorded_ga4_report | {"quota": None, "quota_observed_at": None}
    view = quota_view(QuotaView.model_validate({"ga4_report": old}))
    assert view["ga4_quota_snapshot"]["status"] == "unavailable"
    assert view["ga4_quota_snapshot"]["observed_at"] is None and view["ga4_quota_snapshot"]["counters"] == {}
