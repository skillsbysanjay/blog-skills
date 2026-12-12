import httpx
from pydantic import ValidationError
import pytest

from server.google_reports import GoogleReportError
from server.notebook_connection import (
    NotebookRequest, PersonalNotebookListRequest, PersonalNotebookRequest, list_personal_notebooks,
    read_notebook, read_personal_notebook_sources,
)


PROJECT = "312345"
RESOURCE = f"projects/{PROJECT}/locations/us/notebooks/notebook-id"


def test_notebook_metadata_request_uses_explicit_region_and_preserves_doc_revision():
    opts = NotebookRequest(project_number=PROJECT, location="us", notebook_id="notebook-id", limit=1)

    def google(request):
        assert str(request.url) == f"https://discoveryengine.us.rep.googleapis.com/v1alpha/{RESOURCE}"
        assert request.method == "GET" and request.headers["Authorization"] == "Bearer fixture"
        return httpx.Response(200, json={"name": RESOURCE, "title": "Research", "sources": [
            {"name": f"{RESOURCE}/sources/doc-id", "sourceId": {"id": "doc-id"}, "title": "Specification",
             "metadata": {"googleDocsMetadata": {"documentId": "document-id", "revisionId": "revision-7"}},
             "settings": {"status": "SOURCE_STATUS_COMPLETE"}},
            {"name": f"{RESOURCE}/sources/another-id"},
        ]})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = read_notebook(client, opts, "fixture")
    assert result["source_list_truncated"] and result["scope"] == "notebook_source_metadata"
    assert result["sources"][0]["document_revision"] == "revision-7"


def test_notebook_refuses_resource_substitution_and_unapproved_locations():
    with pytest.raises(ValidationError):
        NotebookRequest(project_number=PROJECT, location="us", notebook_id="../other")
    request = NotebookRequest(project_number=PROJECT, location="us", notebook_id="notebook-id", source_id="doc-id")
    response = {"name": f"{RESOURCE}/sources/unrelated"}
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))) as client:
        with pytest.raises(GoogleReportError, match="other than the requested"):
            read_notebook(client, request, "fixture")


def test_lists_personal_notebooks_by_visibility_and_continues_the_page():
    filters = {"all": {}, "owned": {"filter": "notebook.is_owner = true"},
               "shared": {"filter": "notebook.is_owner = false"}}
    received = []

    def google(request):
        assert request.method == "GET" and request.url.host == "notebook.googleapis.com"
        assert request.url.path == "/v1/notebooks" and not request.content
        assert request.headers["Authorization"] == "Bearer personal-fixture"
        assert request.headers["x-goog-user-project"] == "fixture-project"
        query = dict(request.url.params)
        received.append(query)
        if query.get("pageToken"):
            return httpx.Response(200, json={"notebooks": [{"name": "notebooks/next-id"}]})
        return httpx.Response(200, json={"notebooks": [
            {"name": "notebooks/book-id", "displayName": "Editorial reading", "createTime": "2026-12-01T12:00:00Z"},
        ], "nextPageToken": "opaque+/=="})

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        for visibility, expected in filters.items():
            result = list_personal_notebooks(client, PersonalNotebookListRequest(visibility=visibility, limit=1),
                                             "personal-fixture", quota_project="fixture-project")
            assert received[-1] == {"pageSize": "1", **expected}
            assert result["visibility"] == visibility and result["next_page_token"] == "opaque+/=="
            assert result["notebooks"] == [{"id": "book-id", "title": "Editorial reading",
                                            "notebook_resource": "notebooks/book-id",
                                            "created_at": "2026-12-01T12:00:00Z"}]
        continued = PersonalNotebookListRequest(visibility=result["visibility"], limit=1,
                                                page_token=result["next_page_token"])
        next_page = list_personal_notebooks(client, continued, "personal-fixture", quota_project="fixture-project")
        assert received[-1] == {"pageSize": "1", "pageToken": "opaque+/==", **filters["shared"]}
        assert next_page["notebooks"][0]["id"] == "next-id" and next_page["next_page_token"] is None


@pytest.mark.parametrize("notebooks", [
    [{"name": "notebooks/book-id/sources/foreign"}],
    [{"name": "notebooks/book-id"}, {"name": "notebooks/other-id"}],
])
def test_personal_notebook_list_rejects_wrong_resource_types_and_oversized_pages(notebooks):
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"notebooks": notebooks}))) as client:
        with pytest.raises(GoogleReportError) as error:
            list_personal_notebooks(client, PersonalNotebookListRequest(limit=1), "fixture",
                                    quota_project="fixture-project")
    assert error.value.status == "google_invalid_response"


def test_personal_notebook_reads_one_page_and_the_requested_source():
    collection = "notebooks/notebook-id/sources"
    source = {"name": f"{collection}/source-a", "displayName": "Research", "state": "ACTIVE",
              "originalUrl": "https://example.com/research", "mimeType": "text/html"}

    def google(request):
        assert request.method == "GET" and request.url.host == "notebook.googleapis.com"
        assert request.headers["Authorization"] == "Bearer personal-fixture"
        assert request.headers["x-goog-user-project"] == "fixture-project"
        if request.url.path == f"/v1/{collection}":
            assert dict(request.url.params) == {"pageSize": "1", "pageToken": "opaque=="}
            return httpx.Response(200, json={"sources": [source], "nextPageToken": "next=="})
        assert request.url.path == f"/v1/{collection}/source-a" and not request.url.params
        return httpx.Response(200, json=source)

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        page = read_personal_notebook_sources(
            client, PersonalNotebookRequest(notebook_id="notebook-id", limit=1, page_token="opaque=="),
            "personal-fixture", quota_project="fixture-project",
        )
        one = read_personal_notebook_sources(
            client, PersonalNotebookRequest(notebook_id="notebook-id", source_id="source-a"),
            "personal-fixture", quota_project="fixture-project",
        )
    assert page["next_page_token"] == "next==" and one["next_page_token"] is None
    assert page["sources"] == one["sources"]
    assert one["sources"][0]["url"] == "https://example.com/research"
    assert one["sources"][0]["ingestion_status"] == "ACTIVE"
    assert one["scope"] == "notebook_source_metadata"


def test_personal_notebook_rejects_foreign_source_names_and_incompatible_inputs():
    with pytest.raises(ValidationError):
        PersonalNotebookRequest(notebook_id="notebook-id", source_id="source-a", page_token="cursor")
    with pytest.raises(ValidationError):
        PersonalNotebookRequest(notebook_id="notebook-id", quota_project="injected-project")
    response = {"sources": [{"name": "notebooks/other/sources/source-a"}]}
    request = PersonalNotebookRequest(notebook_id="notebook-id")
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))) as client:
        with pytest.raises(GoogleReportError, match="did not match the requested notebook"):
            read_personal_notebook_sources(client, request, "fixture", quota_project="fixture-project")
