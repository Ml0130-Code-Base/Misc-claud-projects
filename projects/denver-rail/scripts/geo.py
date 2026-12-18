"""Metro-scale geometry helpers using only the standard library.

Design decision 2: everything happens within about 60 km of downtown Denver,
so coordinates are projected to local metres with an equirectangular
projection centred on 39.74 N. Distance error stays well under 1% across the
seven RTD counties, which is enough for buffering, nearest-distance checks and
grid binning.

Coordinates in and out are (lon, lat) tuples in EPSG:4326, matching GeoJSON
order. Projected coordinates are (x, y) in metres, x east and y north of the
origin.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

# Projection origin: downtown Denver (Civic Center), latitude per design.
ORIGIN_LON = -104.99
ORIGIN_LAT = 39.74

# Mean Earth radius (IUGG), metres.
EARTH_RADIUS_M = 6_371_008.8

_M_PER_DEG_LAT = math.pi * EARTH_RADIUS_M / 180.0
_M_PER_DEG_LON = _M_PER_DEG_LAT * math.cos(math.radians(ORIGIN_LAT))

LonLat = tuple[float, float]
XY = tuple[float, float]


def to_xy(lon: float, lat: float) -> XY:
    """Project lon/lat degrees to local metres."""
    return ((lon - ORIGIN_LON) * _M_PER_DEG_LON, (lat - ORIGIN_LAT) * _M_PER_DEG_LAT)


def to_lonlat(x: float, y: float) -> LonLat:
    """Inverse of :func:`to_xy`."""
    return (ORIGIN_LON + x / _M_PER_DEG_LON, ORIGIN_LAT + y / _M_PER_DEG_LAT)


def haversine_m(a: LonLat, b: LonLat) -> float:
    """Great-circle distance in metres. Used as the reference in tests."""
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def distance_m(a: LonLat, b: LonLat) -> float:
    """Planar distance in metres between two lon/lat points."""
    ax, ay = to_xy(*a)
    bx, by = to_xy(*b)
    return math.hypot(bx - ax, by - ay)


def point_segment_distance_xy(p: XY, a: XY, b: XY) -> float:
    """Distance in metres from projected point ``p`` to segment ``a``-``b``."""
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq == 0.0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def point_line_distance_m(p: LonLat, line: Sequence[LonLat]) -> float:
    """Shortest distance in metres from a lon/lat point to a lon/lat polyline."""
    if not line:
        raise ValueError("line has no points")
    pxy = to_xy(*p)
    pts = [to_xy(*c) for c in line]
    if len(pts) == 1:
        return math.hypot(pxy[0] - pts[0][0], pxy[1] - pts[0][1])
    return min(point_segment_distance_xy(pxy, pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def line_length_m(line: Sequence[LonLat]) -> float:
    """Length in metres of a lon/lat polyline."""
    return sum(distance_m(line[i], line[i + 1]) for i in range(len(line) - 1))


def sample_line(line: Sequence[LonLat], spacing_m: float) -> list[LonLat]:
    """Points every ``spacing_m`` metres along a polyline, plus both ends.

    The first point is the line's start. Further points fall at whole
    multiples of ``spacing_m`` along the line. The line's end is always
    included, unless it coincides with the last sampled point.
    A 1 km line sampled at 50 m gives 21 points.
    """
    if spacing_m <= 0:
        raise ValueError("spacing_m must be positive")
    if not line:
        return []
    pts = [to_xy(*c) for c in line]
    out: list[XY] = [pts[0]]
    travelled = 0.0  # distance along the line at the start of the current segment
    next_at = spacing_m
    for i in range(len(pts) - 1):
        (ax, ay), (bx, by) = pts[i], pts[i + 1]
        seg = math.hypot(bx - ax, by - ay)
        while seg > 0 and next_at <= travelled + seg + 1e-9:
            t = (next_at - travelled) / seg
            out.append((ax + t * (bx - ax), ay + t * (by - ay)))
            next_at += spacing_m
        travelled += seg
    end = pts[-1]
    last = out[-1]
    if math.hypot(end[0] - last[0], end[1] - last[1]) > 1e-6:
        out.append(end)
    return [to_lonlat(x, y) for x, y in out]


def grid_cell(lon: float, lat: float, size_m: float) -> tuple[int, int]:
    """Index (col, row) of the square grid cell of side ``size_m`` holding a point."""
    if size_m <= 0:
        raise ValueError("size_m must be positive")
    x, y = to_xy(lon, lat)
    return (math.floor(x / size_m), math.floor(y / size_m))


def grid_cell_center(cell: tuple[int, int], size_m: float) -> LonLat:
    """Lon/lat of the centre of a grid cell from :func:`grid_cell`."""
    col, row = cell
    return to_lonlat((col + 0.5) * size_m, (row + 0.5) * size_m)


# ---------------------------------------------------------------- UTM zone 13N
#
# CDOT's native CRS is NAD83 / UTM 13N (EPSG:26913). The fetch asks the server
# for EPSG:4326, but the historic stage can still convert a projected file
# (historic-corridors spec, "Source in a different projection"). Krüger
# series to third order in n, which is accurate to well under 1 mm inside the
# zone. NAD83 and WGS84 differ by about 1 m here, which is negligible for this map.

_GRS80_A = 6_378_137.0
_GRS80_F = 1 / 298.257222101
_UTM_K0 = 0.9996
_UTM_E0 = 500_000.0
_UTM13_LON0 = math.radians(-105.0)

_n = _GRS80_F / (2 - _GRS80_F)
_A = _GRS80_A / (1 + _n) * (1 + _n**2 / 4 + _n**4 / 64)
_ALPHA = (_n / 2 - 2 * _n**2 / 3 + 5 * _n**3 / 16, 13 * _n**2 / 48 - 3 * _n**3 / 5, 61 * _n**3 / 240)
_BETA = (_n / 2 - 2 * _n**2 / 3 + 37 * _n**3 / 96, _n**2 / 48 + _n**3 / 15, 17 * _n**3 / 480)
_DELTA = (2 * _n - 2 * _n**2 / 3 - 2 * _n**3, 7 * _n**2 / 3 - 8 * _n**3 / 5, 56 * _n**3 / 15)
_E2N = 2 * math.sqrt(_n) / (1 + _n)


def lonlat_to_utm13(lon: float, lat: float) -> XY:
    """(lon, lat) degrees to UTM zone 13N (easting, northing) metres."""
    phi = math.radians(lat)
    lam = math.radians(lon) - _UTM13_LON0
    t = math.sinh(math.atanh(math.sin(phi)) - _E2N * math.atanh(_E2N * math.sin(phi)))
    xi_p = math.atan2(t, math.cos(lam))
    eta_p = math.atanh(math.sin(lam) / math.sqrt(1 + t * t))
    xi = xi_p + sum(a * math.sin(2 * j * xi_p) * math.cosh(2 * j * eta_p) for j, a in enumerate(_ALPHA, 1))
    eta = eta_p + sum(a * math.cos(2 * j * xi_p) * math.sinh(2 * j * eta_p) for j, a in enumerate(_ALPHA, 1))
    return (_UTM_E0 + _UTM_K0 * _A * eta, _UTM_K0 * _A * xi)


def utm13_to_lonlat(easting: float, northing: float) -> LonLat:
    """UTM zone 13N (easting, northing) metres to (lon, lat) degrees."""
    xi = northing / (_UTM_K0 * _A)
    eta = (easting - _UTM_E0) / (_UTM_K0 * _A)
    xi_p = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    eta_p = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(_BETA, 1))
    chi = math.asin(math.sin(xi_p) / math.cosh(eta_p))
    phi = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(_DELTA, 1))
    lam = _UTM13_LON0 + math.atan2(math.sinh(eta_p), math.cos(xi_p))
    return (math.degrees(lam), math.degrees(phi))


def bbox(points: Iterable[LonLat]) -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat) of some points."""
    lons, lats = zip(*points)
    return (min(lons), min(lats), max(lons), max(lats))
