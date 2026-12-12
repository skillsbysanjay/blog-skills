import httpx

from server.openverse_images import ImageSearch, find_openverse_images


def test_search_returns_original_license_evidence_and_filters_untraceable_results():
    item = {"id": "02bc4964-f85d-4cf9-a489-7533d5ac0522", "title": "Stone bridge", "creator": "Sample artist",
            "license": "by", "license_version": "4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "foreign_landing_url": "https://example.com/bridge", "width": 1700, "height": 900}

    def openverse(request):
        assert request.url.host == "api.openverse.org"
        assert request.url.params["q"] == "stone bridge" and request.url.params["aspect_ratio"] == "wide"
        return httpx.Response(200, json={"results": [
            item, {**item, "license_url": "https://example.org/unrelated"}, {**item, "creator": None},
            {**item, "license": "by-nc"}, {**item, "mature": True},
        ]})

    with httpx.Client(transport=httpx.MockTransport(openverse)) as client:
        result = find_openverse_images(client, ImageSearch(query="stone bridge"))
    assert result["source_review_required"]
    assert [item["source_page"] for item in result["candidates"]] == ["https://example.com/bridge"]
    assert result["candidates"][0]["indexed_dimensions"] == {"width": 1700, "height": 900}
