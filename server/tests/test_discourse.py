from datetime import date

from server.discourse import DiscourseRequest, summarize


def test_discourse_excludes_unusable_observations_before_grouping():
    base = {"platform": "Forum", "title": "Heading level question", "snippet": "Nested headings can be confusing."}
    observations = [
        {**base, "url": f"https://example.com/{path}", "date": day}
        for path, day in [
            ("recent", "2025-03-01"),
            ("recent#reply", "2025-03-01"),
            ("old", "2025-02-01"),
            ("future", "2025-04-01"),
            ("undated", None),
        ]
    ]
    request = DiscourseRequest.model_validate({"topic": "Markdown headings", "observations": observations,
                                               "decomposition": ["Which headings confuse beginners?"]})
    brief = summarize(request, today=date(2025, 3, 31))
    assert brief["source_count"] == 1
    assert brief["platform_breakdown"] == {"forum": 1}
    assert brief["coverage"] == {"supplied": 5, "excluded": dict.fromkeys(
        ("undated", "future", "outside_window", "duplicate"), 1)}
    assert "https://example.com/recent" in brief["markdown"]
    assert "https://example.com/old" not in brief["markdown"]
    empty = summarize(request.model_copy(update={"observations": []}), today=date(2025, 3, 31))
    assert empty["status"] == "insufficient_coverage"
    assert empty["source_count"] == 0
