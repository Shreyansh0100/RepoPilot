"""Explicitly download public model weights. Never invoked by the application."""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    from huggingface_hub import HfApi, snapshot_download

    args.directory.mkdir(parents=True, exist_ok=True)
    sources = {
        "embedder": "BAAI/bge-small-en-v1.5",
        "reranker": "cross-encoder/ms-marco-MiniLM-L6-v2",
    }
    manifest_file = args.directory / "manifest.json"
    old = json.loads(manifest_file.read_text()) if manifest_file.exists() else {}
    manifest = {}
    for label, repo in sources.items():
        previous = old.get(label, {})
        if previous and previous.get("repo") != repo:
            raise ValueError("Model manifest does not match expected model")
        sha = previous.get("revision") or HfApi().model_info(repo, token=False).sha
        path = args.directory / label
        snapshot_download(
            repo_id=repo, revision=sha, local_dir=path, token=False,
            allow_patterns=["*.json", "*.txt", "*.safetensors", "*.model"],
        )
        manifest[label] = {"repo": repo, "revision": sha}
    manifest_file.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
