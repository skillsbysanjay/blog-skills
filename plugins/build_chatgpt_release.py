"""Build a reproducible ChatGPT Blog source archive and editorial skill packages."""

from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from review_inputs import ARTICLE_SOURCE, HERO_SOURCE, review_entries
from skill_assets import flow_assets


ROOT = Path(__file__).resolve().parents[1]
EDITORIAL = ROOT / "plugins/editorial-pilot"
HOSTED = ROOT / "plugins/verified-delivery"
BUILD = "plugins/build_chatgpt_release.py"
PROJECT_TEMPLATE = "plugins/chatgpt-source-pyproject.toml.in"
RUNTIME_FILES = (
    "scripts/analyze_blog.py", "scripts/blog_preflight.py", "scripts/blog_render.py",
    "scripts/blog_studio_status.py", "scripts/style_learn.py", "scripts/content_decay.py",
    "scripts/discourse_research.py", "scripts/sync_flow.py", "data/language-profiles.json",
    "data/nltk_data/corpora/cmudict/README", "data/nltk_data/corpora/cmudict/cmudict",
    "skills/blog/references/quality-scoring.md", "skills/blog-chart/scripts/generate_chart_svg.py",
    "skills/blog-audio/scripts/generate_audio.py", "skills/blog-persona/SKILL.md",
    ARTICLE_SOURCE, HERO_SOURCE, "tests/fixtures/blog_fail.md",
    "tests/fixtures/gsc_current.json", "tests/fixtures/gsc_previous.json", "tests/conftest.py",
    "tests/test_blog_chart_generator.py", "tests/test_content_decay.py", "tests/test_discourse_research.py",
)
NAMED_FILES = {
    "README.md": "README.chatgpt.md",
    "SECURITY.md": "docs/CHATGPT-SECURITY.md",
    "SUPPORT.md": "docs/CHATGPT-SUPPORT.md",
    "CONTRIBUTING.md": "docs/CHATGPT-CONTRIBUTING.md",
    "PRIVACY.md": "docs/CHATGPT-PRIVACY.md",
}
DOC_LINK = re.compile(rb"\]\((CHATGPT-[A-Z-]+\.md)(?=[)#])")


def digest(file: Path) -> str:
    checksum = sha256()
    with file.open("rb") as content:
        for block in iter(lambda: content.read(1 << 20), b""):
            checksum.update(block)
    return checksum.hexdigest()


def read_checked(relative: str) -> bytes:
    path = ROOT / relative
    if not path.is_file() or not path.resolve().is_relative_to(ROOT):
        raise ValueError(f"Required release file is missing or outside the source tree: {relative}")
    return path.read_bytes()


def source_entries(version: str) -> dict[str, bytes]:
    paths = {BUILD, PROJECT_TEMPLATE, "banner.png", "blog-edit-demo.gif", "LICENSE", "NOTICE", ".gitignore", ".gitattributes",
             "README.chatgpt.md", ".agents/plugins/marketplace.json", "plugins/skill_assets.py",
             "plugins/validate_chatgpt_release.py", "plugins/review_inputs.py",
             "server/Dockerfile", "server/Dockerfile.dockerignore", "server/requirements.txt",
             "server/tests/reviewer_fixture.py", *RUNTIME_FILES}
    patterns = (
        "benchmarks/holdout-076/*.txt", "benchmarks/holdout-076/*.md",
        "benchmarks/holdout-076/frozen.json", "benchmarks/holdout-076/scores.csv",
        "benchmarks/holdout-076/reproduce.py",
        "docs/CHATGPT-*.md", "server/*.py", "server/tests/test_*.py",
        "plugins/editorial-pilot/*.json", "plugins/editorial-pilot/*.py",
        "plugins/verified-delivery/*.json", "plugins/verified-delivery/*.py",
        "plugins/**/skills/*/SKILL.md", "plugins/**/skills/*/references/*.md",
        "plugins/**/skills/*/references/*.json", ".github/workflows/chatgpt-ci.yml",
        ".github/ISSUE_TEMPLATE/chatgpt-*.yml",
    )
    for pattern in patterns:
        paths.update(path.relative_to(ROOT).as_posix() for path in ROOT.glob(pattern) if path.is_file())
    files = {path: read_checked(path) for path in paths}
    files["pyproject.toml"] = files[PROJECT_TEMPLATE].replace(b"@EDITORIAL_VERSION@", version.encode("ascii"))
    for output, relative in NAMED_FILES.items():
        content = files[relative]
        if relative.startswith("docs/"):
            content = DOC_LINK.sub(rb"](docs/\1", content)
        files[output] = content
    for name, content in flow_assets().items():
        files[f"skills/blog-flow/{name}"] = content
    return files


def write_zip(path: Path, files: dict[str, bytes]) -> None:
    with ZipFile(path, "w") as archive:
        for name, content in sorted(files.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=ZIP_DEFLATED)


def verify(directory: Path) -> int:
    index = directory / "SHA256SUMS"
    listed = set()
    for line in index.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([a-zA-Z0-9.-]+)", line)
        if not match or match[2] in {".", "..", "SHA256SUMS"} or match[2] in listed:
            raise ValueError("Invalid or repeated checksum entry.")
        file = directory / match[2]
        if not file.is_file() or file.is_symlink() or digest(file) != match[1]:
            raise ValueError(f"Missing or changed release artifact: {file.name}")
        if file.suffix == ".zip":
            with ZipFile(file) as archive:
                if archive.testzip() is not None:
                    raise ValueError(f"Unreadable ZIP: {file.name}")
        listed.add(file.name)
    actual = {item.name for item in directory.iterdir()} - {index.name}
    if not listed or actual != listed:
        raise ValueError("The release directory differs from its checksum listing.")
    return len(listed)


def build(destination: Path) -> int:
    manifest = json.loads((EDITORIAL / "plugin.json").read_text(encoding="utf-8"))
    hosted = json.loads((HOSTED / "plugin.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?", version):
        raise ValueError("Invalid editorial release version.")
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="chatgpt-blog-release-") as temporary:
        staging = Path(temporary)
        subprocess.run([sys.executable, str(EDITORIAL / "build_preview.py"), "--output-dir", temporary],
                       check=True, cwd=ROOT)
        source = staging / f"chatgpt-blog-source-{version}.zip"
        snapshot = source_entries(version)
        write_zip(source, snapshot)
        sample = staging / f"blog-editorial-review-inputs-{version}.zip"
        write_zip(sample, review_entries(snapshot))
        release = {"project": "chatgpt-blog", "editorial_version": version,
                   "hosted_builder_version": hosted["version"], "source_archive": source.name,
                   "review_input_archive": sample.name}
        (staging / "release.json").write_text(json.dumps(release, indent=2, sort_keys=True) + "\n",
                                              encoding="utf-8", newline="\n")
        files = sorted(staging.iterdir())
        (staging / "SHA256SUMS").write_text(
            "".join(f"{digest(file)}  {file.name}\n" for file in files), encoding="ascii", newline="\n",
        )
        count = verify(staging)
        extras = {file.name for file in destination.iterdir()} - {file.name for file in staging.iterdir()}
        if extras:
            raise ValueError("Use an empty output directory or one containing only this release's artifacts.")
        for file in staging.iterdir():
            target = destination / file.name
            if target.is_symlink() or target.exists() and not target.is_file():
                raise ValueError(f"Unsafe release output path: {file.name}")
            shutil.copyfile(file, target)
    verify(destination)
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--output", type=Path, help="Build the release into a local directory.")
    modes.add_argument("--verify", type=Path, help="Verify the checksums of an existing release directory.")
    args = parser.parse_args()
    try:
        count = build(args.output) if args.output else verify(args.verify)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(f"Verified {count} release artifacts.")


if __name__ == "__main__":
    main()
