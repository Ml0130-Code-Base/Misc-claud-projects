"""The raw-data manifest: data/raw/manifest.json (design decision 8).

Each file under data/raw/ has one entry, keyed by its path relative to the
raw folder in POSIX form. An entry records where the file came from (a URL,
or "manual" for a hand-placed file), when it was retrieved, its byte size and
its SHA-256, plus source-specific metadata.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RAW_DIR = PROJECT_DIR / "data" / "raw"
MANIFEST_NAME = "manifest.json"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def rel_key(raw_dir: Path, path: Path) -> str:
    return path.resolve().relative_to(raw_dir.resolve()).as_posix()


def load(raw_dir: Path) -> dict:
    path = raw_dir / MANIFEST_NAME
    if not path.is_file():
        return {"files": {}}
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("files", {})
    return data


def save(raw_dir: Path, manifest: dict) -> None:
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / MANIFEST_NAME
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    tmp.replace(path)


def record(raw_dir: Path, manifest: dict, path: Path, *, source: str, dataset: str,
           retrieved_at: str | None = None, **meta) -> dict:
    """Add or replace the manifest entry for ``path``; return the entry."""
    entry = {
        "dataset": dataset,
        "source": source,
        "retrieved_at": retrieved_at or now_utc(),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }
    entry.update(meta)
    manifest["files"][rel_key(raw_dir, path)] = entry
    return entry
