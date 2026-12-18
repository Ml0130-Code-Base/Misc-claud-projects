"""Download source data into data/raw/ and record it in the manifest.

Design decision 8 and the data-provenance spec. Sources:

  cdot     CDOT Historic Streetcar Lines, layer 3 (Electric_Streetcar),
           as GeoJSON in EPSG:4326
  tundria  The GS Tram Site's Denver 1946 page (the 1946 route list)
  lodes    LODES8 Colorado od_main + od_aux (JT00) for the newest year
           listed, plus the block crosswalk
  rtd      RTD GTFS static feed. Manual only: RTD asks for its licence to be
           accepted in a browser before downloading, so this script never
           downloads it. It prints where to save the file, and the file is
           then registered with --register-manual.

Usage (from projects/denver-rail/):
    .\\.venv\\Scripts\\python.exe -I scripts\\fetch.py              # fetch what's missing
    .\\.venv\\Scripts\\python.exe -I scripts\\fetch.py --refresh    # re-download everything
    .\\.venv\\Scripts\\python.exe -I scripts\\fetch.py --only cdot lodes
    .\\.venv\\Scripts\\python.exe -I scripts\\fetch.py --register-manual data\\raw\\rtd\\google_transit.zip --dataset rtd

Files already in the manifest whose SHA-256 still matches are skipped unless
--refresh is given. Exits non-zero if any requested source is missing at the
end, after printing its URL and the path where a manual download should go.

Downloaded files are untrusted data. They are written by path and never
executed or imported.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import sys
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest as mf  # noqa: E402

USER_AGENT = "denver-rail-pipeline/0.1 (research; python-urllib)"
TIMEOUT_S = 120

CDOT_BASE = (
    "https://services.arcgis.com/yzB9WM8W0BO3Ql7d/arcgis/rest/services/"
    "Historic_Streetcar_Lines_of_Colorado/FeatureServer"
)
CDOT_URL = f"{CDOT_BASE}/3/query?where=1%3D1&outFields=*&outSR=4326&f=geojson"
TUNDRIA_URL = "http://tundria.com/trams/USA/Denver-1946.php"  # HTTPS cert is for another host
LODES_STATE_URL = "https://lehd.ces.census.gov/data/lodes/LODES8/co/"
LODES_OD_URL = LODES_STATE_URL + "od/"
RTD_GTFS_PAGE = "https://www.rtd-denver.com/open-records/open-spatial-information/gtfs"
RTD_GTFS_URL = "https://www.rtd-denver.com/files/gtfs/google_transit.zip"

SOURCES = ("cdot", "tundria", "lodes", "rtd")


@dataclass
class Result:
    fetched: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str, Path, str]] = field(default_factory=list)  # (dataset, url, path, reason)


class FetchError(Exception):
    pass


# ---------------------------------------------------------------- downloads

def download(url: str, dest: Path) -> None:
    """Stream ``url`` to ``dest`` via a temporary .part file."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp, part.open("wb") as out:
            while chunk := resp.read(1 << 20):
                out.write(chunk)
    except (urllib.error.URLError, OSError, ValueError) as e:
        part.unlink(missing_ok=True)
        raise FetchError(f"{type(e).__name__}: {e}") from e
    if part.stat().st_size == 0:
        part.unlink()
        raise FetchError("empty response")
    part.replace(dest)


def read_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise FetchError(f"{type(e).__name__}: {e}") from e


def is_current(raw_dir: Path, manifest: dict, path: Path) -> bool:
    if not path.is_file():
        return False
    entry = manifest["files"].get(mf.rel_key(raw_dir, path))
    return bool(entry) and entry.get("sha256") == mf.sha256_file(path)


def fetch_one(raw_dir: Path, manifest: dict, result: Result, *, dataset: str, url: str,
              dest: Path, refresh: bool, **meta) -> None:
    key = mf.rel_key(raw_dir, dest)
    if not refresh and is_current(raw_dir, manifest, dest):
        result.skipped.append(key)
        return
    try:
        download(url, dest)
    except FetchError as e:
        result.failed.append((dataset, url, dest, str(e)))
        return
    mf.record(raw_dir, manifest, dest, source=url, dataset=dataset, **meta)
    mf.save(raw_dir, manifest)
    result.fetched.append(key)


# ---------------------------------------------------------------- LODES

LODES_MAIN_RE = re.compile(r"co_od_main_JT00_(\d{4})\.csv\.gz")
LODES_AUX_RE = re.compile(r"co_od_aux_JT00_(\d{4})\.csv\.gz")


def pick_latest_lodes_year(listing: str) -> int:
    """Newest year that has both od_main and od_aux JT00 files in a directory listing."""
    main = {int(y) for y in LODES_MAIN_RE.findall(listing)}
    aux = {int(y) for y in LODES_AUX_RE.findall(listing)}
    both = main & aux
    if not both:
        raise FetchError("no year with both co_od_main_JT00 and co_od_aux_JT00 in the listing")
    return max(both)


def fetch_lodes(raw_dir: Path, manifest: dict, result: Result, *, refresh: bool,
                od_url: str = LODES_OD_URL, state_url: str = LODES_STATE_URL,
                listing_url: str | None = None) -> None:
    listing_url = listing_url or od_url
    try:
        year = pick_latest_lodes_year(read_text(listing_url))
    except FetchError as e:
        result.failed.append(("lodes", listing_url, raw_dir / "lodes", f"could not list LODES years: {e}"))
        return
    lodes_dir = raw_dir / "lodes"
    for kind in ("main", "aux"):
        name = f"co_od_{kind}_JT00_{year}.csv.gz"
        fetch_one(raw_dir, manifest, result, dataset="lodes", url=od_url + name,
                  dest=lodes_dir / name, refresh=refresh, lodes_year=year, job_type="JT00")
    fetch_one(raw_dir, manifest, result, dataset="lodes", url=state_url + "co_xwalk.csv.gz",
              dest=lodes_dir / "co_xwalk.csv.gz", refresh=refresh, lodes_year=year)


# ---------------------------------------------------------------- GTFS metadata

def gtfs_metadata(zip_path: Path) -> dict:
    """Feed dates from feed_info.txt and calendar.txt (no files are extracted)."""
    meta: dict = {}
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        if "feed_info.txt" in names:
            with z.open("feed_info.txt") as f:
                rows = list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))
            if rows:
                for k in ("feed_publisher_name", "feed_version", "feed_start_date", "feed_end_date"):
                    if rows[0].get(k):
                        meta[k] = rows[0][k].strip()
        if "calendar.txt" in names:
            with z.open("calendar.txt") as f:
                rows = list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig")))
            starts = [r["start_date"].strip() for r in rows if r.get("start_date")]
            ends = [r["end_date"].strip() for r in rows if r.get("end_date")]
            if starts:
                meta["calendar_start_date"] = min(starts)
            if ends:
                meta["calendar_end_date"] = max(ends)
    return meta


# ---------------------------------------------------------------- manual files

def register_manual(raw_dir: Path, manifest: dict, path: Path, dataset: str) -> dict:
    path = path.resolve()
    try:
        path.relative_to(raw_dir.resolve())
    except ValueError:
        raise FetchError(f"{path} is not inside {raw_dir}") from None
    if not path.is_file():
        raise FetchError(f"{path} does not exist")
    meta = {}
    if dataset == "rtd":
        meta = gtfs_metadata(path)
        meta["licence_page"] = RTD_GTFS_PAGE
    entry = mf.record(raw_dir, manifest, path, source="manual", dataset=dataset, **meta)
    mf.save(raw_dir, manifest)
    return entry


def check_rtd(raw_dir: Path, manifest: dict, result: Result) -> None:
    dest = raw_dir / "rtd" / "google_transit.zip"
    if is_current(raw_dir, manifest, dest):
        result.skipped.append(mf.rel_key(raw_dir, dest))
        return
    reason = ("manual download required: accept the licence at " + RTD_GTFS_PAGE
              + ", save the zip here, then run fetch.py --register-manual "
              + str(dest) + " --dataset rtd")
    if dest.is_file():
        reason = "file present but not registered (or changed since): run fetch.py --register-manual " + str(dest) + " --dataset rtd"
    result.failed.append(("rtd", RTD_GTFS_URL, dest, reason))


# ---------------------------------------------------------------- main

def run(raw_dir: Path, only: list[str], refresh: bool) -> Result:
    manifest = mf.load(raw_dir)
    result = Result()
    if "cdot" in only:
        fetch_one(raw_dir, manifest, result, dataset="cdot", url=CDOT_URL,
                  dest=raw_dir / "cdot" / "electric_streetcar.geojson", refresh=refresh,
                  layer=3, layer_name="Electric_Streetcar", query_url=CDOT_URL)
    if "tundria" in only:
        fetch_one(raw_dir, manifest, result, dataset="tundria", url=TUNDRIA_URL,
                  dest=raw_dir / "tundria" / "denver-1946.html", refresh=refresh)
    if "lodes" in only:
        fetch_lodes(raw_dir, manifest, result, refresh=refresh)
    if "rtd" in only:
        check_rtd(raw_dir, manifest, result)
    return result


def report(result: Result) -> int:
    for k in result.fetched:
        print(f"fetched  {k}")
    for k in result.skipped:
        print(f"current  {k}")
    for dataset, url, path, reason in result.failed:
        print(f"MISSING  {dataset}")
        print(f"         url:      {url}")
        print(f"         save to:  {path}")
        print(f"         reason:   {reason}")
    if result.failed:
        print(f"{len(result.failed)} source(s) missing. Download them by hand to the paths above, "
              "then register each with --register-manual.")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--raw-dir", type=Path, default=mf.DEFAULT_RAW_DIR)
    p.add_argument("--only", nargs="+", choices=SOURCES, default=list(SOURCES))
    p.add_argument("--refresh", action="store_true", help="re-download files already in the manifest")
    p.add_argument("--register-manual", type=Path, metavar="PATH",
                   help="record a hand-placed file under data/raw/ as source 'manual'")
    p.add_argument("--dataset", choices=SOURCES, help="dataset name for --register-manual")
    args = p.parse_args(argv)

    if args.register_manual:
        if not args.dataset:
            p.error("--register-manual needs --dataset")
        try:
            entry = register_manual(args.raw_dir, mf.load(args.raw_dir), args.register_manual, args.dataset)
        except (FetchError, zipfile.BadZipFile) as e:
            print(f"could not register: {e}")
            return 1
        print(f"registered {args.register_manual} as manual {args.dataset}: "
              f"{entry['bytes']} bytes, sha256 {entry['sha256']}")
        for k, v in entry.items():
            if k not in ("dataset", "source", "bytes", "sha256", "retrieved_at"):
                print(f"  {k}: {v}")
        return 0

    return report(run(args.raw_dir, args.only, args.refresh))


if __name__ == "__main__":
    sys.exit(main())
