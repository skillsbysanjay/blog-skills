from pathlib import Path
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parent


def verify(name, data):
    if hashlib.sha256(data).hexdigest() != hashes[name]:
        raise ValueError(f"Hash mismatch for {name}")


hashes = json.loads((ROOT / "frozen.json").read_text())
for name in ("workflow.md", "key.txt"):
    verify(name, (ROOT / name).read_bytes())
workflow = (ROOT / "workflow.md").read_bytes()
prefix = b"Apply the following blog-edit workflow to the assignment below.\n" + workflow + b"\n# Assignment\n"
inputs = {}
for n in range(1, 6):
    name = f"cases{n}.txt"
    body = (ROOT / name).read_bytes()
    verify(name, body)
    for label, data in (("a", body), ("b", prefix + body)):
        filename = f"{label}{n}.txt"
        verify(filename, data)
        inputs[filename] = data
if len(sys.argv) > 1:
    verify("blog-edit-0.76.0.zip", Path(sys.argv[1]).read_bytes())
out = Path("holdout-inputs")
out.mkdir(exist_ok=False)
for name, data in inputs.items():
    (out / name).write_bytes(data)
print("Wrote ten verified inputs to", out.resolve())
