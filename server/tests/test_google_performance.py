import json

import httpx
from pydantic import ValidationError
import pytest

from server.google_performance import CruxRequest, PageSpeedRequest, crux, pagespeed
from server.google_reports import GoogleReportError


KEY = "no-network-fixture"
PERIOD = {"firstDate": {"year": 2025, "month": 3, "day": 1}, "lastDate": {"year": 2025, "month": 3, "day": 28}}


def test_pagespeed_reports_lab_data_with_key_only_in_headers():
    request = PageSpeedRequest(url="https://example.com/guide", strategy="desktop")

    def google(sent):
        assert sent.method == "GET" and sent.url.host == "www.googleapis.com"
        assert sent.headers["x-goog-api-key"] == KEY and KEY not in str(sent.url)
        assert dict(sent.url.params) == {"url": str(request.url), "category": "performance", "strategy": "desktop"}
        assert not sent.content
        return httpx.Response(200, json={"loadingExperience": {"id": "ignored"}, "lighthouseResult": {
            "categories": {"performance": {"score": .81}},
            "audits": {"largest-contentful-paint": {"numericValue": 2000, "numericUnit": "millisecond"},
                       "cumulative-layout-shift": {"numericValue": .25, "numericUnit": "unitless"}},
            "finalDisplayedUrl": str(request.url),
        }})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        report = pagespeed(client, request, KEY)
    assert report["source"] == "lighthouse_lab"
    assert report["performance_score"] == .81 and report["metrics"]["largest-contentful-paint"]["numericValue"] == 2000


def test_crux_does_not_replace_missing_page_data_with_origin_metrics():
    request = CruxRequest(url="https://example.com/guide")
    calls = []

    def google(sent):
        calls.append(json.loads(sent.content))
        return httpx.Response(404, json={"error": {"message": "NO_DATA"}})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        report = crux(client, request, KEY)
    assert report["status"] == "no_field_record" and report["metrics"] == {}
    assert len(calls) == 1 and calls[0]["url"] == "https://example.com/guide" and "origin" not in calls[0]


def test_crux_history_preserves_units_collection_windows_and_missing_values():
    request = CruxRequest(url="https://example.com", device="PHONE", granularity="origin", history_weeks=2)

    def google(sent):
        assert sent.url.path == "/v1/records:queryHistoryRecord"
        assert sent.headers["x-goog-api-key"] == KEY
        body = json.loads(sent.content)
        assert body["origin"] == "https://example.com" and body["formFactor"] == "PHONE"
        assert body["collectionPeriodCount"] == 2
        return httpx.Response(200, json={"record": {
            "key": {"origin": "https://example.com"},
            "collectionPeriods": [PERIOD, {
                "firstDate": {"year": 2025, "month": 3, "day": 8}, "lastDate": {"year": 2025, "month": 4, "day": 4},
            }],
            "metrics": {
                "cumulative_layout_shift": {"percentilesTimeseries": {"p75s": ["NaN", "0.15"]}},
                "interaction_to_next_paint": {"percentilesTimeseries": {"p75s": [210, 200]}},
            },
        }})
    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        report = crux(client, request, KEY)
    assert report["periods"][1] == {"start": "2025-03-08", "end": "2025-04-04"}
    assert report["metrics"]["cumulative_layout_shift"] == {"unit": "unitless", "p75": [None, .15]}
    assert report["metrics"]["interaction_to_next_paint"] == {"unit": "ms", "p75": [210, 200]}


@pytest.mark.parametrize("url", ["http://localhost:8000", "https://127.0.0.1", "https://example.com/?session=private"])
def test_public_performance_rejects_nonpublic_urls_and_private_components(url):
    with pytest.raises(ValidationError):
        PageSpeedRequest(url=url)
