"""Check the manifests, skill files and references in built ChatGPT packages."""

from __future__ import annotations

import argparse
from importlib import import_module
import json
import os
from pathlib import Path, PureWindowsPath
import posixpath
import re
from shutil import which
from stat import S_ISLNK
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import BadZipFile, ZipFile

from bs4 import BeautifulSoup
import markdown
import yaml

from build_chatgpt_release import verify
from review_inputs import review_entries


PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?")
CLAUDE_PLACEHOLDER = re.compile(r"\$\{?CLAUDE_[A-Z0-9_]+")
CLAUDE_FIELDS = {"argument-hint", "disable-model-invocation", "user-invocable"}
MAX_UNPACKED_BYTES = 32 * 1024 * 1024
GIT_SOURCE_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")


def _require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _object(raw: bytes, label: str) -> dict:
    try:
        result = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Invalid JSON in {label}.") from exc
    _require(isinstance(result, dict), f"{label} must contain a JSON object.")
    return result


def _archive(path: Path) -> dict[str, bytes]:
    with ZipFile(path) as package:
        members = package.infolist()
        names = set()
        _require(sum(item.file_size for item in members) <= MAX_UNPACKED_BYTES,
                 f"{path.name} exceeds the package size budget.")
        for item in members:
            name = item.filename
            folded = name.casefold()
            segments = name.split("/")
            valid = (
                not any(segment in ("", ".", "..") for segment in segments)
                and ":" not in name and "\\" not in name and folded not in names
                and not S_ISLNK(item.external_attr >> 16) and not item.is_dir()
            )
            _require(valid, f"Unsafe or duplicate member in {path.name}: {name!r}.")
            names.add(folded)
        return {item.filename: package.read(item) for item in members}


def _manifest(raw: bytes, version: str, label: str) -> dict:
    manifest = _object(raw, label)
    name = manifest.get("name")
    description = manifest.get("description")
    _require(isinstance(name, str) and len(name) <= 64 and ID.fullmatch(name), f"{label} has an invalid plugin name.")
    _require(isinstance(description, str) and description.strip(), f"{label} needs a plugin description.")
    _require(manifest.get("$schema") == PLUGIN_SCHEMA and manifest.get("version") == version,
             f"{label} has a mismatched portable schema or release version.")
    _require(manifest.get("license") == "MIT", f"{label} must preserve the project's MIT license.")
    return manifest


def _skill(name: str, files: dict[str, bytes]) -> None:
    _require(len(name) <= 64 and ID.fullmatch(name), f"Invalid skill ID: {name!r}.")
    lines = files["SKILL.md"].decode("utf-8").splitlines()
    _require(lines and lines[0] == "---" and "---" in lines[1:], f"{name}/SKILL.md needs YAML frontmatter.")
    end = lines.index("---", 1)
    text = "\n".join(lines[1:end])
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    _require(isinstance(node, yaml.MappingNode), f"{name}/SKILL.md frontmatter must be a mapping.")
    _require(all(isinstance(key, yaml.ScalarNode) and key.tag == "tag:yaml.org,2002:str"
                 for key, _ in node.value), f"{name}/SKILL.md frontmatter needs string field names.")
    keys = [key.value for key, _ in node.value]
    _require(len(set(keys)) == len(keys), f"{name}/SKILL.md has duplicate frontmatter fields.")
    fields = yaml.safe_load(text)
    description = fields.get("description")
    _require(fields.get("name") == name and isinstance(description, str) and 1 <= len(description.strip()) <= 1024,
             f"{name}/SKILL.md needs a matching name and a description of up to 1,024 characters.")
    _require(not CLAUDE_FIELDS.intersection(fields), f"{name}/SKILL.md contains Claude-specific frontmatter.")
    for path, raw in files.items():
        if not path.endswith(".md"):
            continue
        text = raw.decode("utf-8")
        if path == "SKILL.md":
            text = "\n".join(lines[end + 1:])
        _require(not CLAUDE_PLACEHOLDER.search(text), f"{name}/{path} has a Claude-specific path placeholder.")
        document = BeautifulSoup(markdown.markdown(text, extensions=["fenced_code", "tables"]), "html.parser")
        for link in document.select("a[href], img[src]"):
            target = urlsplit(link.get("href") or link.get("src") or "")
            if target.scheme or target.netloc or not target.path or target.path.startswith("/"):
                continue
            destination = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(target.path)))
            _require(destination in files, f"{name}/{path} links to a missing skill file: {target.path}.")


def _tree(files: dict[str, bytes], prefix: str) -> dict[str, dict[str, bytes]]:
    skills = {}
    for path, data in files.items():
        if path.startswith(prefix):
            name, _, relative = path[len(prefix):].partition("/")
            _require(relative, f"Skill files must have a named directory: {path}.")
            skills.setdefault(name, {})[relative] = data
    _require(skills and all("SKILL.md" in members for members in skills.values()),
             f"Each packaged skill under {prefix} needs a SKILL.md file.")
    return skills


def _hosted_mcp(raw: bytes) -> None:
    config = _object(raw, "mcp.json")
    auth = config["mcpServers"]["blog-delivery"]["extensions"]["com.openai"]["auth"]
    builder = import_module("verified-delivery.build_plugin")
    connection = {key: auth[key] for key in ("resource", "authorizationUrl", "tokenUrl", "client")}
    if "registrationUrl" in auth:
        connection["registrationUrl"] = auth["registrationUrl"]
    try:
        expected = builder.build_mcp(connection)
    except ValueError as exc:
        raise ValueError("The hosted package needs a matching HTTPS OAuth MCP resource.") from exc
    _require(config == expected, "The hosted package needs a matching HTTPS OAuth MCP resource.")


def _check_git_roundtrip(source: dict[str, bytes]) -> None:
    """Verify the source can be added to and restored from an empty Git index."""
    executable = which("git")
    _require(executable, "Git is required for the requested source checkout check.")
    executable = str(Path(executable).resolve())
    for name in source:
        segments = name.split("/")
        _require(all(GIT_SOURCE_SEGMENT.fullmatch(segment) and not segment.endswith(".")
                     and segment.lower() != ".git" and not PureWindowsPath(segment).is_reserved()
                     for segment in segments),
                 f"Source path is not suitable for a portable Git checkout: {name!r}.")

    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
    with TemporaryDirectory(prefix="chatgpt-git-check-") as staging:
        tree = Path(staging) / "source"
        checkout = Path(staging) / "checkout"
        tree.mkdir()
        checkout.mkdir()
        empty_rules = Path(staging) / "empty-user-rules"
        empty_rules.touch()
        for name, data in source.items():
            file = tree / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)

        def git(*args: str) -> bytes:
            try:
                result = subprocess.run(
                    [executable, "-c", "core.autocrlf=false", "-c", f"core.excludesFile={empty_rules}",
                     "-c", f"core.attributesFile={empty_rules}", *args], cwd=tree, env=env,
                    check=True, capture_output=True, timeout=45,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                raise ValueError(f"Git source check failed during git {args[0]}.") from exc
            return result.stdout

        git("init", "--quiet", "--template=")
        git("add", "--all")
        tracked = set(os.fsdecode(git("ls-files", "-z")).split("\0")) - {""}
        _require(tracked == source.keys(),
                 f"Git staged a different source inventory. Missing: {sorted(source.keys() - tracked)}. "
                 f"Extra: {sorted(tracked - source.keys())}.")
        git("checkout-index", "--all", f"--prefix={checkout.as_posix()}/")
        changed = [name for name, data in source.items() if (checkout / name).read_bytes() != data]
        _require(not changed, f"Git checkout changed source bytes: {', '.join(changed)}.")


def validate(directory: Path, hosted: Path | None = None, *, git_roundtrip: bool = False) -> int:
    verify(directory)
    metadata = _object((directory / "release.json").read_bytes(), "release.json")
    version, hosted_version = metadata.get("editorial_version"), metadata.get("hosted_builder_version")
    _require(all(isinstance(item, str) and VERSION.fullmatch(item) for item in (version, hosted_version))
             and metadata.get("project") == "chatgpt-blog", "Invalid release identity or version.")
    source_name = f"chatgpt-blog-source-{version}.zip"
    combined_name = f"blog-editorial-preview-{version}.zip"
    _require(metadata.get("source_archive") == source_name, "The release names the wrong source archive.")
    source = _archive(directory / source_name)
    combined = _archive(directory / combined_name)
    notices = {name: source[name] for name in ("LICENSE", "NOTICE")}
    _require(all(contents.strip() for contents in notices.values()), "The source license and notice files must be present.")
    manifest = _manifest(combined["plugin.json"], version, combined_name)
    _require(combined["plugin.json"] == source["plugins/editorial-pilot/plugin.json"],
             "The editorial package manifest differs from the source manifest.")
    marketplace = _object(source[".agents/plugins/marketplace.json"], "marketplace.json")
    _require(any(entry.get("name") == manifest["name"] and entry.get("source") == {
        "source": "local", "path": "./plugins/editorial-pilot",
    } for entry in marketplace["plugins"]), "The local marketplace does not point to the editorial package.")
    expected = _tree(source, "plugins/editorial-pilot/skills/")
    expected["blog-flow"].update({name.removeprefix("skills/blog-flow/"): data for name, data in source.items()
                                  if name.startswith("skills/blog-flow/references/")})
    editorial = _tree(combined, "skills/")
    _require(editorial == expected, "The editorial skills differ from the source archive.")
    _require({name: data for name, data in combined.items() if not name.startswith("skills/")}
             == {**notices, "plugin.json": combined["plugin.json"]}, "Unexpected editorial package files.")

    artifacts = {source_name, combined_name, f"blog-editorial-starter-{version}.md", "release.json", "SHA256SUMS"}
    for name, files in editorial.items():
        _skill(name, files)
        artifact = f"{name}-{version}.zip"
        _require(_archive(directory / artifact) == {**notices, **files},
                 f"{artifact} differs from the matching combined skill or notices.")
        artifacts.add(artifact)
    if "plugins/review_inputs.py" in source:
        sample = f"blog-editorial-review-inputs-{version}.zip"
        _require(metadata.get("review_input_archive") == sample, "The release names the wrong review-input archive.")
        _require(_archive(directory / sample) == review_entries(source),
                 "The public review inputs differ from the golden article, synthetic hero or notices.")
        artifacts.add(sample)
    _require({item.name for item in directory.iterdir()} == artifacts, "The release has unexpected artifacts.")

    if hosted is not None:
        package = _archive(hosted)
        _manifest(package["plugin.json"], hosted_version, hosted.name)
        _require(package["plugin.json"] == source["plugins/verified-delivery/plugin.json"],
                 "The hosted package manifest differs from the source manifest.")
        delivery = _tree(source, "plugins/verified-delivery/skills/")
        _require(not editorial.keys() & delivery.keys(), "Editorial and delivery skills share an ID.")
        _require(_tree(package, "skills/") == {**editorial, **delivery}, "The hosted skills differ from the source.")
        for name, files in delivery.items():
            _skill(name, files)
        _hosted_mcp(package["mcp.json"])
        _require({name: data for name, data in package.items() if not name.startswith("skills/")}
                 == {**notices, "plugin.json": package["plugin.json"], "mcp.json": package["mcp.json"]},
                 "Unexpected hosted package files.")
    if git_roundtrip:
        _check_git_roundtrip(source)
    return len(editorial)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--hosted", type=Path)
    parser.add_argument("--git-roundtrip", action="store_true", help="Check the source in a temporary Git repository.")
    args = parser.parse_args()
    try:
        count = validate(args.directory, args.hosted, git_roundtrip=args.git_roundtrip)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, BadZipFile, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print(f"Validated {count} editorial skills, with matching standalone archives.")
    if args.git_roundtrip:
        print("Git checked out every packaged source file with identical bytes.")


if __name__ == "__main__":
    main()
