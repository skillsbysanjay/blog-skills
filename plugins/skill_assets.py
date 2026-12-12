"""Load skill files and preserve the upstream FLOW reference lock in archives."""

import hashlib
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
FLOW_REFERENCES = Path("skills/blog-flow/references")


def flow_assets() -> dict[str, bytes]:
    lock_path = REPO / FLOW_REFERENCES / "flow-prompts.lock"
    lock = lock_path.read_bytes()
    files = {"references/flow-prompts.lock": lock}
    for line in lock.decode("utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        digest, filename = line.split(maxsplit=1)
        source = (REPO / filename).resolve()
        relative = source.relative_to((REPO / FLOW_REFERENCES).resolve())
        contents = source.read_bytes()
        if relative.suffix != ".md" or hashlib.sha256(contents).hexdigest() != digest:
            raise ValueError(f"FLOW reference differs from its reviewed lock: {filename}")
        files[f"references/{relative.as_posix()}"] = contents
    if "references/prompts/README.md" not in files or "references/flow-framework.md" not in files:
        raise ValueError("FLOW lock is missing the framework or prompt index.")
    return files


def skill_entries(folder: Path) -> dict[str, bytes]:
    references = sorted(path for path in (folder / "references").glob("*")
                        if path.is_file() and path.suffix in {".md", ".json"})
    files = [folder / "SKILL.md", *references]
    entries = {path.relative_to(folder).as_posix(): path.read_bytes() for path in files}
    if folder.name == "blog-flow":
        entries.update(flow_assets())
    return entries
