from io import BytesIO
from zipfile import ZipFile

from bs4 import BeautifulSoup
import pytest
from pydantic import ValidationError

from server.google_report_export import PerformanceReport, build_report, report_html, run_report_worker


@pytest.fixture
def evidence():
    dates = {"start": "2025-04-01", "end": "2025-04-28"}
    return {
        "title": "Performance <audit>",
        "search_console": [{
            "status": "ok", "provider": "search-console", "coverage": "bounded_google_rows",
            "range": {**dates, "property": "sc-domain:example.com", "dimension": "query", "limit": 1},
            "aggregation": "byProperty", "next_offset": 1, "rows": [
                {"query": "</svg><script>alert(1)</script>", "clicks": 2, "impressions": 25, "ctr": .08, "position": 4},
            ],
        }],
        "analytics": [{
            "status": "ok", "provider": "ga4", "range": {**dates, "property": "1234"},
            "coverage": {"subjectToThresholding": True}, "provider_row_count": 2,
            "unassigned_sessions_on_page": {"(not set)": 4}, "rows": [{"landing_page": "/example", "sessions": 7}],
        }],
        "lighthouse": [{
            "status": "ok", "source": "lighthouse_lab", "requested_url": "https://example.com/", "strategy": "mobile",
            "performance_score": .84, "metrics": {"largest-contentful-paint": {"numericValue": 2350, "numericUnit": "millisecond"}},
        }],
        "crux": [{
            "status": "ok", "source": "crux_field", "granularity": "origin", "requested_url": "https://example.com",
            "effective_url": "https://example.com", "device": "PHONE",
            "periods": [{"start": "2025-04-01", "end": "2025-04-28"}, {"start": "2025-04-08", "end": "2025-05-05"}],
            "metrics": {"largest_contentful_paint": {"p75": [2200, 2300], "unit": "ms"},
                        "interaction_to_next_paint": {"p75": [None, 0], "unit": "ms"}},
        }],
        "inspections": [{
            "status": "ok", "provider": "search-console", "scope": "google_indexed_version",
            "request": {"url": "https://example.com/", "property": "sc-domain:example.com"},
            "result": {"indexStatusResult": {"verdict": "PASS", "lastCrawlTime": "2025-04-14T09:00:00Z"}},
        }],
    }


def test_full_report_keeps_scope_and_missing_values_and_escapes_provider_text(evidence):
    markup = report_html(PerformanceReport.model_validate(evidence))
    doc = BeautifulSoup(markup, "html.parser")
    assert doc.h1.get_text() == "Performance <audit>"
    assert doc.script is None and doc.find("img", src=True) is None
    sections = {node.h2.get_text(): node for node in doc.find_all("section")}
    lab = sections["Lighthouse lab measurements"].get_text()
    assert "84.0" in lab and "2350" in lab and "p75" not in lab
    field = sections["CrUX field measurements"]
    assert field.find("svg") and "2300" in field.get_text() and "Unavailable" in field.get_text()
    assert "0.0" in field.get_text()
    search = sections["Search Console search performance"]
    assert search.find("svg") and "Next offset 1" in search.get_text() and "cannot establish property totals" in search.get_text()
    assert "…" in search.find("svg").get_text()
    assert "</svg><script>alert(1)</script>" in search.find("table").get_text()
    assert sections["GA4 landing-page sessions"].find("svg")
    assert "Subject to thresholdingTrue" in sections["GA4 landing-page sessions"].get_text()
    assert "PASS" in sections["Google URL Inspection"].get_text()


def test_report_types_mark_partial_evidence_and_reject_mixed_dimensions(evidence):
    request = PerformanceReport(title="CWV", report_type="cwv-audit", lighthouse=evidence["lighthouse"])
    assert "No result was supplied" in report_html(request)
    with pytest.raises(ValidationError, match="includes all supplied evidence"):
        PerformanceReport.model_validate(evidence | {"report_type": "cwv-audit"})
    evidence["search_console"][0]["rows"][0]["page"] = "/other"
    with pytest.raises(ValidationError, match="match the reported page or query dimension"):
        PerformanceReport.model_validate(evidence)


def test_performance_worker_outputs_standalone_html_and_real_pdf(evidence):
    request = PerformanceReport.model_validate(evidence)
    data, includes_pdf = run_report_worker(request)
    assert includes_pdf
    with ZipFile(BytesIO(data)) as archive:
        assert archive.namelist() == ["google-performance.html", "google-performance.pdf"]
        assert archive.read("google-performance.pdf").startswith(b"%PDF-")
        assert b"<h1>Performance &lt;audit&gt;</h1>" in archive.read("google-performance.html")


def test_performance_report_keeps_html_if_chromium_cannot_render(evidence, tmp_path, monkeypatch):
    monkeypatch.setattr("server.google_report_export._render_pdf", lambda *args: False)
    with ZipFile(build_report(PerformanceReport.model_validate(evidence), tmp_path)) as archive:
        assert archive.namelist() == ["google-performance.html"]
