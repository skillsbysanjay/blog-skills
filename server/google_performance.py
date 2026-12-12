"""Fetch PageSpeed lab measurements and CrUX field measurements for public URLs."""

from datetime import date
from ipaddress import ip_address
from typing import Annotated, Any, Literal

import httpx
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl, TypeAdapter, ValidationError, model_validator

from server.google_reports import GoogleReportError, google_json


PAGESPEED_API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
CRUX_API = "https://chromeuxreport.googleapis.com/v1/records"
CRUX_METRICS = ("largest_contentful_paint", "interaction_to_next_paint", "cumulative_layout_shift")
LAB_METRICS = ("largest-contentful-paint", "first-contentful-paint", "total-blocking-time",
               "speed-index", "cumulative-layout-shift")
Metric = Annotated[float, Field(ge=0, allow_inf_nan=False)]
METRIC_ADAPTER = TypeAdapter(Metric)


def _public_url(value: HttpUrl) -> HttpUrl:
    host = value.host.removesuffix(".")
    if value.username is not None or value.password is not None or value.fragment is not None or value.query is not None:
        raise ValueError("Supply a public URL without credentials, query parameters or a fragment.")
    try:
        ip_address(host.strip("[]"))
    except ValueError:
        if "." in host and not host.endswith((".localhost", ".local", ".internal", ".test", ".invalid")):
            return value
    raise ValueError("Use a public website hostname.")


PublicURL = Annotated[HttpUrl, AfterValidator(_public_url)]


class PageSpeedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: PublicURL
    strategy: Literal["mobile", "desktop"] = "mobile"


class CruxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: PublicURL
    granularity: Literal["page", "origin"] = "page"
    device: Literal["PHONE", "DESKTOP", "TABLET"] | None = None
    history_weeks: Annotated[int, Field(ge=1, le=40)] | None = None

    @model_validator(mode="after")
    def origin_url(self):
        if self.granularity == "origin" and self.url.path != "/":
            raise ValueError("Supply the site origin without a page path for origin-level CrUX data.")
        return self


class LabCategory(BaseModel):
    score: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None


class LabAudit(BaseModel):
    numericValue: Metric | None = None
    numericUnit: str | None = None


class LighthouseResult(BaseModel):
    finalDisplayedUrl: str | None = None
    lighthouseVersion: str | None = None
    fetchTime: str | None = None
    categories: dict[str, LabCategory] = Field(default_factory=dict)
    audits: dict[str, Any] = Field(default_factory=dict)
    runtimeError: dict[str, Any] | None = None


class PageSpeedResponse(BaseModel):
    lighthouseResult: LighthouseResult


def pagespeed(client: httpx.Client, request: PageSpeedRequest, key: str) -> dict[str, Any]:
    payload = google_json(
        client, "GET", PAGESPEED_API, headers={"x-goog-api-key": key},
        params={"url": str(request.url), "strategy": request.strategy, "category": "performance"},
        size_limit=12_000_000, timeout=75,
    )
    try:
        report = PageSpeedResponse.model_validate(payload).lighthouseResult
        if report.runtimeError is not None:
            raise GoogleReportError("google_lab_unavailable", "Lighthouse could not finish the requested run.")
        metrics = {
            name: LabAudit.model_validate(report.audits[name]).model_dump(exclude_none=True)
            for name in LAB_METRICS if name in report.audits
        }
    except ValidationError as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected PageSpeed report.") from exc
    performance = report.categories.get("performance")
    return {
        "status": "ok" if performance and performance.score is not None else "google_lab_unavailable",
        "source": "lighthouse_lab", "strategy": request.strategy, "requested_url": str(request.url),
        "final_url": report.finalDisplayedUrl, "lighthouse_version": report.lighthouseVersion,
        "fetch_time": report.fetchTime, "performance_score": performance.score if performance else None,
        "metrics": metrics,
    }


class CruxDate(BaseModel):
    year: int
    month: int
    day: int

    def iso(self) -> str:
        return date(self.year, self.month, self.day).isoformat()


class CruxPeriod(BaseModel):
    firstDate: CruxDate
    lastDate: CruxDate


def _percentile(value: Any) -> float | None:
    if value in (None, "NaN"):
        return None
    return METRIC_ADAPTER.validate_python(value)


def _periods(record: dict, history_weeks: int | None) -> list[CruxPeriod]:
    if history_weeks is None:
        return [CruxPeriod.model_validate(record["collectionPeriod"])]
    raw = record["collectionPeriods"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= history_weeks:
        raise ValueError("Unexpected CrUX history window.")
    return [CruxPeriod.model_validate(item) for item in raw]


def crux(client: httpx.Client, request: CruxRequest, key: str) -> dict[str, Any]:
    history = request.history_weeks is not None
    method = "queryHistoryRecord" if history else "queryRecord"
    dimension = "origin" if request.granularity == "origin" else "url"
    url = str(request.url).removesuffix("/") if dimension == "origin" else str(request.url)
    body = {dimension: url, "metrics": list(CRUX_METRICS)}
    if request.device:
        body["formFactor"] = request.device
    if history:
        body["collectionPeriodCount"] = request.history_weeks
    context = {"source": "crux_field", "granularity": request.granularity,
               "requested_url": url, "device": request.device or "all"}
    try:
        payload = google_json(client, "POST", f"{CRUX_API}:{method}", headers={"x-goog-api-key": key}, body=body)
    except GoogleReportError as exc:
        if exc.status == "google_not_found":
            return {**context, "status": "no_field_record", "periods": [], "metrics": {}}
        raise
    try:
        record = payload["record"]
        periods = [{"start": period.firstDate.iso(), "end": period.lastDate.iso()}
                   for period in _periods(record, request.history_weeks)]
        metrics = {}
        for name in CRUX_METRICS:
            metric = record["metrics"].get(name)
            if metric is None:
                continue
            if history:
                data = metric["percentilesTimeseries"]["p75s"]
                if not isinstance(data, list) or len(data) != len(periods):
                    raise ValueError("Mismatched CrUX history.")
            else:
                data = [metric["percentiles"]["p75"]]
            metrics[name] = {"p75": [_percentile(value) for value in data],
                             "unit": "unitless" if name == "cumulative_layout_shift" else "ms"}
        key = record["key"]
        effective_url = key[dimension]
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise GoogleReportError("google_invalid_response", "Google returned an unexpected CrUX report.") from exc
    return {**context, "status": "ok", "effective_url": effective_url, "periods": periods, "metrics": metrics}
