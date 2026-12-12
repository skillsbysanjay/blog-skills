from server.taxonomy import TaxonomyInventory, inspect_taxonomy


def test_taxonomy_distinguishes_thin_unused_and_unknown_assignments():
    inventory = TaxonomyInventory.model_validate({
        "complete_posts": True,
        "terms": [
            {"kind": "tag", "id": "1", "name": "Web Tools", "slug": "web-tools"},
            {"kind": "tag", "id": "2", "name": " WEB  tools ", "slug": "other-name"},
            {"kind": "category", "id": "1", "name": "Web Tools", "slug": "web-tools"},
        ],
        "posts": [
            {"post_id": "a", "terms": [
                {"kind": "tag", "id": "1"}, {"kind": "tag", "id": "1"}, {"kind": "tag", "id": "missing"}
            ]},
            {"post_id": "b", "terms": []},
        ],
    })
    result = inspect_taxonomy(inventory)
    assert result["complete_assignment_coverage"]
    assert [(term["kind"], term["id"]) for term in result["unused_candidates"]] == [("category", "1"), ("tag", "2")]
    assert [(term["id"], term["known_posts"]) for term in result["thin_candidates"]] == [("1", 1)]
    assert result["unlisted_assignments"] == [{"post_id": "a", "kind": "tag", "term_id": "missing"}]
    assert result["duplicate_candidates"] == [
        {"kind": "tag", "field": "name", "value": "web tools", "term_ids": ["1", "2"]}
    ]


def test_missing_assignment_observations_make_counts_partial():
    inventory = TaxonomyInventory.model_validate({
        "complete_posts": True,
        "posts": [{"post_id": "uninspected"}],
        "terms": [{"kind": "tag", "id": "1", "name": "Markdown", "slug": "markdown"}],
    })
    result = inspect_taxonomy(inventory)
    assert not result["complete_assignment_coverage"]
    assert result["posts_without_assignment_data"] == ["uninspected"]
    assert result["unused_candidates"] is None and result["thin_candidates"] is None
