import json

from bs4 import BeautifulSoup
from pydantic import ValidationError
import pytest

from server.chart_export import ChartRequest, export_chart
from server.delivery_core import DeliveryError
from server.translation_parity import audit_translation
from scripts.blog_render import _markdown_to_html


BASE = {"id": "fixture-lcp", "title": "Measured LCP {sample}", "unit": "seconds",
        "source": {"title": "Public measurements", "url": "https://example.com/fixture"},
        "data": [{"label": "Page A", "value": 2.4}, {"label": "Page B", "value": 1.5}]}


@pytest.mark.parametrize("kind", ["horizontal_bar", "lollipop", "donut", "line", "area", "radar"])
def test_chart_keeps_source_units_and_accessible_text(kind):
    report = export_chart(ChartRequest.model_validate({**BASE, "type": kind}))
    figure = BeautifulSoup(report["content"], "html.parser")
    assert figure.svg["aria-labelledby"] == "fixture-lcp-title fixture-lcp-desc"
    assert figure.desc.string == report["text_equivalent"]
    assert "seconds" in figure.desc.string and "Page A" in figure.desc.string
    assert figure.figcaption.a["href"] == "https://example.com/fixture"
    assert report["series"][0]["data"] == BASE["data"]
    assert json.loads(figure.svg["data-blog-chart-values"]) == [[2.4, 1.5]]


def test_mdx_escapes_input_braces_and_grouped_data_does_not_invent_zeroes():
    report = export_chart(ChartRequest.model_validate({**BASE, "type": "line", "format": "mdx"}))
    assert "&#123;sample&#125;" in report["content"]
    assert 'data-blog-chart-values="[[2.4,1.5]]"' in report["content"]
    groups = [{"name": "Before", "data": BASE["data"]}, {"name": "After", "data": BASE["data"][:1]}]
    with pytest.raises(ValidationError, match="same categories"):
        ChartRequest.model_validate({**BASE, "type": "grouped_bar", "data": None, "series": groups})
    groups[1]["data"] = [{"label": "Page B", "value": 0.8}, {"label": "Page A", "value": 1.1}]
    valid = export_chart(ChartRequest.model_validate({**BASE, "type": "grouped_bar", "data": None, "series": groups}))
    assert valid["series"] == groups
    assert json.loads(BeautifulSoup(valid["content"], "html.parser").svg["data-blog-chart-values"]) == [
        [2.4, 1.1], [1.5, 0.8],
    ]


def test_delivery_renderer_retains_chart_labels_source_and_description():
    report = export_chart(ChartRequest.model_validate({**BASE, "type": "horizontal_bar"}))
    html = _markdown_to_html("# Article\n\n" + report["content"])
    rendered = BeautifulSoup(html, "html.parser")
    targets = rendered.svg["aria-labelledby"].split()
    assert all(rendered.find(id=target) for target in targets)
    assert rendered.find("a", href=BASE["source"]["url"])
    assert len(rendered.svg.find_all("rect", recursive=False)) == 2
    assert len(rendered.svg.find_all("line", recursive=False)) > 0
    assert json.loads(rendered.svg["data-blog-chart-values"]) == [[2.4, 1.5]]


def test_translation_parity_preserves_chart_without_requiring_original_wording():
    original = ChartRequest.model_validate({
        **BASE, "type": "horizontal_bar", "source": {"title": "Public measurements"},
    })
    french = ChartRequest.model_validate({
        **BASE, "id": "lcp-localise", "type": "horizontal_bar", "title": "LCP mesure",
        "unit": "secondes", "source": {"title": "Mesures publiques"},
        "data": [{"label": "Première page mesurée", "value": 2.4}, {"label": "Page B", "value": 1.5}],
    })
    english_markdown = "# Measurements\n\n" + export_chart(original)["content"]
    french_markdown = "# Mesures\n\n" + export_chart(french)["content"]
    assert audit_translation(english_markdown, french_markdown, {})["changed_structure"] == []
    assert audit_translation(english_markdown, "# Mesures", {})["changed_structure"] == ["charts"]

    damaged = BeautifulSoup(french_markdown, "html.parser")
    damaged.desc.decompose()
    assert audit_translation(english_markdown, str(damaged), {})["changed_structure"] == ["charts"]

    mislinked = french_markdown.replace("lcp-localise-title lcp-localise-desc",
                                        "lcp-localise-title lcp-localise-title")
    assert audit_translation(english_markdown, mislinked, {})["changed_structure"] == ["charts"]


@pytest.mark.parametrize("kind", ["horizontal_bar", "line"])
def test_translation_audit_detects_changes_to_generated_plot_geometry(kind):
    original = export_chart(ChartRequest.model_validate({**BASE, "type": kind}))["content"]
    revised_data = [BASE["data"][0], {"label": "Page B", "value": 1.7}]
    localized = export_chart(ChartRequest.model_validate({
        **BASE, "type": kind, "title": "Mesures", "data": revised_data,
    }))["content"]
    assert audit_translation(original, localized, {})["changed_structure"] == ["charts"]


def test_translation_audit_preserves_svg_group_transforms():
    source = ('<figure><svg viewBox="0 0 100 100"><g transform="translate(0 3)">'
              '<polyline points="2,3 4,5"/></g></svg></figure>')
    equivalent = source.replace("0 3", "0,3").replace("2,3 4,5", "2 3 4 5")
    assert audit_translation(source, equivalent, {})["changed_structure"] == []
    shifted = source.replace("translate(0 3)", "translate(0 7)")
    assert audit_translation(source, shifted, {})["changed_structure"] == ["charts"]
    flattened = source.replace('<g transform="translate(0 3)">', "").replace("</g>", "")
    assert audit_translation(source, flattened, {})["changed_structure"] == ["charts"]


def test_translation_audit_detects_rescaling_even_with_identical_geometry():
    original = export_chart(ChartRequest.model_validate({**BASE, "type": "horizontal_bar"}))["content"]
    scaled = export_chart(ChartRequest.model_validate({
        **BASE, "type": "horizontal_bar", "title": "Mesures",
        "data": [{"label": "Page A", "value": 4.8}, {"label": "Page B", "value": 3}],
    }))["content"]
    original_chart, scaled_chart = [BeautifulSoup(markup, "html.parser") for markup in (original, scaled)]
    for chart in (original_chart, scaled_chart):
        del chart.svg["data-blog-chart-values"]
    assert audit_translation(str(original_chart), str(scaled_chart), {})["changed_structure"] == []
    assert audit_translation(original, scaled, {})["changed_structure"] == ["charts"]
    assert audit_translation(original, str(original_chart), {})["changed_structure"] == ["charts"]

    reformatted = original.replace("[[2.4,1.5]]", "[[2.40, 1.50]]").replace("Measured LCP", "LCP mesuré")
    assert audit_translation(original, reformatted, {})["changed_structure"] == []
    malformed = original.replace("[[2.4,1.5]]", '[[2.4,NaN]]')
    with pytest.raises(DeliveryError, match="invalid numeric value metadata"):
        audit_translation(original, malformed, {})


def test_chart_parity_ignores_non_svg_figures_and_fenced_examples():
    photograph = '<figure><img src="/guide.png"><figcaption>A photo</figcaption></figure>'
    example = '<figure><svg><title>Example</title></svg></figure>'
    source = f"{photograph}\n\n```html\n{example}\n```"
    translated = source.replace("A photo", "Une photo").replace(example, "<p>Example</p>")
    assert audit_translation(source, translated, {})["changed_structure"] == ["code"]
