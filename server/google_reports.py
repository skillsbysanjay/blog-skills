"""Bounded requests and parsed responses for Google's read-only reporting APIs."""

from datetime import date, datetime, timezone
import json
from typing import Annotated, Any, Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, ValidationError, model_validator

from server.delivery_core import DeliveryError


SEARCH_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
SEARCH_API = "https://www.googleapis.com/webmasters/v3/sites"
INSPECTION_API = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
GA4_SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
GA4_API = "https://analyticsdata.googleapis.com/v1beta/properties"
RESPONSE_LIMIT = 2_000_000
Count = Annotated[int, Field(ge=0, le=10**12)]
Page = Annotated[str, Field(min_length=1, max_length=2048)]


def _search_property(value: str) -> str:
    if any(char.isspace() or ord(char) < 32 or char == "\\" for char in value):
        raise ValueError("Use the property identifier as shown in Search Console.")
    if value.startswith("sc-domain:"):
        domain = value.removeprefix("sc-domain:")
        if domain and all(label and label.strip("-") == label and all(c.isalnum() or c == "-" for c in label)
                          for label in domain.split(".")):
            return value
    else:
        parts = urlsplit(value)
        if (parts.scheme in {"https", "http"} and parts.hostname and parts.username is None
                and not parts.query and not parts.fragment and parts.path.endswith("/")):
            _ = parts.port
            return value
    raise ValueError("Use a Search Console domain property or an absolute URL-prefix property ending in a slash.")


SearchProperty = Annotated[str, Field(min_length=1, max_length=512), AfterValidator(_search_property)]


class GoogleReportError(DeliveryError):
    def __init__(self, status: str, message: str):
        super().__init__(message)
        self.status = status


class ReportWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: date
    end: date
    limit: Annotated[int, Field(ge=1, le=500)] = 100
    offset: Annotated[int, Field(ge=0, le=20_000)] = 0

    @model_validator(mode="after")
    def ordered_dates(self):
        if not 0 <= (self.end - self.start).days < 366:
            raise ValueError("Use an inclusive start and end date spanning up to 366 days.")
        return self


class SearchReportRequest(ReportWindow):
    property: SearchProperty
    search_type: Literal["web", "image", "video", "news", "discover", "googleNews"] = "web"
    dimension: Literal["page", "query"] = "page"

    @model_validator(mode="after")
    def supported_dimension(self):
        if self.dimension == "query" and self.search_type in {"discover", "googleNews"}:
            raise ValueError("Use the page dimension for Discover or Google News.")
        return self

class InspectURLRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    property: SearchProperty
    url: HttpUrl

    @model_validator(mode="after")
    def within_property(self):
        if self.url.username is not None or self.url.password is not None or self.url.fragment is not None:
            raise ValueError("Use a URL without credentials or a fragment.")
        if self.property.startswith("sc-domain:"):
            domain = self.property.removeprefix("sc-domain:").encode("idna").decode("ascii").lower()
            host = self.url.host
            matches = host == domain or host.endswith("." + domain)
        else:
            prefix = HttpUrl(self.property)
            matches = (self.url.scheme, self.url.host, self.url.port) == (prefix.scheme, prefix.host, prefix.port)
            matches = matches and self.url.path.startswith(prefix.path)
        if not matches:
            raise ValueError("The inspected URL must be within the selected Search Console property.")
        return self


class IndexStatus(BaseModel):
    verdict: str | None = None
    coverageState: str | None = None
    robotsTxtState: str | None = None
    indexingState: str | None = None
    lastCrawlTime: str | None = None
    pageFetchState: str | None = None
    googleCanonical: Page | None = None
    userCanonical: Page | None = None
    crawledAs: str | None = None


class InspectionResult(BaseModel):
    indexStatusResult: IndexStatus | None = None
    inspectionResultLink: Page | None = None


class InspectionResponse(BaseModel):
    inspectionResult: InspectionResult


class SearchRow(BaseModel):
    keys: Annotated[list[Page], Field(min_length=1, max_length=1)]
    clicks: Count
    impressions: Count
    ctr: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    position: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class SearchResponse(BaseModel):
    rows: Annotated[list[SearchRow], Field(max_length=500)] = Field(default_factory=list)
    responseAggregationType: str | None = None


class GA4ReportRequest(ReportWindow):
    property: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]
    channel: Literal["all", "organic_search"] = "all"


class GA4Name(BaseModel):
    name: str


class GA4DimensionValue(BaseModel):
    value: Page


class GA4MetricValue(BaseModel):
    value: Count


class GA4Row(BaseModel):
    dimensionValues: Annotated[list[GA4DimensionValue], Field(min_length=1, max_length=1)]
    metricValues: Annotated[list[GA4MetricValue], Field(min_length=1, max_length=1)]


class GA4QuotaCounter(BaseModel):
    consumed: Count | None = None
    remaining: Count | None = None


class GA4Quota(BaseModel):
    tokensPerDay: GA4QuotaCounter | None = None
    tokensPerHour: GA4QuotaCounter | None = None
    tokensPerProjectPerHour: GA4QuotaCounter | None = None
    concurrentRequests: GA4QuotaCounter | None = None
    serverErrorsPerProjectPerHour: GA4QuotaCounter | None = None
    potentiallyThresholdedRequestsPerHour: GA4QuotaCounter | None = None


class GA4Coverage(BaseModel):
    subjectToThresholding: bool = False
    dataLossFromOtherRow: bool = False
    samplingMetadatas: list[dict[str, Count]] = Field(default_factory=list)
    timeZone: Annotated[str, Field(max_length=100)] | None = None


class GA4Response(BaseModel):
    rowCount: Count = 0
    dimensionHeaders: list[GA4Name] = Field(default_factory=list)
    metricHeaders: list[GA4Name] = Field(default_factory=list)
    rows: Annotated[list[GA4Row], Field(max_length=500)] = Field(default_factory=list)
    metadata: GA4Coverage = Field(default_factory=GA4Coverage)
    propertyQuota: GA4Quota | None = None


def google_json(client: httpx.Client, method: str, url: str, *, headers: dict[str, str],
                body: dict[str, Any] | None = None, params: dict[str, str] | None = None,
                size_limit: int = RESPONSE_LIMIT, timeout: float = 12.0) -> Any:
    try:
        with client.stream(method, url, headers=headers, json=body, params=params,
                           follow_redirects=False, timeout=timeout) as response:
            if response.status_code in (401, 403):
                if response.status_code == 401:
                    raise GoogleReportError("google_reauthorization_required", "Google rejected the authorization. Reconnect this provider.")
                raise GoogleReportError("google_access_denied", "Google denied the request. Check API access, property permissions and quotas.")
            if response.status_code == 429:
                raise GoogleReportError("google_quota_limited", "Google rejected this request due to a rate or quota limit.")
            if response.status_code == 404:
                raise GoogleReportError("google_not_found", "Google did not return a record for the request.")
            if response.status_code != 200:
                raise GoogleReportError("google_request_failed", f"The reporting API returned HTTP {response.status_code}.")
            data = bytearray()
            for chunk in response.iter_bytes(chunk_size=16_384):
                data += chunk
                if len(data) > size_limit:
                    raise GoogleReportError("google_invalid_response", "The Google report exceeded the response size limit.")
        return json.loads(data)
    except (httpx.HTTPError, TimeoutError) as exc:
        raise GoogleReportError("google_unavailable", "The Google reporting API could not be reached.") from exc
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, GoogleReportError):
            raise
        raise GoogleReportError("google_invalid_response", "Google returned a malformed report.") from exc


def _post(client: httpx.Client, url: str, token: str, body: dict[str, Any]) -> Any:
    return google_json(client, "POST", url, headers={"Authorization": f"Bearer {token}"}, body=body)


def search_report(client: httpx.Client, request: SearchReportRequest, token: str) -> dict[str, Any]:
    body = {
        "startDate": request.start.isoformat(), "endDate": request.end.isoformat(),
        "dimensions": [request.dimension], "type": request.search_type, "dataState": "final",
        "aggregationType": "byProperty" if request.dimension == "query" else "byPage",
        "rowLimit": request.limit, "startRow": request.offset,
    }
    payload = _post(client, f"{SEARCH_API}/{quote(request.property, safe='')}/searchAnalytics/query", token, body)
    try:
        report = SearchResponse.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected Search Console report.") from exc
    if len(report.rows) > request.limit:
        raise GoogleReportError("google_invalid_response", "Google returned more rows than requested.")
    return {
        "status": "ok", "provider": "search-console", "range": request.model_dump(mode="json"),
        "aggregation": report.responseAggregationType,
        "coverage": "bounded_google_rows",
        "next_offset": request.offset + request.limit if len(report.rows) == request.limit
        and request.offset + request.limit <= 20_000 else None,
        "rows": [{request.dimension: item.keys[0], "clicks": item.clicks, "impressions": item.impressions,
                  "ctr": item.ctr, "position": item.position} for item in report.rows],
    }


def inspect_indexed_url(client: httpx.Client, request: InspectURLRequest, token: str) -> dict[str, Any]:
    payload = _post(client, INSPECTION_API, token, {"siteUrl": request.property, "inspectionUrl": str(request.url)})
    try:
        report = InspectionResponse.model_validate(payload).inspectionResult
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected URL Inspection response.") from exc
    return {
        "status": "ok" if report.indexStatusResult is not None else "google_index_status_unavailable",
        "provider": "search-console", "scope": "google_indexed_version",
        "request": request.model_dump(mode="json"), "result": report.model_dump(exclude_none=True),
    }


def ga4_report(client: httpx.Client, request: GA4ReportRequest, token: str) -> dict[str, Any]:
    dimension = "landingPagePlusQueryString"
    body = {
        "dateRanges": [{"startDate": request.start.isoformat(), "endDate": request.end.isoformat()}],
        "dimensions": [{"name": dimension}], "metrics": [{"name": "sessions"}],
        "orderBys": [{"metric": {"metricName": "sessions"}, "desc": True},
                     {"dimension": {"dimensionName": dimension}, "desc": False}],
        "limit": str(request.limit), "offset": str(request.offset), "returnPropertyQuota": True,
    }
    if request.channel == "organic_search":
        body["dimensionFilter"] = {"filter": {
            "fieldName": "sessionDefaultChannelGroup",
            "stringFilter": {"matchType": "EXACT", "value": "Organic Search", "caseSensitive": True},
        }}
    payload = _post(client, f"{GA4_API}/{request.property}:runReport", token, body)
    try:
        report = GA4Response.model_validate(payload)
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected GA4 report.") from exc
    if (
        len(report.rows) > request.limit or len(report.rows) > report.rowCount
        or (report.rows and ([item.name for item in report.dimensionHeaders] != [dimension]
                             or [item.name for item in report.metricHeaders] != ["sessions"]))
    ):
        raise GoogleReportError("google_invalid_response", "The GA4 report dimensions, metrics or row count differ from the request.")
    rows = []
    unassigned = {"(not set)": 0, "(other)": 0}
    for item in report.rows:
        path = item.dimensionValues[0].value
        count = item.metricValues[0].value
        if path in unassigned:
            unassigned[path] += count
        else:
            rows.append({"landing_page": path, "sessions": count})
    end = request.offset + len(report.rows)
    quota = report.propertyQuota.model_dump(exclude_none=True) if report.propertyQuota else None
    return {
        "status": "ok", "provider": "ga4", "range": request.model_dump(mode="json"),
        "coverage": report.metadata.model_dump(exclude_none=True),
        "quota": quota,
        "quota_observed_at": datetime.now(timezone.utc).isoformat() if quota and any(quota.values()) else None,
        "provider_row_count": report.rowCount,
        "next_offset": end if report.rows and end < report.rowCount and end <= 20_000 else None,
        "unassigned_sessions_on_page": unassigned,
        "rows": rows,
    }
