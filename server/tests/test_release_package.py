import hashlib
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from plugins.review_inputs import HERO_CREDIT, HERO_LICENSE, REVIEW_SLUG


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "plugins/build_chatgpt_release.py"
CHECK = ROOT / "plugins/validate_chatgpt_release.py"


def run(script, *args):
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True)


@pytest.fixture
def release(tmp_path):
    out = tmp_path / "release"
    result = run(BUILD, "--output", out)
    assert result.returncode == 0, result.stderr
    version = json.loads((out / "release.json").read_text(encoding="utf-8"))["editorial_version"]
    return out, version


def rewrite(path, member, update):
    with ZipFile(path) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    contents[member] = update(contents[member])
    with ZipFile(path, "w") as archive:
        for name, data in contents.items():
            archive.writestr(name, data)


def renew_checksums(directory):
    entries = [f"{hashlib.sha256(item.read_bytes()).hexdigest()}  {item.name}"
               for item in sorted(directory.iterdir()) if item.name != "SHA256SUMS"]
    (directory / "SHA256SUMS").write_text("\n".join(entries) + "\n", encoding="ascii")


def test_source_includes_support_policy_for_standalone_github_repository(release):
    directory, version = release
    with ZipFile(directory / f"chatgpt-blog-source-{version}.zip") as archive:
        support = archive.read("SUPPORT.md")
        authoring_copy = archive.read("docs/CHATGPT-SUPPORT.md")
        for document in ("EDITORIAL-PREVIEW", "VERIFIED-DELIVERY", "COMPATIBILITY", "PRIVACY", "SECURITY"):
            filename = f"CHATGPT-{document}.md"
            assert f"]({filename})".encode() in authoring_copy
            assert f"](docs/{filename})".encode() in support
            archive.getinfo(f"docs/{filename}")
        assert b"](docs/CHATGPT-SUPPORT.md)" in archive.read("README.md")
        assert b"](docs/CHATGPT-SUPPORT.md)" in archive.read("CONTRIBUTING.md")
        for kind in ("bug", "feature"):
            archive.getinfo(f".github/ISSUE_TEMPLATE/chatgpt-{kind}.yml")


def test_package_validator_checks_editorial_and_hosted_from_the_source_snapshot(release, tmp_path):
    directory, _ = release
    settings = tmp_path / "connection.json"
    settings.write_text(json.dumps({
        "resource": "https://blog.example.org/mcp",
        "authorizationUrl": "https://identity.example.org/authorize",
        "tokenUrl": "https://identity.example.org/token",
        "client": {"mode": "provided", "clientId": "fixture"},
    }), encoding="utf-8")
    hosted = tmp_path / "hosted.zip"
    result = run(ROOT / "plugins/verified-delivery/build_plugin.py", settings, "--output", hosted)
    assert result.returncode == 0, result.stderr
    result = run(CHECK, directory, "--hosted", hosted)
    assert result.returncode == 0, result.stderr
    assert "with matching standalone archives" in result.stdout
    with ZipFile(hosted) as archive:
        review = json.loads(archive.read("plugin.json"))["extensions"]["com.openai"]["review"]
    cases = review["test_cases"]
    assert len(cases["positive"]) == 5 and len(cases["negative"]) == 3
    assert all(case.get("tools_triggered") and case.get("expected_behavior") for case in cases["positive"])
    assert all(case.get("description") and case.get("prompt") for group in cases.values() for case in group)
    assert "test_credentials" not in review and "reviewer_instructions" not in review
    attachment_case, = [case for case in cases["positive"] if "start_delivery_with_files" in case["tools_triggered"]]
    for expected in (REVIEW_SLUG, HERO_CREDIT, HERO_LICENSE):
        assert expected in attachment_case["prompt"]

    rewrite(hosted, "mcp.json", lambda contents: contents.replace(b"https://blog.example.org/mcp",
                                                                 b"http://blog.example.org/mcp"))
    result = run(CHECK, directory, "--hosted", hosted)
    assert result.returncode != 0 and "matching HTTPS OAuth MCP resource" in result.stderr


def test_public_review_sample_matches_fixtures_and_rejects_extra_files(release):
    directory, version = release
    sample = directory / f"blog-editorial-review-inputs-{version}.zip"
    with ZipFile(sample) as archive:
        assert set(archive.namelist()) == {f"{REVIEW_SLUG}.md", "hero.png", "LICENSE", "NOTICE"}
    with ZipFile(sample, "a") as archive:
        archive.writestr("review.json", "{\"synthetic\": true}")
    renew_checksums(directory)
    result = run(CHECK, directory)
    assert result.returncode != 0
    assert "The public review inputs differ" in result.stderr


def test_package_validator_detects_a_missing_reference_even_with_consistent_archive_files(release):
    directory, version = release
    skill = "blog-draft"

    def corrupt(content):
        assert b"](references/evidence.md)" in content
        return content.replace(b"](references/evidence.md)", b"](references/missing.md)")

    rewrite(directory / f"chatgpt-blog-source-{version}.zip", f"plugins/editorial-pilot/skills/{skill}/SKILL.md", corrupt)
    rewrite(directory / f"blog-editorial-preview-{version}.zip", f"skills/{skill}/SKILL.md", corrupt)
    rewrite(directory / f"{skill}-{version}.zip", "SKILL.md", corrupt)
    renew_checksums(directory)
    assert run(BUILD, "--verify", directory).returncode == 0
    result = run(CHECK, directory)
    assert result.returncode != 0 and "links to a missing skill file: references/missing.md" in result.stderr
