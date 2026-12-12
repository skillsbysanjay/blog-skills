from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from pydantic import ValidationError

from server.delivery_core import DeliveryError
from server.stock_images import PixabayCache, StockSearch, UnsplashUse, find_candidates, record_unsplash_use


UNSPLASH_PHOTO = {
    "id": "photo_123", "width": 2400, "height": 1600, "alt_description": "Stone bridge",
    "links": {"html": "https://unsplash.com/photos/stone-bridge-photo_123?utm_source=old",
              "download_location": "https://api.unsplash.com/photos/photo_123/download?ixid=selection"},
    "user": {"name": "Sample Photographer", "links": {"html": "https://unsplash.com/@fixture"}},
    "urls": {"regular": "https://images.unsplash.com/photo-photo_123?ixid=source&w=1080"},
}


def test_unsplash_search_preserves_credit_and_preview_without_tracking():
    def provider(request):
        assert str(request.url.copy_with(query=None)) == "https://api.unsplash.com/search/photos"
        assert request.headers["authorization"] == "Client-ID example-key"
        assert dict(request.url.params) == {
            "query": "stone bridge", "per_page": "4", "orientation": "landscape", "content_filter": "high",
        }
        return httpx.Response(200, json={"results": [UNSPLASH_PHOTO, UNSPLASH_PHOTO | {"premium": True},
                                                   UNSPLASH_PHOTO | {"urls": {"regular": "https://example.com/file"}}]})

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = find_candidates(client, StockSearch(provider="unsplash", query="stone bridge", limit=4),
                                 "example-key", "chatgpt-blog")
    assert len(result) == 1 and result[0]["selection_tracking_required"]
    assert result[0]["source_page"].endswith("?utm_source=chatgpt-blog&utm_medium=referral")
    assert result[0]["creator_page"] == "https://unsplash.com/@fixture?utm_source=chatgpt-blog&utm_medium=referral"
    assert result[0]["display_image_url"] == UNSPLASH_PHOTO["urls"]["regular"]


def test_unsplash_tracking_requires_confirmation_and_exact_provider_link():
    with pytest.raises(ValidationError):
        UnsplashUse(photo_id="photo_123", confirm_photo_use=False)
    calls = []

    def provider(request):
        calls.append(request.url)
        assert request.headers["authorization"] == "Client-ID example-key"
        if request.url.path == "/photos/photo_123":
            return httpx.Response(200, json=UNSPLASH_PHOTO)
        assert request.url.path == "/photos/photo_123/download" and request.url.params["ixid"] == "selection"
        return httpx.Response(200, json={"url": "https://images.unsplash.com/asset"})

    request = UnsplashUse(photo_id="photo_123", confirm_photo_use=True)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = record_unsplash_use(client, request, "example-key", "chatgpt-blog")
    assert len(calls) == 2 and result["selection_tracked"]
    assert "selection_tracking_required" not in result["candidate"]

    forged = UNSPLASH_PHOTO | {"links": UNSPLASH_PHOTO["links"] | {
        "download_location": "https://example.com/photos/photo_123/download",
    }}

    def bad_provider(request):
        assert request.url.path == "/photos/photo_123"
        return httpx.Response(200, json=forged)

    with httpx.Client(transport=httpx.MockTransport(bad_provider)) as client:
        with pytest.raises(DeliveryError, match="valid usage link"):
            record_unsplash_use(client, request, "example-key", "chatgpt-blog")


def test_pexels_search_uses_provider_key_and_returns_photo_and_creator_pages():
    def provider(request):
        assert request.url.host == "api.pexels.com" and request.url.path == "/v1/search"
        assert request.headers["authorization"] == "example-pexels-key"
        assert request.url.params["orientation"] == "landscape"
        photo = {"id": 12, "width": 2400, "height": 1600, "alt": "Sample",
                 "url": "https://www.pexels.com/photo/sample-12/", "photographer": "Sample Photographer",
                 "photographer_url": "https://www.pexels.com/@fixture/"}
        return httpx.Response(200, json={"photos": [photo, photo | {"url": "https://example.org/invalid"}]})

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = find_candidates(client, StockSearch(provider="pexels", query="sample"), "example-pexels-key")
    assert len(result) == 1 and result[0]["license_url"] == "https://www.pexels.com/license/"
    assert result[0]["source_page"] == "https://www.pexels.com/photo/sample-12/"
    assert result[0]["creator_page"] == "https://www.pexels.com/@fixture/"


def test_pixabay_cache_persists_for_24_hours_and_isolates_api_keys(tmp_path, monkeypatch):
    now = 10_000
    monkeypatch.setattr("server.stock_images.time.time", lambda: now)
    calls = []

    def provider(request):
        assert request.url.host == "pixabay.com" and request.url.path == "/api/"
        assert dict(request.url.params).keys() == {"key", "q", "per_page", "orientation", "image_type", "safesearch"}
        assert request.url.params["per_page"] == "3" and request.url.params["safesearch"] == "true"
        calls.append(request.url.params["key"])
        item = {"id": 12, "imageWidth": 2000, "imageHeight": 1000, "user": "Example Artist",
                "pageURL": "https://pixabay.com/photos/sample-12/", "largeImageURL": "https://cdn.pixabay.com/image"}
        return httpx.Response(200, json={"hits": [item]})

    path = tmp_path / "pixabay-cache.sqlite3"
    search = StockSearch(provider="pixabay", query="sample", limit=1)
    cache = PixabayCache(path)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        with ThreadPoolExecutor(max_workers=3) as workers:
            result = list(workers.map(lambda _: cache.search(client, search, "one-key"), range(3)))
        now += 86_399
        assert PixabayCache(path).search(client, search.model_copy(update={"limit": 2}), "one-key") == result[0]
        assert calls == ["one-key"] and "cdn.pixabay.com" not in str(result)
        PixabayCache(path).search(client, search, "two-key")
        now += 1
        PixabayCache(path).search(client, search, "one-key")
    assert calls == ["one-key", "two-key", "one-key"]
