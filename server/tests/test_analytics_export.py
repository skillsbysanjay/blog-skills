import pytest

from server.analytics_export import export_page, parse_analytics_export
from server.delivery_core import DeliveryError


ORIGIN = "https://example.com"


def test_search_console_csv_normalizes_page_totals_and_paginates():
    report = export_page(
        ORIGIN, "search-console", "csv",
        '\ufeffTop pages,Clicks,Impressions,CTR,Position\r\nhttps://example.com/one/,"1,200",4500,0,1.1\r\n/two,0,9,0,2\r\n',
        0, 1,
    )
    assert report["rows"] == [{"page": f"{ORIGIN}/one", "clicks": 1200, "impressions": 4500}]
    assert report["included_totals"] == {"clicks": 1200, "impressions": 4509}
    assert report["row_count"] == 2 and report["next_offset"] == 1


def test_ga4_keeps_aggregate_and_unassigned_rows_out_of_mapping():
    report = parse_analytics_export(
        ORIGIN, "ga4", "csv",
        '# Account: example\nLanding page + query string,Sessions\nGrand total,22\n/guide?source=letter,10\n(not set),7\n(other),5\n',
    )
    assert report["rows"] == [{"page": f"{ORIGIN}/guide?source=letter", "sessions": 10}]
    assert report["included_totals"] == {"sessions": 10}
    assert report["unassigned_or_other"] == {"sessions": 12}
    assert report["skipped_summary_rows"] == 1


def test_search_console_supports_page_dimension_api_json_shape():
    report = parse_analytics_export(
        ORIGIN, "search-console", "json", '{"rows":[{"keys":["/guide"],"clicks":1,"impressions":9}]}',
    )
    assert report["rows"] == [{"page": f"{ORIGIN}/guide", "clicks": 1, "impressions": 9}]


@pytest.mark.parametrize(("csv_text", "error"), [
    ("Query,Clicks,Impressions\nmarkdown,1,2\n", "exactly one page"),
    ("Top pages,Clicks,Impressions\n/guide,1,2\n/guide/,2,3\n", "repeats a page"),
    ("Top pages,Clicks,Impressions\n/guide,,2\n", "whole-number clicks"),
    ("Top pages,Clicks,Impressions\n/guide,1\n", "number of columns"),
    ("Top pages,Clicks,Impressions\nhttps://elsewhere.example/guide,1,2\n", "outside the supplied"),
])
def test_invalid_or_unmatched_export_data_gets_a_specific_error(csv_text, error):
    with pytest.raises(DeliveryError, match=error):
        parse_analytics_export(ORIGIN, "search-console", "csv", csv_text)
