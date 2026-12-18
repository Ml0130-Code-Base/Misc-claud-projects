import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import _paths
import geo
import historic
import reference as ref

FX = _paths.FIXTURES_DIR / "historic"


def ms(year: int) -> int:
    return int(datetime(year, 6, 1, tzinfo=timezone.utc).timestamp() * 1000)


def feat(seg, line_nm, county="Denver", start=1900, end=1950, coords=None):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString",
                     "coordinates": coords or [[-104.99, 39.74], [-104.98, 39.75]]},
        "properties": {"OBJECTID": 1, "SEG_ID": seg, "LINE_NM": line_nm, "COUNTY": county,
                       "OPS_START": None if start is None else ms(start),
                       "OPS_END": None if end is None else ms(end),
                       "ACCURACY": "Estimated to Roadway Centerline", "SOURCE": "synthetic"},
    }


def fixture_fc():
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": "EPSG:4326"}},
        "features": [
            feat("DT- 1", "DCTramwayCo- 17th Avenue Line, 27, 47"),
            feat("DT- 2", "DCTramwayCo- Broadway Line, 3", county="Denver, Jefferson "),
            feat("DT- 3", "DCTramwayCo- Closed Line, 3", end=1941),
            feat("DT- 4", "DCTramwayCo- Late Line, 28", end=1951),
            feat("DT- 5", "DCTramwayCo- Old Line, 6", start=None, end=1950),
            feat("PP- 1", "Pikes Peak Line, 1", county="El Paso"),
            feat("INT- 1", "DL&G Golden Interurban"),
            feat("DT- 6", "DCTramwayCo- Berkeley- Elitch's Line, 167"),
            feat("DT- 7", "DCTramwayCo- Opened Late, 3", start=1947, end=1950),
        ],
    }


class Inputs(unittest.TestCase):
    def setUp(self):
        self.corridors = ref.load_corridors(FX)
        self.overrides = ref.load_overrides(FX)
        self.tundria = ref.tundria_routes_1946((FX / "tundria_1946.html").read_text())

    def build(self, fc=None):
        return historic.build(fc or fixture_fc(), self.corridors, self.overrides, self.tundria)

    def by_seg(self, fc):
        return {f["properties"]["SEG_ID"]: f for f in fc["features"]}


class TundriaTests(unittest.TestCase):
    def test_routes_after_heading_only(self):
        routes = ref.tundria_routes_1946((FX / "tundria_1946.html").read_text())
        self.assertEqual(routes, {"1", "2", "3", "5", "6", "7", "8", "10", "14", "20", "28"})

    def test_missing_heading_raises(self):
        with self.assertRaises(ValueError):
            ref.tundria_routes_1946("<html>1 2 3</html>")


class CleanLayerTests(Inputs):
    def test_attributes_preserved(self):
        src = fixture_fc()
        fc, _ = self.build(copy.deepcopy(src))
        src_props = {f["properties"]["SEG_ID"]: f["properties"] for f in src["features"]}
        for f in fc["features"]:
            original = src_props[f["properties"]["SEG_ID"]]
            for k, v in original.items():
                self.assertEqual(f["properties"][k], v, k)

    def test_output_is_4326_inside_metro_box(self):
        fc, report = self.build()
        self.assertEqual(fc["crs"]["properties"]["name"], "EPSG:4326")
        self.assertEqual(report["outside_metro_bbox"], [])

    def test_utm_source_reprojected(self):
        src = fixture_fc()
        for f in src["features"]:
            f["geometry"]["coordinates"] = [list(geo.lonlat_to_utm13(x, y))
                                            for x, y in f["geometry"]["coordinates"]]
        src["crs"] = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::26913"}}
        fc, report = self.build(src)
        self.assertEqual(report["outside_metro_bbox"], [])
        x, y = fc["features"][0]["geometry"]["coordinates"][0]
        self.assertAlmostEqual(x, -104.99, places=7)
        self.assertAlmostEqual(y, 39.74, places=7)

    def test_unsupported_crs_refused(self):
        src = fixture_fc()
        src["crs"] = {"type": "name", "properties": {"name": "EPSG:3857"}}
        with self.assertRaises(historic.HistoricError):
            self.build(src)

    def test_added_field_clash_refused(self):
        src = fixture_fc()
        src["features"][0]["properties"]["verdict_class"] = "x"
        with self.assertRaises(historic.HistoricError):
            self.build(src)


class FilterTests(Inputs):
    def test_kept_and_dropped(self):
        fc, report = self.build()
        self.assertEqual(sorted(self.by_seg(fc)), ["DT- 1", "DT- 2", "DT- 4", "DT- 5", "DT- 6", "INT- 1"])
        self.assertEqual(report["dropped"], {"closed_before_1946": 1, "opened_after_1946": 1,
                                             "outside_rtd_counties": 1})

    def test_multi_county_with_trailing_space_kept(self):
        self.assertIn("DT- 2", self.by_seg(self.build()[0]))

    def test_1951_closure_kept_1941_dropped(self):
        segs = self.by_seg(self.build()[0])
        self.assertIn("DT- 4", segs)
        self.assertNotIn("DT- 3", segs)

    def test_missing_start_kept_and_reported(self):
        fc, report = self.build()
        self.assertIn("DT- 5", self.by_seg(fc))
        self.assertEqual([m["SEG_ID"] for m in report["missing_ops_start_kept"]], ["DT- 5"])

    def test_out_of_area_dropped(self):
        self.assertNotIn("PP- 1", self.by_seg(self.build()[0]))


class MatchTests(Inputs):
    def test_parse_line_routes(self):
        self.assertEqual(historic.parse_line_routes("X Line, 27, 47"), ["27", "47"])
        self.assertEqual(historic.parse_line_routes("X Line,27 ,  47 "), ["27", "47"])
        self.assertEqual(historic.parse_line_routes("Line 7 Spur"), [])
        self.assertEqual(historic.parse_line_routes(None), [])

    def test_multi_route_parse(self):
        p = self.by_seg(self.build()[0])["DT- 1"]["properties"]
        self.assertEqual(p["route_1946"], "27|47")
        self.assertEqual(p["match_method"], "line_nm")

    def test_override_wins(self):
        p = self.by_seg(self.build()[0])["INT- 1"]["properties"]
        self.assertEqual(p["route_1946"], "84")
        self.assertEqual(p["match_method"], "override")

    def test_override_beats_parse(self):
        self.overrides["DT- 2"] = (["5"], "synthetic")
        p = self.by_seg(self.build()[0])["DT- 2"]["properties"]
        self.assertEqual(p["route_1946"], "5")

    def test_no_number_unmatched(self):
        del self.overrides["INT- 1"]
        fc, report = self.build()
        self.assertEqual(self.by_seg(fc)["INT- 1"]["properties"]["route_1946"], "")
        self.assertIn("INT- 1", [u["SEG_ID"] for u in report["unmatched"]])

    def test_unknown_number_unmatched_with_raw_name(self):
        fc, report = self.build()
        self.assertEqual(self.by_seg(fc)["DT- 6"]["properties"]["route_1946"], "")
        entry = next(u for u in report["unmatched"] if u["SEG_ID"] == "DT- 6")
        self.assertEqual(entry["LINE_NM"], "DCTramwayCo- Berkeley- Elitch's Line, 167")
        self.assertEqual(entry["unknown_numbers"], ["167"])


class VerdictTests(Inputs):
    def test_verdict_attached(self):
        segs = self.by_seg(self.build()[0])
        p = segs["DT- 1"]["properties"]
        self.assertEqual((p["corridor_id"], p["verdict_class"], p["verdict_text"]),
                         ("seventeenth", "leave", "Leave it"))
        self.assertEqual(segs["DT- 2"]["properties"]["verdict_class"], "next-candidate")

    def test_route_without_corridor_reported(self):
        fc, report = self.build()
        self.assertEqual(self.by_seg(fc)["DT- 4"]["properties"]["corridor_id"], "")
        self.assertIn("DT- 4", [r["SEG_ID"] for r in report["routes_without_corridor"]])

    def test_unrepresented_corridor_listed(self):
        _, report = self.build()
        self.assertEqual(report["unrepresented_corridors"], ["nowhere"])

    def test_verdict_classes_valid(self):
        fc, _ = self.build()
        for f in fc["features"]:
            v = f["properties"]["verdict_class"]
            self.assertTrue(v == "" or v in ("built-or-building", "returning", "next-candidate",
                                             "feeder-only", "leave"))


class MainTests(unittest.TestCase):
    def test_main_writes_outputs_and_leaves_raw_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            raw_dir = tmp / "raw"
            (raw_dir / "tundria").mkdir(parents=True)
            (raw_dir / "tundria" / "denver-1946.html").write_text((FX / "tundria_1946.html").read_text())
            raw_file = raw_dir / "cdot.geojson"
            raw_file.write_text(json.dumps(fixture_fc()))
            before = raw_file.read_bytes()
            import contextlib, io
            with contextlib.redirect_stdout(io.StringIO()):
                code = historic.main(["--raw-file", str(raw_file), "--raw-dir", str(raw_dir),
                                      "--reference-dir", str(FX), "--clean-dir", str(tmp / "clean")])
            self.assertEqual(code, 0)
            self.assertEqual(raw_file.read_bytes(), before)
            out = json.loads((tmp / "clean" / "historic.geojson").read_text(encoding="utf-8"))
            self.assertEqual(len(out["features"]), 6)
            self.assertTrue((tmp / "clean" / "historic_report.json").is_file())


if __name__ == "__main__":
    unittest.main()
