from importlib import import_module
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

from bs4 import BeautifulSoup
import markdown
import pytest


ROOT = Path(__file__).resolve().parents[2]
BUILDER = ROOT / "plugins/editorial-pilot/build_preview.py"


def test_generated_starter_reference_links_resolve_in_one_file(tmp_path):
    manifest = json.loads(BUILDER.with_name("plugin.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    subprocess.run([sys.executable, str(BUILDER), "--output-dir", str(tmp_path)], check=True)
    text = (tmp_path / f"blog-editorial-starter-{version}.md").read_text(encoding="utf-8")
    html = markdown.markdown(text, extensions=["toc", "fenced_code", "tables"])
    doc = BeautifulSoup(html, "html.parser")
    targets = {a["href"] for a in doc.select("a[href^='#blog-']")}
    assert "#blog-plan-references-planning-formats-md" in targets
    assert "#blog-brand-references-persona-schema-json" in targets
    assert "#blog-flow-references-stage-guide-md" in targets
    assert all(doc.find(id=href[1:]) is not None for href in targets)
    assert not doc.select("a[href^='references/']")
    assert (ROOT / "NOTICE").read_text(encoding="utf-8").strip() in text
    assert not doc.find(id="blog-flow-references-flow-framework-md")
    with ZipFile(tmp_path / f"blog-draft-{version}.zip") as package:
        assert b"](references/evidence.md)" in package.read("SKILL.md")


def test_starter_preserves_markdown_link_examples_in_fenced_code():
    builder = import_module("plugins.editorial-pilot.build_preview")
    files = {
        "SKILL.md": b"[Reference](references/sample.md)\n\n````markdown\n[Example](example.md)\n````\n",
        "references/sample.md": b"Example content.",
    }
    output = "\n".join(builder.starter_sections("blog-example", files))
    assert "[Reference](#blog-example-references-sample-md)" in output
    assert "[Example](example.md)" in output
    with pytest.raises(ValueError, match="links to an unavailable file"):
        builder.starter_sections("blog-example", {"SKILL.md": files["SKILL.md"]})
