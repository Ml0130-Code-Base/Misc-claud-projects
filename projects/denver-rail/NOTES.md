# Notes

A dated, append-only working log for the pipeline. Add new entries at the bottom, and don't edit earlier ones.

## 2026-11-23: source URLs re-checked (task 3.1)

| Source | URL | Result |
|---|---|---|
| CDOT historic streetcars, layer 3 (`Electric_Streetcar`) | `https://services.arcgis.com/yzB9WM8W0BO3Ql7d/arcgis/rest/services/Historic_Streetcar_Lines_of_Colorado/FeatureServer/3/query?where=1%3D1&outFields=*&outSR=4326&f=geojson` | HTTP 200, 633,509 bytes |
| RTD GTFS static feed | `https://www.rtd-denver.com/files/gtfs/google_transit.zip` | HTTP 308, redirecting to `https://www.rtd-denver.com/api/download?feedType=gtfs&filename=google_transit.zip`, which returns HTTP 307. Downloading by hand stays the planned route (licence page). |
| LODES8 Colorado OD directory | `https://lehd.ces.census.gov/data/lodes/LODES8/co/od/` | Lists `co_od_main_JT00` and `co_od_aux_JT00` for 2021 to 2024. The newest year is 2024. |
| LODES8 Colorado crosswalk | `https://lehd.ces.census.gov/data/lodes/LODES8/co/co_xwalk.csv.gz` | HTTP 200 |
| tundria (GS Tram Site) Denver 1946 | `http://tundria.com/trams/USA/Denver-1946.php` | HTTP 200 over plain HTTP. HTTPS fails because the certificate is issued for `preview.infomaniak.website`, so the page is fetched over HTTP. It shows the network as of 13 May 1946, after route 50 was abandoned. |

Observations:

- The tundria 1946 page lists 20 streetcar route numbers: 1, 2, 3, 5, 6, 7, 8, 10, 14, 20, 28, 40, 61, 64, 72, 75, 81, 82, 83 and 84. It also lists post-1946 closure dates for each route.
- Several numbers at the end of CDOT `LINE_NM` values are not on that list. One example is `17th Avenue Line, 27, 47`. Under design decision 3, those features count as unmatched unless `corridors.csv` names the numbers or an override row covers them. Expect more manual work in task 4.6 than the estimated 34 segments.

## 2026-11-23: first fetch (task 3.6, partial)

- CDOT layer 3, LODES and tundria were downloaded and recorded in `data/raw/manifest.json`.
- LODES: data year **2024**, job type JT00. Files: `co_od_main_JT00_2024.csv.gz` (14,689,386 bytes), `co_od_aux_JT00_2024.csv.gz` (466,877 bytes) and `co_xwalk.csv.gz` (2,403,465 bytes).
- RTD GTFS is **not downloaded yet**. It needs a manual download after the licence is accepted, then registration with `fetch.py --register-manual`. Its feed dates will be recorded here once it is registered.

## 2026-11-23: CDOT schema check (task 4.1)

- Layer 3 (`Electric_Streetcar`) has 481 features, all `LineString`. It declares `EPSG:4326`. Its bounding box is lon -108.73 to -104.50, lat 37.16 to 40.61 (statewide).
- Fields: `ACCURACY`, `CITY`, `CNSTRCTN_CO`, `CNSTRCTN_DT`, `COMPASS_NO`, `COUNTY`, `DATA_STATUS`, `EXIS_COND`, `HIST_SIG`, `LINE_ID`, `LINE_NM`, `OBJECTID`, `OPERATING_CO`, `OPS_END`, `OPS_START`, `OTHER_NOTE`, `PROP_TYPE`, `Photo1`, `Photo2`, `SEG_ID`, `SOURCE`, `Shape__Length`, `TECH_CBL`, `TECH_DESCRIPTION`, `TECH_ELEC`, `TECH_GAUGE`, `TECH_HORSE`, `TRACK_STATUS`, `VERI_DATE` and `VERI_HIST`. This is a superset of the fields in the design, so nothing is missing.
- `SEG_ID` holds text such as `BR&UC- 8`, not a number. `cdot_to_1946.csv` keys on it as text.
- RTD-county segments: **266** (the design says 265). Segments in service in 1946, counting a missing start as before 1946: **86** (the design says about 85). The difference is the one RTD-county segment with no `OPS_START`. Every segment has an `OPS_END`.
- No schema change, so the design stands.

## 2026-11-23: correction and first trial match (task 4.3 and 4.4 trial)

- Correction to the 4.1 entry: the one RTD-county segment with no `OPS_START` is **not** among the 86 kept, because it closed before 1946. The design's "about 85" was simply off by one.
- Filter result: **86 kept**. Of the 395 dropped, 180 closed before 1946 and 215 are outside the RTD counties. All kept geometry falls inside the metro box.
- A trial match with an empty `corridors.csv`, so only the 20 tundria routes count as known: **14** matched by `LINE_NM` and **72** unmatched. Of the unmatched, 35 have no trailing number. The rest carry numbers that are not on the tundria 13 May 1946 list: 4, 9, 11, 16, 17, 18, 19, 21, 22, 23, 25, 26, 27, 29, 30, 33, 47 and 71, plus the `167` anomaly.
- Implication: matching depends on the 1946 routes listed in `corridors.csv`, which come from the handover. Any number still unknown after that needs an override row (task 4.6).
