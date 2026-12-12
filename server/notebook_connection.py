"""Read Gemini Notebook source metadata with an authorized user grant."""

import re
from typing import Annotated, Literal

import httpx
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationError, model_validator

from server.google_reports import GoogleReportError, google_json


HOSTS = {
    "global": "global-discoveryengine.googleapis.com",
    "us": "discoveryengine.us.rep.googleapis.com",
    "eu": "eu-discoveryengine.googleapis.com",
}
RESOURCE_ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$"
PERSONAL_API = "https://notebook.googleapis.com/v1"
ResourceID = Annotated[str, Field(pattern=RESOURCE_ID_PATTERN)]
PageToken = Annotated[str, Field(min_length=1, max_length=2048)]


class NotebookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_number: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]
    location: Literal["global", "us", "eu"]
    notebook_id: ResourceID
    source_id: ResourceID | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 25


class SourceIdentity(BaseModel):
    id: ResourceID


class GoogleDoc(BaseModel):
    documentId: ResourceID
    revisionId: ResourceID | None = None


class YouTubeSource(BaseModel):
    videoId: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{11}$")]


class SourceMetadata(BaseModel):
    googleDocsMetadata: GoogleDoc | None = None
    youtubeMetadata: YouTubeSource | None = None
    sourceAddedTimestamp: str | None = None


class SourceSettings(BaseModel):
    status: str | None = None


class Source(BaseModel):
    name: Annotated[str, Field(max_length=1024)]
    title: Annotated[str, Field(max_length=1000)] | None = None
    sourceId: SourceIdentity | None = None
    metadata: SourceMetadata = Field(default_factory=SourceMetadata)
    settings: SourceSettings = Field(default_factory=SourceSettings)


class Notebook(BaseModel):
    name: Annotated[str, Field(max_length=1024)]
    title: Annotated[str, Field(max_length=1000)] | None = None
    sources: Annotated[list[Source], Field(max_length=1000)] = Field(default_factory=list)


def _source_result(item: Source, expected_notebook: str) -> dict:
    prefix = f"{expected_notebook}/sources/"
    if not item.name.startswith(prefix):
        raise GoogleReportError("google_invalid_response", "A notebook source did not match the requested resource.")
    source_id = item.name.removeprefix(prefix)
    if "/" in source_id or not source_id or (item.sourceId and item.sourceId.id != source_id):
        raise GoogleReportError("google_invalid_response", "A returned notebook source ID was inconsistent.")
    result = {"id": source_id, "title": item.title, "notebook_source_resource": item.name,
              "ingestion_status": item.settings.status, "added_to_notebook": item.metadata.sourceAddedTimestamp}
    if item.metadata.googleDocsMetadata:
        document = item.metadata.googleDocsMetadata
        result.update(document_id=document.documentId, document_revision=document.revisionId)
    elif item.metadata.youtubeMetadata:
        result["url"] = f"https://www.youtube.com/watch?v={item.metadata.youtubeMetadata.videoId}"
    return result


def read_notebook(client: httpx.Client, request: NotebookRequest, token: str) -> dict:
    resource = f"projects/{request.project_number}/locations/{request.location}/notebooks/{request.notebook_id}"
    name = f"{resource}/sources/{request.source_id}" if request.source_id else resource
    payload = google_json(client, "GET", f"https://{HOSTS[request.location]}/v1alpha/{name}",
                          headers={"Authorization": f"Bearer {token}"})
    try:
        parsed = Source.model_validate(payload) if request.source_id else Notebook.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected notebook metadata.") from exc
    if parsed.name != name:
        raise GoogleReportError("google_invalid_response", "Google returned a resource other than the requested notebook or source.")
    sources = [parsed] if isinstance(parsed, Source) else parsed.sources
    return {"status": "ok", "scope": "notebook_source_metadata", "resource": name,
            "notebook_title": parsed.title if isinstance(parsed, Notebook) else None,
            "sources_returned_by_provider": len(sources), "source_list_truncated": len(sources) > request.limit,
            "sources": [_source_result(item, resource) for item in sources[:request.limit]]}


class PersonalNotebookPageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_token: PageToken | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 25


class PersonalNotebookListRequest(PersonalNotebookPageRequest):
    visibility: Literal["all", "owned", "shared"] = "all"


class PersonalNotebookRequest(PersonalNotebookPageRequest):
    notebook_id: ResourceID
    source_id: ResourceID | None = None

    @model_validator(mode="after")
    def check_page_token(self):
        if self.source_id is not None and self.page_token is not None:
            raise ValueError("Page tokens apply only to a source list.")
        return self


class PersonalNotebook(BaseModel):
    name: Annotated[str, Field(pattern=r"^notebooks/[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$")]
    displayName: Annotated[str, Field(max_length=500)] | None = None
    createTime: Annotated[str, Field(max_length=64)] | None = None


class PersonalNotebookPage(BaseModel):
    notebooks: Annotated[list[PersonalNotebook], Field(max_length=100)] = Field(default_factory=list)
    nextPageToken: PageToken | None = None


def _personal_headers(token: str, quota_project: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "x-goog-user-project": quota_project}


def _personal_page_params(request: PersonalNotebookPageRequest) -> dict[str, str]:
    params = {"pageSize": str(request.limit)}
    if request.page_token is not None:
        params["pageToken"] = request.page_token
    return params


def list_personal_notebooks(
    client: httpx.Client, request: PersonalNotebookListRequest, token: str, *, quota_project: str,
) -> dict:
    params = _personal_page_params(request)
    if request.visibility != "all":
        params["filter"] = {"owned": "notebook.is_owner = true", "shared": "notebook.is_owner = false"}[request.visibility]
    payload = google_json(client, "GET", f"{PERSONAL_API}/notebooks",
                          headers=_personal_headers(token, quota_project), params=params)
    try:
        page = PersonalNotebookPage.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected notebook list.") from exc
    if len(page.notebooks) > request.limit:
        raise GoogleReportError("google_invalid_response", "Google returned more notebooks than requested.")
    return {"status": "ok", "scope": "notebook_inventory", "visibility": request.visibility,
            "notebooks": [{"id": item.name.removeprefix("notebooks/"), "title": item.displayName,
                           "notebook_resource": item.name, "created_at": item.createTime} for item in page.notebooks],
            "next_page_token": page.nextPageToken}


class PersonalSource(BaseModel):
    name: Annotated[str, Field(max_length=1024)]
    displayName: Annotated[str, Field(max_length=500)] | None = None
    mimeType: Annotated[str, Field(max_length=256)] | None = None
    state: Annotated[str, Field(max_length=100)] | None = None
    createTime: Annotated[str, Field(max_length=100)] | None = None
    originalUrl: Annotated[str, Field(max_length=2048)] | None = None


class PersonalSourcePage(BaseModel):
    sources: Annotated[list[PersonalSource], Field(max_length=100)] = Field(default_factory=list)
    nextPageToken: PageToken | None = None


def read_personal_notebook_sources(
    client: httpx.Client, request: PersonalNotebookRequest, token: str, *, quota_project: str,
) -> dict:
    collection = f"notebooks/{request.notebook_id}/sources"
    resource = f"{collection}/{request.source_id}" if request.source_id else collection
    params = _personal_page_params(request) if request.source_id is None else None
    payload = google_json(
        client, "GET", f"{PERSONAL_API}/{resource}", headers=_personal_headers(token, quota_project), params=params,
    )
    try:
        if request.source_id:
            item = PersonalSource.model_validate(payload)
            if item.name != resource:
                raise GoogleReportError("google_invalid_response", "Google returned a source other than the one requested.")
            page = PersonalSourcePage(sources=[item])
        else:
            page = PersonalSourcePage.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected personal notebook metadata.") from exc
    if len(page.sources) > request.limit:
        raise GoogleReportError("google_invalid_response", "Google returned more sources than requested.")

    results = []
    for item in page.sources:
        parent, _, source_id = item.name.rpartition("/")
        if parent != collection or not re.fullmatch(RESOURCE_ID_PATTERN, source_id):
            raise GoogleReportError("google_invalid_response", "A source did not match the requested notebook.")
        result = {"id": source_id, "title": item.displayName, "notebook_source_resource": item.name,
                  "ingestion_status": item.state, "mime_type": item.mimeType, "added_to_notebook": item.createTime}
        if item.originalUrl:
            try:
                url = AnyHttpUrl(item.originalUrl)
            except ValidationError:
                pass
            else:
                if not url.username and not url.password:
                    result["url"] = item.originalUrl
        results.append(result)
    return {"status": "ok", "scope": "notebook_source_metadata", "resource": resource,
            "sources": results, "next_page_token": page.nextPageToken}
