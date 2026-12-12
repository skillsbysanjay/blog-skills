"""Create a private Google performance report from supplied connector results."""

from collections import Counter
from datetime import date
from html import escape
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import BaseModel, ConfigDict, Field, model_validator

from scripts.blog_render import _render_pdf
from server.chart_export import ChartRequest, export_chart
from server.delivery_core import DeliveryError, json_bytes
from server.delivery_worker import read_limited, run_process
from server.google_performance import LAB_METRICS, CRUX_METRICS, LabAudit, Metric, PublicURL
from server.google_reports import Count, GA4ReportRequest, IndexStatus, InspectURLRequest, InspectionResult, Page, SearchReportRequest
from server.process_env import prepare_python_command


ReportType = Literal["cwv-audit", "gsc-performance", "indexation", "full"]
SECTIONS = {
    "cwv-audit": ("lighthouse", "crux"),
    "gsc-performance": ("search_console",),
    "indexation": ("inspections",),
    "full": ("lighthouse", "crux", "search_console", "analytics", "inspections"),
}
LABELS = {"lighthouse": "Lighthouse lab measurements", "crux": "CrUX field measurements",
          "search_console": "Search Console search performance", "analytics": "GA4 landing-page sessions",
          "inspections": "Google URL Inspection"}
REPORT_LIMIT = 4 * 1024 * 1024
Text = Annotated[str, Field(min_length=1, max_length=160)]


class SearchEntry(BaseModel):
    page: Page | None = None
    query: Page | None = None
    clicks: Count
    impressions: Count
    ctr: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    position: Metric


class SearchEvidence(BaseModel):
    status: Literal["ok"]
    provider: Literal["search-console"]
    range: SearchReportRequest
    coverage: Literal["bounded_google_rows"]
    aggregation: Text | None = None
    next_offset: Count | None = None
    rows: list[SearchEntry] = Field(max_length=500)

    @model_validator(mode="after")
    def check_dimension(self):
        expected = self.range.dimension
        other = "query" if expected == "page" else "page"
        if any(getattr(row, expected) is None or getattr(row, other) is not None for row in self.rows):
            raise ValueError("Search Console rows must match the reported page or query dimension.")
        return self


class AnalyticsEntry(BaseModel):
    landing_page: Page
    sessions: Count


class AnalyticsCoverage(BaseModel):
    subjectToThresholding: bool | None = None
    dataLossFromOtherRow: bool | None = None
    samplingMetadatas: list[dict[str, Count]] | None = Field(default=None, max_length=20)
    timeZone: Text | None = None


class AnalyticsEvidence(BaseModel):
    status: Literal["ok"]
    provider: Literal["ga4"]
    range: GA4ReportRequest
    coverage: AnalyticsCoverage
    provider_row_count: Count
    next_offset: Count | None = None
    unassigned_sessions_on_page: dict[Literal["(not set)", "(other)"], Count]
    rows: list[AnalyticsEntry] = Field(max_length=500)


class LighthouseEvidence(BaseModel):
    status: Literal["ok", "google_lab_unavailable"]
    source: Literal["lighthouse_lab"]
    requested_url: PublicURL
    strategy: Literal["mobile", "desktop"]
    final_url: Page | None = None
    lighthouse_version: Text | None = None
    fetch_time: Text | None = None
    performance_score: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] | None = None
    metrics: dict[Text, LabAudit] = Field(max_length=len(LAB_METRICS))


class FieldPeriod(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered_dates(self):
        if self.end < self.start:
            raise ValueError("CrUX collection periods must use ordered dates.")
        return self


class FieldMetric(BaseModel):
    p75: list[Metric | None] = Field(max_length=40)
    unit: Literal["unitless", "ms"]


class FieldEvidence(BaseModel):
    status: Literal["ok", "no_field_record"]
    source: Literal["crux_field"]
    granularity: Literal["page", "origin"]
    requested_url: PublicURL
    effective_url: Page | None = None
    device: Literal["all", "PHONE", "DESKTOP", "TABLET"]
    periods: list[FieldPeriod] = Field(max_length=40)
    metrics: dict[Text, FieldMetric] = Field(max_length=len(CRUX_METRICS))

    @model_validator(mode="after")
    def check_periods(self):
        if any(len(metric.p75) != len(self.periods) for metric in self.metrics.values()):
            raise ValueError("CrUX percentiles must align with the supplied field periods.")
        if self.status == "no_field_record" and (self.periods or self.metrics):
            raise ValueError("A missing CrUX record cannot contain measurements.")
        return self


class InspectionEvidence(BaseModel):
    status: Literal["ok", "google_index_status_unavailable"]
    provider: Literal["search-console"]
    scope: Literal["google_indexed_version"]
    request: InspectURLRequest
    result: InspectionResult


class PerformanceReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Text
    report_type: ReportType = "full"
    include_pdf: bool = True
    lighthouse: list[LighthouseEvidence] = Field(default_factory=list, max_length=8)
    crux: list[FieldEvidence] = Field(default_factory=list, max_length=8)
    search_console: list[SearchEvidence] = Field(default_factory=list, max_length=4)
    analytics: list[AnalyticsEvidence] = Field(default_factory=list, max_length=4)
    inspections: list[InspectionEvidence] = Field(default_factory=list, max_length=25)

    @model_validator(mode="after")
    def relevant_evidence(self):
        selected = SECTIONS[self.report_type]
        if any(getattr(self, section) for section in LABELS if section not in selected):
            raise ValueError("Use a report type that includes all supplied evidence.")
        if not any(getattr(self, section) for section in selected):
            raise ValueError("Supply at least one connector result for the selected report type.")
        return self


def display(value) -> str:
    return "Unavailable" if value is None else escape(str(value), quote=True)


def table(caption: str, columns: tuple[str, ...], rows) -> str:
    header = "".join(f'<th scope="col">{escape(column)}</th>' for column in columns)
    body = ["<tr>" + "".join(f"<td>{display(value)}</td>" for value in row) + "</tr>" for row in rows]
    if not body:
        return f"<p>{escape(caption)}. The supplied result contains no rows.</p>"
    return f"<table><caption>{escape(caption)}</caption><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def chart(number: int, name: str, unit: str, rows, source: str) -> str:
    data = [{"label": f"{index}. {label[:19] + '…' if len(label) > 20 else label}", "value": value}
            for index, (label, value) in enumerate(sorted(rows, key=lambda row: row[1], reverse=True)[:8], 1)]
    if not data or not any(point["value"] for point in data):
        return ""
    request = ChartRequest.model_validate({"id": f"report-chart-{number}", "type": "lollipop", "title": name,
                                           "unit": unit, "source": {"title": source}, "data": data})
    return export_chart(request)["content"]


def search_section(item: SearchEvidence, index: int) -> str:
    scope = item.range
    pairs = [(getattr(row, scope.dimension), row.clicks) for row in item.rows]
    return (
        f"<h3>{display(scope.property)}</h3><p>{scope.start} to {scope.end} · {scope.search_type} · "
        f"{scope.dimension} · Aggregation {display(item.aggregation)} · Row offset {scope.offset} · "
        f"Next offset {display(item.next_offset)}.</p><p>These are bounded Search Console rows. "
        "They may omit queries or pages and cannot establish property totals.</p>"
        + chart(index, f"Top supplied {scope.dimension} rows by clicks", "Clicks", pairs, "Google Search Console")
        + table("Supplied Search Console rows", (scope.dimension.title(), "Clicks", "Impressions", "CTR (%)", "Average position"),
                ((label, row.clicks, row.impressions, f"{100 * row.ctr:.2f}", row.position)
                 for (label, _), row in zip(pairs, item.rows, strict=True)))
    )


def analytics_section(item: AnalyticsEvidence, index: int) -> str:
    scope = item.range
    quality = item.coverage
    rows = [(row.landing_page, row.sessions) for row in item.rows]
    return (
        f"<h3>Property {display(scope.property)}</h3><p>{scope.start} to {scope.end} · {scope.channel} · "
        f"Time zone {display(quality.timeZone)} · Row offset {scope.offset} · Provider row count {item.provider_row_count} · "
        f"Next offset {display(item.next_offset)}.</p>"
        + table("GA4 coverage", ("Check", "Value"), (
            ("Subject to thresholding", quality.subjectToThresholding), ("Data loss from (other)", quality.dataLossFromOtherRow),
            ("Sampling entries", len(quality.samplingMetadatas) if quality.samplingMetadatas is not None else None),
            *item.unassigned_sessions_on_page.items(),
        ))
        + chart(index + 10, "Top supplied landing pages by sessions", "Sessions", rows, "Google Analytics 4")
        + table("Supplied GA4 rows", ("Landing page", "Sessions"), rows)
    )


def lighthouse_section(item: LighthouseEvidence) -> str:
    lines = [("Lighthouse version", item.lighthouse_version, "—"), ("Fetched", item.fetch_time, "—"),
             ("Final URL", item.final_url, "—")]
    if item.status == "ok":
        score = item.performance_score
        lines.append(("Performance score", f"{score * 100:.1f}" if score is not None else None, "out of 100"))
        lines.extend((name, item.metrics[name].numericValue, item.metrics[name].numericUnit)
                     for name in LAB_METRICS if name in item.metrics)
    status = "Lab result available." if item.status == "ok" else "Lab result unavailable."
    return (f"<h3>{display(item.requested_url)} · {item.strategy}</h3><p>{status}</p>"
            + table("Lab measurements", ("Measurement", "Value", "Unit"), lines))


def field_section(item: FieldEvidence, index: int) -> str:
    status = "Field record available." if item.status == "ok" else "No field record was returned for this scope."
    header = (f"<h3>{display(item.requested_url)} · {item.granularity} · {item.device}</h3>"
              f"<p>{status} Matched URL: {display(item.effective_url)}.</p>")
    rows = ((period.start, period.end, key, value, item.metrics[key].unit)
            for i, period in enumerate(item.periods) for key in CRUX_METRICS if key in item.metrics
            for value in (item.metrics[key].p75[i],))
    charts = []
    for position, key in enumerate(CRUX_METRICS):
        if key not in item.metrics:
            continue
        metric = item.metrics[key]
        points = sorted(zip((period.end for period in item.periods), metric.p75, strict=True), key=lambda point: point[0])[-8:]
        if len(points) < 2 or any(value is None for _, value in points) or len({end for end, _ in points}) != len(points):
            continue
        request = ChartRequest.model_validate({
            "id": f"report-chart-{30 + index * len(CRUX_METRICS) + position}", "type": "line",
            "title": f"{key.replace('_', ' ').capitalize()} p75 by period end", "unit": metric.unit,
            "source": {"title": "Chrome UX Report"},
            "data": [{"label": end.isoformat(), "value": value} for end, value in points],
        })
        charts.append(export_chart(request)["content"])
    return (header + "".join(charts)
            + table("Field measurements at the 75th percentile", ("Start", "End", "Metric", "Value", "Unit"), rows))


def inspection_section(items: list[InspectionEvidence]) -> str:
    verdicts = Counter()
    sections = []
    for item in items:
        state = item.result.indexStatusResult or IndexStatus()
        verdicts[state.verdict or "Unavailable"] += 1
        sections.append(f"<h3>{display(item.request.url)}</h3>" + table("Indexed-version check", ("Check", "Value"), (
            ("Property", item.request.property), ("Result", item.status), ("Verdict", state.verdict),
            ("Coverage", state.coverageState), ("Last crawl", state.lastCrawlTime),
            ("Google canonical", state.googleCanonical), ("User canonical", state.userCanonical),
            ("Indexing", state.indexingState), ("Robots", state.robotsTxtState),
        )))
    return ("<p>Each inspection describes Google's indexed version for one requested URL.</p>"
            + chart(60, "Verdicts in the supplied inspections", "Inspection results", verdicts.items(), "Google URL Inspection")
            + "".join(sections))


def report_html(report: PerformanceReport) -> str:
    sections = {"lighthouse": lambda: (lighthouse_section(item) for item in report.lighthouse),
                "crux": lambda: (field_section(item, i) for i, item in enumerate(report.crux)),
                "search_console": lambda: (search_section(item, i) for i, item in enumerate(report.search_console)),
                "analytics": lambda: (analytics_section(item, i) for i, item in enumerate(report.analytics)),
                "inspections": lambda: (inspection_section(report.inspections),)}
    body = []
    for section in SECTIONS[report.report_type]:
        content = "".join(sections[section]()) if getattr(report, section) else "<p>Unavailable. No result was supplied.</p>"
        body.append(f"<section><h2>{LABELS[section]}</h2>{content}</section>")
    title = display(report.title)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="robots" content="noindex">'
            f'<title>{title}</title><style>body{{font:11pt system-ui,sans-serif;color:#182236;margin:2rem;}}'
            'h2,h3{break-after:avoid;overflow-wrap:anywhere} table{width:100%;border-collapse:collapse;margin:1em 0;}'
            'caption{text-align:left;font-weight:bold;padding:.4em} th,td{text-align:left;border:1px solid #b6c1d2;'
            'padding:.35em;overflow-wrap:anywhere} th{background:#e8eef8} tr{break-inside:avoid} figure{break-inside:avoid}'
            f'svg{{max-width:100%;height:auto}}</style><main><h1>{title}</h1>'
            '<p>Prepared from supplied Google connector results. Source scopes remain separate.</p>'
            f'{"".join(body)}</main></html>')


def build_report(report: PerformanceReport, directory: Path) -> Path:
    html = directory / "google-performance.html"
    pdf = directory / "google-performance.pdf"
    html.write_text(report_html(report), encoding="utf-8")
    pdf_ready = report.include_pdf and _render_pdf(html, pdf, "playwright")
    result = directory / "report.zip"
    with ZipFile(result, "w", ZIP_DEFLATED) as archive:
        archive.write(html, html.name)
        if pdf_ready:
            archive.write(pdf, pdf.name)
    return result


def run_report_worker(report: PerformanceReport) -> tuple[bytes, bool]:
    payload = json_bytes(report.model_dump(mode="json"))
    if len(payload) > REPORT_LIMIT:
        raise DeliveryError("The supplied performance results exceed the report size limit.")
    try:
        with TemporaryDirectory(prefix="blog-google-report-") as temporary:
            directory = Path(temporary)
            environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("BLOG_")}
            command = prepare_python_command([sys.executable, "-m", "server.google_report_export", temporary], environment)
            if run_process(command, payload, environment, 90) != 0:
                raise DeliveryError("The performance report could not render.")
            archive = read_limited(directory / "report.zip", REPORT_LIMIT)
            with ZipFile(BytesIO(archive)) as bundle:
                return archive, "google-performance.pdf" in bundle.namelist()
    except subprocess.TimeoutExpired as exc:
        raise DeliveryError("The performance report exceeded the rendering time limit.") from exc


if __name__ == "__main__":
    data = sys.stdin.buffer.read(REPORT_LIMIT + 1)
    if len(data) > REPORT_LIMIT:
        sys.exit(1)
    build_report(PerformanceReport.model_validate_json(data), Path(sys.argv[1]))
