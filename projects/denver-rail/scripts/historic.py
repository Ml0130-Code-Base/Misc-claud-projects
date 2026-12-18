"""Build the clean historic streetcar layer (historic-corridors spec).

Reads the raw CDOT layer-3 (Electric_Streetcar) GeoJSON and writes
data/clean/historic.geojson plus data/clean/historic_report.json.

Steps:
1. Coordinates: EPSG:4326 is used as-is. EPSG:26913 (NAD83 / UTM 13N, CDOT's
   native CRS) is converted to lon/lat. Any other CRS stops the run.
2. Filters (design decision 10): keep a feature when at least one entry in
   COUNTY is an RTD county, and it was in service in 1946
   (OPS_START year <= 1946 <= OPS_END year; a missing OPS_START counts as
   before 1946 and is reported). Dropped features are counted by reason.
3. route_1946 (design decision 3): an override row in cdot_to_1946.csv wins.
   Otherwise the trailing comma-separated integers in LINE_NM are used, but
   only if every number is a known 1946 route (in corridors.csv or on the
   tundria 1946 list). Otherwise route_1946 is left empty and the feature is
   reported as unmatched with its raw LINE_NM.
4. Verdicts: corridor_id, verdict_text and verdict_class are taken from the
   corridors.csv corridor whose routes_1946 shares a route with the feature.

Every CDOT attribute is kept unchanged. The added fields are route_1946,
match_method, corridor_id, corridor_name, verdict_text and verdict_class.
The run stops if any of them would overwrite a source field.

Usage (from projects/denver-rail/):
    .\\.venv\\Scripts\\python.exe -I scripts\\historic.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geo  # noqa: E402
import reference as ref  # noqa: E402

PROJECT_DIR = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_DIR / "data" / "raw"
CLEAN_DIR = PROJECT_DIR / "data" / "clean"
RAW_FILE = RAW_DIR / "cdot" / "electric_streetcar.geojson"

YEAR = 1946
RTD_COUNTIES = ("Adams", "Arapahoe", "Boulder", "Broomfield", "Denver", "Douglas", "Jefferson")
# Rough box around the seven RTD counties (lon/lat), for the coordinate check.
METRO_BBOX = (-105.75, 39.10, -103.70, 40.30)

ADDED_FIELDS = ("route_1946", "match_method", "corridor_id", "corridor_name", "verdict_text", "verdict_class")

_TRAILING_NUMBERS_RE = re.compile(r"((?:,\s*\d+\s*)+)$")
_EPSG_RE = re.compile(r"EPSG:+(\d+)", re.I)


class HistoricError(Exception):
    pass


# ---------------------------------------------------------------- CRS

def crs_code(fc: dict) -> int:
    """EPSG code declared by a GeoJSON FeatureCollection (4326 if none, per RFC 7946)."""
    name = ((fc.get("crs") or {}).get("properties") or {}).get("name", "")
    if not name or "CRS84" in name.upper():
        return 4326
    m = _EPSG_RE.search(name)
    if not m:
        raise HistoricError(f"unrecognised CRS name {name!r}")
    return int(m.group(1))


def reproject(fc: dict) -> dict:
    """Return the collection in EPSG:4326, converting from UTM 13N if needed."""
    code = crs_code(fc)
    if code == 4326:
        return fc
    if code not in (26913, 32613):
        raise HistoricError(f"CRS EPSG:{code} is not supported; re-fetch with outSR=4326")

    def conv(coords):
        if coords and isinstance(coords[0], (int, float)):
            lon, lat = geo.utm13_to_lonlat(coords[0], coords[1])
            return [lon, lat, *coords[2:]]
        return [conv(c) for c in coords]

    out = dict(fc)
    out["features"] = [
        {**f, "geometry": ({**f["geometry"], "coordinates": conv(f["geometry"]["coordinates"])}
                           if f.get("geometry") else None)}
        for f in fc["features"]
    ]
    out["crs"] = {"type": "name", "properties": {"name": "EPSG:4326"}}
    return out


def iter_coords(geometry: dict | None):
    if not geometry:
        return
    stack = [geometry["coordinates"]]
    while stack:
        c = stack.pop()
        if c and isinstance(c[0], (int, float)):
            yield c[0], c[1]
        else:
            stack.extend(c)


# ---------------------------------------------------------------- filters

def year_of(epoch_ms) -> int | None:
    if epoch_ms is None or epoch_ms == "":
        return None
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=float(epoch_ms))).year


def counties_of(value: str | None) -> list[str]:
    return [c.strip() for c in (value or "").split(",") if c.strip()]


def in_rtd_area(props: dict) -> bool:
    rtd = {c.lower() for c in RTD_COUNTIES}
    return any(c.lower() in rtd for c in counties_of(props.get("COUNTY")))


def drop_reason(props: dict) -> str | None:
    """Why a feature is excluded, or None to keep it."""
    if not in_rtd_area(props):
        return "outside_rtd_counties"
    start, end = year_of(props.get("OPS_START")), year_of(props.get("OPS_END"))
    if start is not None and start > YEAR:
        return "opened_after_1946"
    if end is None:
        return "no_end_date"
    if end < YEAR:
        return "closed_before_1946"
    return None


# ---------------------------------------------------------------- matching

def parse_line_routes(line_nm: str | None) -> list[str]:
    """Trailing comma-separated integers of LINE_NM: '..., 27, 47' -> ['27', '47']."""
    m = _TRAILING_NUMBERS_RE.search(line_nm or "")
    if not m:
        return []
    return [str(int(x)) for x in re.findall(r"\d+", m.group(1))]


def match_routes(props: dict, overrides: dict, known: set[str]) -> tuple[list[str], str, list[str]]:
    """(routes, method, parsed) where method is 'override', 'line_nm' or 'none'."""
    seg = str(props.get("SEG_ID", "")).strip()
    parsed = parse_line_routes(props.get("LINE_NM"))
    if seg in overrides and overrides[seg][0]:
        return overrides[seg][0], "override", parsed
    if parsed and all(r in known for r in parsed):
        return parsed, "line_nm", parsed
    return [], "none", parsed


def corridors_for(routes: list[str], corridors: list[ref.Corridor]) -> list[ref.Corridor]:
    """Corridors sharing a route with ``routes``, in the order the routes are listed."""
    out: list[ref.Corridor] = []
    for r in routes:
        for c in corridors:
            if r in c.routes_1946 and c not in out:
                out.append(c)
    return out


# ---------------------------------------------------------------- build

def build(raw_fc: dict, corridors: list[ref.Corridor], overrides: dict,
          tundria_routes: set[str]) -> tuple[dict, dict]:
    fc = reproject(raw_fc)
    known = set(tundria_routes) | {r for c in corridors for r in c.routes_1946}

    dropped: dict[str, int] = {}
    kept: list[dict] = []
    report: dict = {
        "source_features": len(fc["features"]),
        "missing_ops_start_kept": [],
        "unmatched": [],
        "routes_without_corridor": [],
        "multi_corridor": [],
        "outside_metro_bbox": [],
        "override_unused": [],
    }
    used_overrides: set[str] = set()

    for f in fc["features"]:
        props = f.get("properties") or {}
        clash = [k for k in ADDED_FIELDS if k in props]
        if clash:
            raise HistoricError(f"source feature already has field(s) {clash}; refusing to overwrite")
        reason = drop_reason(props)
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
        seg = str(props.get("SEG_ID", "")).strip()
        if props.get("OPS_START") in (None, ""):
            report["missing_ops_start_kept"].append({"SEG_ID": seg, "LINE_NM": props.get("LINE_NM")})

        routes, method, parsed = match_routes(props, overrides, known)
        if method == "override":
            used_overrides.add(seg)
        if method == "none":
            report["unmatched"].append({
                "SEG_ID": seg,
                "LINE_NM": props.get("LINE_NM"),
                "parsed_numbers": parsed,
                "unknown_numbers": [p for p in parsed if p not in known],
            })

        added = {"route_1946": "|".join(routes), "match_method": method,
                 "corridor_id": "", "corridor_name": "", "verdict_text": "", "verdict_class": ""}
        matched = corridors_for(routes, corridors)
        if matched:
            c = matched[0]
            added.update(corridor_id=c.corridor_id, corridor_name=c.name,
                         verdict_text=c.verdict_text, verdict_class=c.verdict_class)
            if len(matched) > 1:
                report["multi_corridor"].append({"SEG_ID": seg, "route_1946": added["route_1946"],
                                                 "corridor_ids": [m.corridor_id for m in matched],
                                                 "used": c.corridor_id})
        elif routes:
            report["routes_without_corridor"].append({"SEG_ID": seg, "route_1946": added["route_1946"],
                                                      "LINE_NM": props.get("LINE_NM")})

        lo_lon, lo_lat, hi_lon, hi_lat = METRO_BBOX
        if any(not (lo_lon <= x <= hi_lon and lo_lat <= y <= hi_lat) for x, y in iter_coords(f.get("geometry"))):
            report["outside_metro_bbox"].append(seg)

        kept.append({"type": "Feature", "geometry": f.get("geometry"), "properties": {**props, **added}})

    represented = {f["properties"]["corridor_id"] for f in kept if f["properties"]["corridor_id"]}
    report.update(
        kept=len(kept),
        dropped=dict(sorted(dropped.items())),
        matched_by={m: sum(1 for f in kept if f["properties"]["match_method"] == m)
                    for m in ("override", "line_nm", "none")},
        unrepresented_corridors=[c.corridor_id for c in corridors if c.corridor_id not in represented],
        override_unused=sorted(set(overrides) - used_overrides),
        known_routes=sorted(known, key=int),
        year=YEAR,
        rtd_counties=list(RTD_COUNTIES),
    )
    out_fc = {"type": "FeatureCollection", "name": "historic_1946",
              "crs": {"type": "name", "properties": {"name": "EPSG:4326"}}, "features": kept}
    return out_fc, report


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False)
        f.write("\n")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Build data/clean/historic.geojson")
    p.add_argument("--raw-file", type=Path, default=RAW_FILE)
    p.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="for the tundria page")
    p.add_argument("--reference-dir", type=Path, default=ref.DEFAULT_REFERENCE_DIR)
    p.add_argument("--clean-dir", type=Path, default=CLEAN_DIR)
    args = p.parse_args(argv)

    try:
        with args.raw_file.open(encoding="utf-8") as f:
            raw_fc = json.load(f)
        corridors = ref.load_corridors(args.reference_dir)
        overrides = ref.load_overrides(args.reference_dir)
        tundria = ref.load_tundria_routes(args.raw_dir)
        fc, report = build(raw_fc, corridors, overrides, tundria)
    except (OSError, ValueError, KeyError, HistoricError) as e:
        print(f"historic: {type(e).__name__}: {e}")
        return 1

    write_json(args.clean_dir / "historic.geojson", fc)
    write_json(args.clean_dir / "historic_report.json", report)
    print(f"historic: kept {report['kept']} of {report['source_features']} features; "
          f"dropped {report['dropped']}; matched {report['matched_by']}")
    print(f"historic: {len(report['unmatched'])} unmatched, "
          f"{len(report['unrepresented_corridors'])} unrepresented corridor(s), "
          f"{len(report['multi_corridor'])} multi-corridor, "
          f"{len(report['outside_metro_bbox'])} outside metro box")
    return 0


if __name__ == "__main__":
    sys.exit(main())
