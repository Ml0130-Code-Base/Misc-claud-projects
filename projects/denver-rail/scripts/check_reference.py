"""Validate the hand-curated CSVs in data/reference/.

Checks (design decision 3, task 2.6):
- every reference file exists and has its required columns
- corridor ids in corridors.csv are present and unique
- verdict_class is one of the five allowed classes
- through-pair corridor ids exist in corridors.csv

Usage (from projects/denver-rail/):
    .\\.venv\\Scripts\\python.exe -I scripts\\check_reference.py [reference_dir]

Exits 0 when everything passes, 1 with one line per problem otherwise.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_REFERENCE_DIR = PROJECT_DIR / "data" / "reference"

VERDICT_CLASSES = ("built-or-building", "returning", "next-candidate", "feeder-only", "leave")

REQUIRED_COLUMNS: dict[str, tuple[str, ...]] = {
    "corridors.csv": (
        "corridor_id", "name", "routes_1946", "modern_routes",
        "rail_brt_status", "verdict_text", "verdict_class",
    ),
    "cdot_to_1946.csv": ("SEG_ID", "routes_1946", "note"),
    "ridership.csv": ("route", "ridership_2019", "ridership_2024", "pct_change", "source"),
    "planned.csv": (
        "project", "mode", "status", "target_year", "source_route",
        "from_stop", "to_stop", "as_of",
    ),
    "through_pairs_1946.csv": ("pair_id", "description", "corridor_a", "corridor_b"),
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Return (header, rows) of a UTF-8 CSV. A BOM, if present, is dropped."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def check(reference_dir: Path) -> list[str]:
    """Return a list of problems found; empty means the reference data is valid."""
    errors: list[str] = []
    tables: dict[str, list[dict[str, str]]] = {}

    for name, required in REQUIRED_COLUMNS.items():
        path = reference_dir / name
        if not path.is_file():
            errors.append(f"{name}: file is missing")
            continue
        header, rows = read_csv(path)
        missing = [c for c in required if c not in header]
        if missing:
            errors.append(f"{name}: missing column(s) {', '.join(missing)}")
            continue
        tables[name] = rows

    corridor_ids: set[str] = set()
    for i, row in enumerate(tables.get("corridors.csv", []), start=2):
        cid = (row.get("corridor_id") or "").strip()
        if not cid:
            errors.append(f"corridors.csv line {i}: corridor_id is empty")
        elif cid in corridor_ids:
            errors.append(f"corridors.csv line {i}: duplicate corridor_id '{cid}'")
        else:
            corridor_ids.add(cid)
        verdict = (row.get("verdict_class") or "").strip()
        if verdict not in VERDICT_CLASSES:
            errors.append(
                f"corridors.csv line {i}: verdict_class '{verdict}' is not one of "
                + ", ".join(VERDICT_CLASSES)
            )

    if "corridors.csv" in tables:
        for i, row in enumerate(tables.get("through_pairs_1946.csv", []), start=2):
            for col in ("corridor_a", "corridor_b"):
                cid = (row.get(col) or "").strip()
                if cid not in corridor_ids:
                    errors.append(
                        f"through_pairs_1946.csv line {i}: {col} '{cid}' is not a corridor_id in corridors.csv"
                    )

    return errors


def main(argv: list[str]) -> int:
    reference_dir = Path(argv[1]) if len(argv) > 1 else DEFAULT_REFERENCE_DIR
    errors = check(reference_dir)
    for e in errors:
        print(e)
    if errors:
        print(f"{len(errors)} problem(s) in {reference_dir}")
        return 1
    print(f"Reference data OK: {reference_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
