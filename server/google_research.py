"""Read Google research data for editorial planning."""

from html import unescape
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from server.google_performance import PublicURL
from server.google_reports import Count, GoogleReportError, google_json


YOUTUBE_API = "https://youtube.googleapis.com/youtube/v3/search"
NLP_API = "https://language.googleapis.com/v1/documents:analyzeEntities"
ADS_API = "https://googleads.googleapis.com/v26/customers"
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class YoutubeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: ShortText
    order: Literal["relevance", "date", "viewCount", "rating"] = "relevance"
    limit: Annotated[int, Field(ge=1, le=50)] = 10
    language: Annotated[str, Field(pattern=r"^[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,4})?$")] | None = None


class VideoID(BaseModel):
    videoId: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{11}$")]


class VideoSnippet(BaseModel):
    title: ShortText
    description: Annotated[str, Field(max_length=1500)] = ""
    publishedAt: str
    channelTitle: ShortText


class VideoResult(BaseModel):
    id: VideoID
    snippet: VideoSnippet


class VideoResponse(BaseModel):
    items: Annotated[list[VideoResult], Field(max_length=50)] = Field(default_factory=list)
    nextPageToken: str | None = None


class EntityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20_000)]
    language: Annotated[str, Field(pattern=r"^[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,4})?$")] | None = None
    confirm_transfer_and_cost: Literal[True]


class Entity(BaseModel):
    name: Annotated[str, Field(max_length=2000)]
    type: ShortText
    salience: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class EntityResponse(BaseModel):
    language: str | None = None
    entities: list[Entity] = Field(default_factory=list)


AdsCustomerID = Annotated[str, Field(pattern=r"^[0-9]{10}$")]
AdsTargetID = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,11}$")]
KeywordText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
MoneyMicros = Annotated[int, Field(ge=0, le=2**63 - 1)]


class KeywordTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_id: AdsCustomerID
    manager_id: AdsCustomerID | None = None
    language_id: AdsTargetID
    location_ids: list[AdsTargetID] = Field(default_factory=list, max_length=10)


class KeywordRequest(KeywordTarget):
    keywords: list[KeywordText] = Field(default_factory=list, max_length=20)
    url: PublicURL | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 30

    @model_validator(mode="after")
    def require_seed(self):
        if not self.keywords and self.url is None:
            raise ValueError("Supply one or more keyword seeds or a public page URL.")
        return self


class KeywordHistoryRequest(KeywordTarget):
    keywords: list[KeywordText] = Field(min_length=1, max_length=100)
    confirm_quota_use: Literal[True]

    @model_validator(mode="after")
    def require_distinct_keywords(self):
        if len({keyword.casefold() for keyword in self.keywords}) != len(self.keywords):
            raise ValueError("Supply distinct keywords. Google can group close variants in the response.")
        return self


class KeywordMetrics(BaseModel):
    avgMonthlySearches: Count | None = None
    competition: ShortText | None = None
    competitionIndex: Annotated[int, Field(ge=0, le=100)] | None = None


class KeywordIdea(BaseModel):
    text: ShortText
    keywordIdeaMetrics: KeywordMetrics | None = None


class KeywordResponse(BaseModel):
    results: Annotated[list[KeywordIdea], Field(max_length=100)] = Field(default_factory=list)
    nextPageToken: str | None = None


class MonthlySearches(BaseModel):
    year: Annotated[int, Field(ge=2000, le=9999)]
    month: Literal["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
                   "NOVEMBER", "DECEMBER"]
    monthlySearches: Count | None = None


class HistoricalMetrics(KeywordMetrics):
    lowTopOfPageBidMicros: MoneyMicros | None = None
    highTopOfPageBidMicros: MoneyMicros | None = None
    monthlySearchVolumes: list[MonthlySearches] = Field(default_factory=list, max_length=12)


class HistoricalKeyword(BaseModel):
    text: ShortText
    closeVariants: list[ShortText] = Field(default_factory=list, max_length=100)
    keywordMetrics: HistoricalMetrics | None = None


class KeywordHistoryResponse(BaseModel):
    results: list[HistoricalKeyword] = Field(default_factory=list, max_length=100)


def youtube_search(client: httpx.Client, request: YoutubeSearchRequest, key: str) -> dict:
    params = {"part": "snippet", "q": request.query, "type": "video", "order": request.order,
              "maxResults": str(request.limit)}
    if request.language:
        params["relevanceLanguage"] = request.language
    payload = google_json(client, "GET", YOUTUBE_API, headers={"x-goog-api-key": key}, params=params)
    try:
        report = VideoResponse.model_validate(payload)
        if len(report.items) > request.limit:
            raise ValueError("Extra video rows.")
    except (ValidationError, ValueError) as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected YouTube search results.") from exc
    return {
        "status": "ok", "source": "youtube_search_metadata", "query": request.query,
        "more_results_available": bool(report.nextPageToken),
        "videos": [{
            "url": f"https://www.youtube.com/watch?v={item.id.videoId}",
            "title": unescape(item.snippet.title), "description": unescape(item.snippet.description),
            "published_at": item.snippet.publishedAt, "channel": unescape(item.snippet.channelTitle),
        } for item in report.items],
    }


def analyze_entities(client: httpx.Client, request: EntityRequest, key: str) -> dict:
    document = {"type": "PLAIN_TEXT", "content": request.text}
    if request.language:
        document["language"] = request.language
    payload = google_json(client, "POST", NLP_API, headers={"x-goog-api-key": key},
                          body={"document": document, "encodingType": "UTF8"})
    try:
        report = EntityResponse.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected entity data.") from exc
    entities = sorted(report.entities, key=lambda item: item.salience, reverse=True)
    return {"status": "ok", "source": "google_cloud_language", "language": report.language,
            "entity_count": len(entities), "entities": [item.model_dump() for item in entities[:100]]}


def keyword_report(client: httpx.Client, request: KeywordTarget, token: str, developer_token: str | None,
                   method: str, parameters: dict) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    if developer_token:
        headers["developer-token"] = developer_token
    if request.manager_id:
        headers["login-customer-id"] = request.manager_id
    body = {
        "language": f"languageConstants/{request.language_id}",
        "geoTargetConstants": [f"geoTargetConstants/{code}" for code in request.location_ids],
        "keywordPlanNetwork": "GOOGLE_SEARCH", **parameters,
    }
    return google_json(client, "POST", f"{ADS_API}/{request.customer_id}:{method}", headers=headers, body=body)


def keyword_ideas(client: httpx.Client, request: KeywordRequest, token: str, developer_token: str | None) -> dict:
    if request.keywords and request.url:
        seed = {"keywordAndUrlSeed": {"keywords": request.keywords, "url": str(request.url)}}
    elif request.keywords:
        seed = {"keywordSeed": {"keywords": request.keywords}}
    else:
        seed = {"urlSeed": {"url": str(request.url)}}
    response = keyword_report(client, request, token, developer_token, "generateKeywordIdeas", {
        "includeAdultKeywords": False, "pageSize": request.limit, **seed,
    })
    try:
        report = KeywordResponse.model_validate(response)
        if len(report.results) > request.limit:
            raise ValueError("Extra keyword ideas.")
    except ValueError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected Keyword Planner results.") from exc
    return {
        "status": "ok", "source": "google_ads_keyword_planner", "metrics_scope": "historical_estimates",
        "more_results_available": bool(report.nextPageToken),
        "ideas": [{"keyword": item.text, "metrics": item.keywordIdeaMetrics.model_dump(exclude_none=True)
                   if item.keywordIdeaMetrics else None} for item in report.results],
    }


def keyword_history(client: httpx.Client, request: KeywordHistoryRequest, token: str, developer_token: str | None) -> dict:
    response = keyword_report(client, request, token, developer_token, "generateKeywordHistoricalMetrics",
                              {"keywords": request.keywords, "includeAdultKeywords": False})
    requested = {keyword.casefold(): keyword for keyword in request.keywords}
    pending = requested.copy()
    groups = []
    try:
        for item in KeywordHistoryResponse.model_validate(response).results:
            terms = {term.casefold() for term in (item.text, *item.closeVariants)}
            matching_keys = [key for key in requested if key in terms]
            if not matching_keys or any(key not in pending for key in matching_keys):
                raise ValueError("Unexpected or overlapping keyword group.")
            matched = [pending.pop(key) for key in matching_keys]
            groups.append({"keyword": item.text, "requested_keywords": matched, "close_variants": item.closeVariants,
                           "metrics": item.keywordMetrics.model_dump(exclude_none=True) if item.keywordMetrics else None})
    except ValueError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned unexpected historical keyword metrics.") from exc
    return {
        "status": "ok", "source": "google_ads_keyword_planner", "metrics_scope": "historical_estimates",
        "language_id": request.language_id, "location_ids": request.location_ids, "network": "GOOGLE_SEARCH",
        "keyword_groups": groups, "keywords_without_result": list(pending.values()),
    }
