"""Check that every raw file still matches its manifest entry.

Data-provenance spec ("Raw files untouched"). Exits non-zero if:
- a file listed in the manifest is missing, or its SHA-256 or size differs
- a file under data/raw/ is not in the manifest (register it, or remove it)

Usage (from projects/denver-rail/):
    .\\.venv\\Scripts\\python.exe -I scripts\\verify_raw.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest as mf  # noqa: E402

IGNORED_NAMES = {mf.MANIFEST_NAME, mf.MANIFEST_NAME + ".tmp", ".gitkeep"}


def verify(raw_dir: Path) -> list[str]:
    problems: list[str] = []
    manifest = mf.load(raw_dir)
    files = manifest["files"]
    for key, entry in sorted(files.items()):
        path = raw_dir / key
        if not path.is_file():
            problems.append(f"missing     {key}")
            continue
        if path.stat().st_size != entry.get("bytes"):
            problems.append(f"size differs {key}: {path.stat().st_size} != {entry.get('bytes')}")
        elif mf.sha256_file(path) != entry.get("sha256"):
            problems.append(f"sha differs {key}")
    if raw_dir.is_dir():
        for path in sorted(raw_dir.rglob("*")):
            if path.is_file() and path.name not in IGNORED_NAMES and not path.name.endswith(".part"):
                key = mf.rel_key(raw_dir, path)
                if key not in files:
                    problems.append(f"unrecorded  {key}")
    return problems


def main(argv: list[str]) -> int:
    raw_dir = Path(argv[1]) if len(argv) > 1 else mf.DEFAULT_RAW_DIR
    problems = verify(raw_dir)
    for p in problems:
        print(p)
    if problems:
        print(f"{len(problems)} problem(s) in {raw_dir}")
        return 1
    print(f"Raw data OK: {len(mf.load(raw_dir)['files'])} file(s) match the manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
