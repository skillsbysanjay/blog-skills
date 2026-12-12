"""Normalize supplied Search Console and GA4 exports without contacting Google."""

from collections.abc import Iterator
import csv
from io import StringIO
import json
import re
from typing import Any, Literal

from server.delivery_core import DeliveryError
from server.site_audit import inventory_url, site_origin


AnalyticsProvider = Literal["search-console", "ga4"]
AnalyticsFormat = Literal["csv", "json"]
MAX_EXPORT_LENGTH = 750_000
MAX_EXPORT_ROWS = 5_000
COUNT_FORMAT = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)", re.ASCII)
CSV_FIELDS = {
    "search-console": {"page": ("top pages", "page", "url"), "clicks": ("clicks",), "impressions": ("impressions",)},
    "ga4": {"page": ("landing page", "landing page + query string", "landingpage", "landingpageplusquerystring"),
            "sessions": ("sessions",)},
}


def _column_map(headers: list[str], provider: AnalyticsProvider) -> dict[str, int]:
    normalized = [" ".join(header.casefold().split()) for header in headers]
    fields = {}
    for field, names in CSV_FIELDS[provider].items():
        indexes = [index for index, name in enumerate(normalized) if name in names]
        if len(indexes) != 1:
            raise DeliveryError(f"The export needs exactly one {field} column. Use an English-language page totals export.")
        fields[field] = indexes[0]
    return fields


def _csv_rows(text: str, provider: AnalyticsProvider) -> Iterator[tuple[int, dict[str, str]]]:
    reader = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        for header in reader:
            if header and not header[0].lstrip().startswith("#") and any(cell.strip() for cell in header):
                break
        else:
            raise DeliveryError("The export contains no CSV header.")
        columns = _column_map(header, provider)
        for row in reader:
            if not row or not any(cell.strip() for cell in row):
                continue
            if len(row) != len(header):
                raise DeliveryError(f"CSV line {reader.line_num} has a different number of columns from the header.")
            yield reader.line_num, {field: row[index] for field, index in columns.items()}
    except csv.Error as exc:
        raise DeliveryError(f"Malformed CSV on line {reader.line_num}.") from exc


def _json_rows(text: str, provider: AnalyticsProvider) -> Iterator[tuple[int, dict[str, Any]]]:
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise DeliveryError("The export is not valid JSON.") from exc
    rows = value.get("rows") if isinstance(value, dict) else value
    if not isinstance(rows, list):
        raise DeliveryError("Supply a JSON row list or an object containing a rows list.")
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise DeliveryError(f"JSON row {number} must be an object.")
        if provider == "search-console" and "page" not in row and isinstance(keys := row.get("keys"), list):
            if len(keys) != 1:
                raise DeliveryError(f"JSON row {number} must use the page dimension alone.")
            row = {**row, "page": keys[0]}
        yield number, row


def _count(value: Any, metric: str, number: int) -> int:
    if isinstance(value, str):
        value = value.strip()
        if len(value) <= 20 and COUNT_FORMAT.fullmatch(value):
            value = int(value.replace(",", ""))
    if type(value) is not int or not 0 <= value <= 10**12:
        raise DeliveryError(f"Row {number} needs a nonnegative whole-number {metric} value.")
    return value


def parse_analytics_export(origin: str, provider: AnalyticsProvider, file_format: AnalyticsFormat,
                           text: str) -> dict[str, Any]:
    if len(text) > MAX_EXPORT_LENGTH:
        raise DeliveryError("The export is too large. Select a smaller slice in the reporting interface.")
    origin = site_origin(origin)
    text = text.removeprefix("\ufeff")
    source = _csv_rows(text, provider) if file_format == "csv" else _json_rows(text, provider)
    metrics = ("clicks", "impressions") if provider == "search-console" else ("sessions",)
    rows = {}
    excluded = dict.fromkeys(metrics, 0)
    summary_rows = 0
    for index, (number, row) in enumerate(source, 1):
        if index > MAX_EXPORT_ROWS:
            raise DeliveryError("The export exceeds 5,000 rows. Select a smaller slice in the reporting interface.")
        raw_page = row.get("page")
        if not isinstance(raw_page, str) or not raw_page.strip():
            raise DeliveryError(f"Row {number} needs a page or landing path.")
        page = raw_page.strip()
        if provider == "ga4" and page.casefold() in {"total", "grand total"}:
            summary_rows += 1
            continue
        counts = {metric: _count(row.get(metric), metric, number) for metric in metrics}
        if provider == "ga4" and page.casefold() in {"(not set)", "(other)"}:
            for metric in metrics:
                excluded[metric] += counts[metric]
            continue
        url = inventory_url(origin, page)
        if url in rows:
            raise DeliveryError(f"Row {number} repeats a page. Export one total per page without secondary dimensions.")
        rows[url] = {"page": url, **counts}

    return {
        "provider": provider,
        "row_count": len(rows),
        "rows": list(rows.values()),
        "included_totals": {metric: sum(row[metric] for row in rows.values()) for metric in metrics},
        "unassigned_or_other": excluded,
        "skipped_summary_rows": summary_rows,
    }


def export_page(origin: str, provider: AnalyticsProvider, file_format: AnalyticsFormat,
                text: str, offset: int, limit: int) -> dict[str, Any]:
    report = parse_analytics_export(origin, provider, file_format, text)
    end = offset + limit
    report["rows"] = report["rows"][offset:end]
    report["offset"] = offset
    report["next_offset"] = end if end < report["row_count"] else None
    return report
