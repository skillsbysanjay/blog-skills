import json
from datetime import datetime, timedelta

import httpx
import pytest
from pydantic import ValidationError

from server.google_reports import (
    GA4ReportRequest, GoogleReportError, InspectURLRequest, SearchReportRequest,
    ga4_report, inspect_indexed_url, search_report,
)


DATES = {"start": "2025-04-01", "end": "2025-04-28"}


def test_search_console_fetches_single_bounded_page_of_results():
    report_request = SearchReportRequest.model_validate({
        **DATES, "property": "https://example.com/blog/", "search_type": "image", "limit": 1, "offset": 2,
    })

    def google(request):
        assert request.method == "POST" and request.url.host == "www.googleapis.com"
        assert request.url.raw_path == b"/webmasters/v3/sites/https%3A%2F%2Fexample.com%2Fblog%2F/searchAnalytics/query"
        assert request.headers["Authorization"] == "Bearer fixture"
        assert json.loads(request.content) == {
            "startDate": DATES["start"], "endDate": DATES["end"], "dimensions": ["page"], "type": "image",
            "dataState": "final", "aggregationType": "byPage", "rowLimit": 1, "startRow": 2,
        }
        return httpx.Response(200, json={"responseAggregationType": "byPage", "rows": [{
            "keys": ["https://example.com/blog/guide"], "clicks": 4.0, "impressions": 20.0, "ctr": .2, "position": 2.5,
        }]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        report = search_report(client, report_request, "fixture")
    assert report["coverage"] == "bounded_google_rows"
    assert report["next_offset"] == 3
    assert report["rows"] == [{"page": "https://example.com/blog/guide", "clicks": 4,
                               "impressions": 20, "ctr": .2, "position": 2.5}]


def test_search_console_query_breakdown_uses_property_aggregation():
    args = {**DATES, "property": "sc-domain:example.com", "dimension": "query"}
    request = SearchReportRequest.model_validate(args)

    def google(sent):
        body = json.loads(sent.content)
        assert body["aggregationType"] == "byProperty" and body["dimensions"] == ["query"]
        return httpx.Response(200, json={"responseAggregationType": "byProperty", "rows": [
            {"keys": ["markdown headings"], "clicks": 2, "impressions": 25, "ctr": .08, "position": 4},
        ]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = search_report(client, request, "fixture")
    assert result["range"]["dimension"] == "query" and result["rows"][0]["query"] == "markdown headings"
    for surface in ("discover", "googleNews"):
        with pytest.raises(ValidationError, match="page dimension"):
            SearchReportRequest.model_validate(args | {"search_type": surface})


@pytest.mark.parametrize(("code", "status"), [
    (302, "google_request_failed"), (401, "google_reauthorization_required"), (403, "google_access_denied"),
    (429, "google_quota_limited"), (503, "google_request_failed"),
])
def test_google_failure_never_exposes_provider_body_or_follows_redirect(code, status):
    req = SearchReportRequest.model_validate({**DATES, "property": "sc-domain:example.com"})

    def google(request):
        assert request.url.host == "www.googleapis.com"
        return httpx.Response(code, headers={"Location": "https://example.org/redirect"}, text="private provider detail")

    with httpx.Client(transport=httpx.MockTransport(google), follow_redirects=True) as client:
        with pytest.raises(GoogleReportError) as error:
            search_report(client, req, "fixture")
    assert error.value.status == status
    assert "private provider detail" not in str(error.value)


def test_search_response_handles_empty_and_rejects_wrong_dimensionality():
    req = SearchReportRequest.model_validate({**DATES, "property": "sc-domain:example.com"})
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))) as client:
        assert search_report(client, req, "fixture")["rows"] == []
    fixture = {"rows": [{"keys": ["/one", "US"], "clicks": 1, "impressions": 2, "ctr": .5, "position": 2}]}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=fixture))) as client:
        with pytest.raises(GoogleReportError, match="unexpected Search Console report"):
            search_report(client, req, "fixture")


@pytest.mark.parametrize("property_id", [
    "https://example.com/guide", "https://user@example.com/", "https://example.com/?query",
    "sc-domain:example.com/segment", "sc-domain:-site.example",
])
def test_invalid_search_property_rejected_before_transport(property_id):
    with pytest.raises(ValidationError):
        SearchReportRequest.model_validate({**DATES, "property": property_id})


def test_ga4_preserves_returned_data_quality_and_quota_with_organic_filter():
    request = GA4ReportRequest.model_validate({**DATES, "property": "12345", "channel": "organic_search",
                                               "offset": 1, "limit": 2})

    def google(sent):
        assert str(sent.url) == "https://analyticsdata.googleapis.com/v1beta/properties/12345:runReport"
        body = json.loads(sent.content)
        assert body["dimensions"] == [{"name": "landingPagePlusQueryString"}]
        assert body["metrics"] == [{"name": "sessions"}]
        assert body["dimensionFilter"]["filter"]["stringFilter"] == {
            "matchType": "EXACT", "value": "Organic Search", "caseSensitive": True,
        }
        assert body["returnPropertyQuota"] and body["offset"] == "1" and body["limit"] == "2"
        return httpx.Response(200, json={
            "rowCount": 4, "dimensionHeaders": [{"name": "landingPagePlusQueryString"}],
            "metricHeaders": [{"name": "sessions", "type": "TYPE_INTEGER"}],
            "rows": [
                {"dimensionValues": [{"value": "/guide?a=b"}], "metricValues": [{"value": "20"}]},
                {"dimensionValues": [{"value": "(not set)"}], "metricValues": [{"value": "4"}]},
            ],
            "metadata": {"subjectToThresholding": True, "dataLossFromOtherRow": True, "timeZone": "Europe/Berlin",
                         "samplingMetadatas": [{"samplesReadCount": "10", "samplingSpaceSize": "100"}]},
            "propertyQuota": {"tokensPerDay": {"consumed": 1, "remaining": 500}},
        })

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = ga4_report(client, request, "fixture")
    assert result["next_offset"] == 3 and result["provider_row_count"] == 4
    assert result["unassigned_sessions_on_page"] == {"(not set)": 4, "(other)": 0}
    assert result["coverage"]["subjectToThresholding"] and result["coverage"]["dataLossFromOtherRow"]
    assert result["coverage"]["samplingMetadatas"][0]["samplesReadCount"] == 10
    assert result["quota"] == {"tokensPerDay": {"consumed": 1, "remaining": 500}}
    assert datetime.fromisoformat(result["quota_observed_at"]).utcoffset() == timedelta(0)
    assert result["rows"] == [{"landing_page": "/guide?a=b", "sessions": 20}]


def test_ga4_empty_report_has_no_applied_organic_filter():
    request = GA4ReportRequest.model_validate({**DATES, "property": "12345"})

    def google(sent):
        assert "dimensionFilter" not in json.loads(sent.content)
        return httpx.Response(200, json={"rowCount": 0})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = ga4_report(client, request, "fixture")
    assert result["rows"] == [] and result["next_offset"] is None
    assert result["quota"] is None and result["quota_observed_at"] is None


def test_ga4_quota_keeps_missing_fields_absent_and_zero_values_observed():
    request = GA4ReportRequest.model_validate({**DATES, "property": "12345"})
    quota = {"tokensPerDay": {"remaining": 0}, "concurrentRequests": {}}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"propertyQuota": quota}))) as client:
        result = ga4_report(client, request, "fixture")
    assert result["quota"] == quota
    assert result["quota_observed_at"]


def test_inspection_uses_index_version_scope_and_never_fetches_inspected_url():
    request = InspectURLRequest(property="sc-domain:example.com", url="https://sub.example.com/guide")

    def google(sent):
        assert str(sent.url) == "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
        assert json.loads(sent.content) == {"siteUrl": request.property, "inspectionUrl": str(request.url)}
        return httpx.Response(200, json={"inspectionResult": {"indexStatusResult": {
            "verdict": "PASS", "pageFetchState": "SUCCESSFUL", "googleCanonical": str(request.url),
        }}})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = inspect_indexed_url(client, request, "fixture")
    assert result["scope"] == "google_indexed_version"
    assert result["result"]["indexStatusResult"]["verdict"] == "PASS"


@pytest.mark.parametrize(("property_id", "url"), [
    ("https://example.com/blog/", "https://example.com/blog-copy/guide"),
    ("sc-domain:example.com", "https://notexample.com/guide"),
    ("sc-domain:example.com", "https://example.com/guide#fragment"),
    ("https://example.com/blog/", "https://example.com/blog/%2e%2e/private"),
])
def test_inspection_rejects_urls_outside_the_property(property_id, url):
    with pytest.raises(ValidationError):
        InspectURLRequest(property=property_id, url=url)
