"""Load the hand-curated reference CSVs in data/reference/ (design decision 3)."""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_reference import DEFAULT_REFERENCE_DIR, read_csv  # noqa: E402,F401


def split_pipes(value: str | None) -> list[str]:
    """'27|47' -> ['27', '47']; blanks dropped."""
    return [v.strip() for v in (value or "").split("|") if v.strip()]


@dataclass(frozen=True)
class Corridor:
    corridor_id: str
    name: str
    routes_1946: tuple[str, ...]
    modern_routes: tuple[str, ...]
    rail_brt_status: str
    verdict_text: str
    verdict_class: str


def load_corridors(reference_dir: Path) -> list[Corridor]:
    _, rows = read_csv(reference_dir / "corridors.csv")
    return [
        Corridor(
            corridor_id=r["corridor_id"].strip(),
            name=r["name"].strip(),
            routes_1946=tuple(split_pipes(r["routes_1946"])),
            modern_routes=tuple(split_pipes(r["modern_routes"])),
            rail_brt_status=r["rail_brt_status"].strip(),
            verdict_text=r["verdict_text"].strip(),
            verdict_class=r["verdict_class"].strip(),
        )
        for r in rows
    ]


def load_overrides(reference_dir: Path) -> dict[str, tuple[list[str], str]]:
    """SEG_ID (as text) -> (routes, note) from cdot_to_1946.csv."""
    path = reference_dir / "cdot_to_1946.csv"
    if not path.is_file():
        return {}
    _, rows = read_csv(path)
    return {r["SEG_ID"].strip(): (split_pipes(r["routes_1946"]), (r.get("note") or "").strip())
            for r in rows if (r.get("SEG_ID") or "").strip()}


# ------------------------------------------------------------- tundria 1946 list

_TAG_RE = re.compile(r"<[^>]+>")
_ROUTE_CELL_RE = re.compile(r"\d{1,3}")


def tundria_routes_1946(html_text: str) -> set[str]:
    """Streetcar route numbers listed on the GS Tram Site's Denver 1946 page.

    The page lists each route as a cell holding only the number, after the
    'STREETCAR ROUTES' heading. Text is split on tags, and every chunk after
    that heading that is just a 1-3 digit number counts as a route. The page
    is untrusted input: it is only scanned as text, never rendered or executed.
    """
    import html as _html

    text = _html.unescape(_TAG_RE.sub("\n", html_text)).replace("﻿", "")
    chunks = [c.strip() for c in text.splitlines() if c.strip()]
    try:
        start = chunks.index("STREETCAR ROUTES")
    except ValueError:
        raise ValueError("tundria page has no 'STREETCAR ROUTES' heading; has the page changed?") from None
    routes = {c for c in chunks[start + 1:] if _ROUTE_CELL_RE.fullmatch(c)}
    if len(routes) < 10:
        raise ValueError(f"only {len(routes)} route numbers found on the tundria page; has the page changed?")
    return {str(int(r)) for r in routes}


def load_tundria_routes(raw_dir: Path) -> set[str]:
    path = raw_dir / "tundria" / "denver-1946.html"
    return tundria_routes_1946(path.read_text(encoding="utf-8", errors="replace"))
