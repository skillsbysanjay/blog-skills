import json

import httpx
from pydantic import ValidationError
import pytest

from server.google_reports import GoogleReportError
from server.google_research import (
    EntityRequest, KeywordHistoryRequest, KeywordRequest, YoutubeSearchRequest, analyze_entities, keyword_history,
    keyword_ideas, youtube_search,
)


def test_youtube_uses_one_video_only_search_and_returns_linked_metadata():
    calls = []

    def google(request):
        calls.append(request)
        assert request.headers["x-goog-api-key"] == "fixture"
        assert request.url.host == "youtube.googleapis.com"
        assert dict(request.url.params) == {
            "part": "snippet", "q": "Markdown headings", "type": "video", "order": "relevance", "maxResults": "10",
        }
        return httpx.Response(200, json={"nextPageToken": "next", "items": [
            {"id": {"videoId": "AjJd_kt-c88"}, "snippet": {"title": "Markdown &amp; headings", "publishedAt": "2025-04-01",
                                                        "channelTitle": "Example", "description": "A short intro."}},
        ]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = youtube_search(client, YoutubeSearchRequest(query="Markdown headings"), "fixture")
    assert len(calls) == 1 and result["source"] == "youtube_search_metadata"
    assert result["videos"][0]["title"] == "Markdown & headings"
    assert result["videos"][0]["url"] == "https://www.youtube.com/watch?v=AjJd_kt-c88"
    assert result["more_results_available"]


def test_nlp_requires_an_explicit_confirmation_and_keeps_the_source_document_out_of_output():
    with pytest.raises(ValidationError):
        EntityRequest(text="Approved text", confirm_transfer_and_cost=False)

    def google(request):
        assert request.url.host == "language.googleapis.com" and request.headers["x-goog-api-key"] == "fixture"
        assert json.loads(request.content) == {
            "document": {"type": "PLAIN_TEXT", "content": "Approved text", "language": "en"},
            "encodingType": "UTF8",
        }
        return httpx.Response(200, json={"language": "en", "entities": [
            {"name": "text", "type": "OTHER", "salience": .1}, {"name": "Markdown", "type": "OTHER", "salience": .3},
        ]})

    data = EntityRequest(text="Approved text", language="en", confirm_transfer_and_cost=True)
    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = analyze_entities(client, data, "fixture")
    assert result["entities"][0]["name"] == "Markdown"
    assert "Approved text" not in json.dumps(result)


def test_keyword_planner_reads_one_report_with_historical_estimates_and_separate_credentials():
    args = KeywordRequest(customer_id="1234567890", manager_id="0987654321", language_id="1000",
                          location_ids=["2840"], keywords=["Markdown guide"], url="https://example.com/guide", limit=2)

    def google(request):
        assert str(request.url) == "https://googleads.googleapis.com/v26/customers/1234567890:generateKeywordIdeas"
        assert request.headers["developer-token"] == "fixture-dev-token"
        assert request.headers["authorization"] == "Bearer fixture-grant"
        assert request.headers["login-customer-id"] == "0987654321"
        assert json.loads(request.content) == {
            "language": "languageConstants/1000", "geoTargetConstants": ["geoTargetConstants/2840"],
            "keywordPlanNetwork": "GOOGLE_SEARCH", "includeAdultKeywords": False, "pageSize": 2,
            "keywordAndUrlSeed": {"keywords": ["Markdown guide"], "url": "https://example.com/guide"},
        }
        return httpx.Response(200, json={"results": [
            {"text": "markdown basics", "keywordIdeaMetrics": {"avgMonthlySearches": "90", "competition": "LOW"}},
            {"text": "markdown syntax"},
        ]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = keyword_ideas(client, args, "fixture-grant", "fixture-dev-token")
    assert result["metrics_scope"] == "historical_estimates"
    assert result["ideas"][0]["metrics"]["avgMonthlySearches"] == 90
    assert result["ideas"][1]["metrics"] is None


def test_historical_keyword_metrics_preserve_groups_missing_values_and_provider_zeroes():
    request = KeywordHistoryRequest(customer_id="1234567890", manager_id="0987654321", language_id="1000",
                                    location_ids=["2840"], keywords=["Cats", "cat", "dog", "ferret"],
                                    confirm_quota_use=True)

    def google(call):
        assert str(call.url) == "https://googleads.googleapis.com/v26/customers/1234567890:generateKeywordHistoricalMetrics"
        assert call.headers["authorization"] == "Bearer ads-grant"
        assert call.headers["developer-token"] == "fixture-dev-token"
        assert call.headers["login-customer-id"] == "0987654321"
        assert json.loads(call.content) == {
            "language": "languageConstants/1000", "geoTargetConstants": ["geoTargetConstants/2840"],
            "keywordPlanNetwork": "GOOGLE_SEARCH", "includeAdultKeywords": False, "keywords": request.keywords,
        }
        return httpx.Response(200, json={"results": [
            {"text": "cats", "closeVariants": ["cat"], "keywordMetrics": {
                "avgMonthlySearches": "20", "competition": "LOW", "lowTopOfPageBidMicros": "50000",
                "monthlySearchVolumes": [{"year": "2026", "month": "OCTOBER", "monthlySearches": "0"},
                                         {"year": "2026", "month": "SEPTEMBER"}],
            }},
            {"text": "dog"},
        ]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = keyword_history(client, request, "ads-grant", "fixture-dev-token")
    cat, dog = result["keyword_groups"]
    assert cat["requested_keywords"] == ["Cats", "cat"] and cat["close_variants"] == ["cat"]
    assert cat["metrics"]["lowTopOfPageBidMicros"] == 50000
    assert [month.get("monthlySearches") for month in cat["metrics"]["monthlySearchVolumes"]] == [0, None]
    assert dog["metrics"] is None and result["keywords_without_result"] == ["ferret"]


def test_historical_keywords_reject_missing_confirmation_duplicate_input_and_overlapping_groups():
    inputs = {"customer_id": "1234567890", "language_id": "1000", "keywords": ["cat", "cats"]}
    with pytest.raises(ValidationError):
        KeywordHistoryRequest(**inputs)
    with pytest.raises(ValidationError):
        KeywordHistoryRequest(**(inputs | {"keywords": ["cat", " CAT "]}), confirm_quota_use=True)
    request = KeywordHistoryRequest(**inputs, confirm_quota_use=True)

    def google(_):
        return httpx.Response(200, json={"results": [{"text": "cats", "closeVariants": ["cat"]}, {"text": "cat"}]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        with pytest.raises(GoogleReportError) as error:
            keyword_history(client, request, "ads-grant", None)
    assert error.value.status == "google_invalid_response"
