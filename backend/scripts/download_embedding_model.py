"""Explicit, bounded acquisition of two data files from the pinned official BAAI repository."""

import hashlib
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.local_embeddings import DEFAULT_DIR, MODEL, REVISION


def main():
    if (DEFAULT_DIR / "manifest.json").exists():
        raise SystemExit("Model already acquired; refusing another download.")
    url = f"https://huggingface.co/api/models/{MODEL}/revision/{REVISION}?blobs=true"
    with urllib.request.urlopen(url, timeout=30) as response:
        metadata = json.load(response)
    assert metadata["sha"] == REVISION
    siblings = {f["rfilename"]: f for f in metadata["siblings"]}
    manifest = {"model":MODEL, "revision":REVISION, "files":{}}
    for name in ("onnx/model.onnx", "tokenizer.json"):
        entry = siblings[name]
        size = entry["size"]
        assert size <= 200_000_000
        target = DEFAULT_DIR / name
        target.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents silently repeating a partially failed acquisition.
        with target.open("xb") as output:
            with urllib.request.urlopen(f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}", timeout=30) as response:
                digest = hashlib.sha256()
                count = 0
                while block := response.read(1024 * 1024):
                    count += len(block)
                    if count > size:
                        raise ValueError("Download exceeds expected size")
                    digest.update(block)
                    output.write(block)
        assert count == size
        sha = digest.hexdigest()
        if entry.get("lfs"):
            assert sha == entry["lfs"]["sha256"]
        manifest["files"][name] = {"size":count, "sha256":sha}
    (DEFAULT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
