import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import _paths
import fetch
import manifest as mf
import verify_raw

FX = _paths.FIXTURES_DIR
SAMPLE = FX / "sample_download.geojson"
LODES_SITE = FX / "lodes_site"


def uri(path: Path) -> str:
    return path.resolve().as_uri()


class TempRaw(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self._tmp.name) / "raw"
        self.raw.mkdir()
        self.manifest = mf.load(self.raw)

    def tearDown(self):
        self._tmp.cleanup()


class FetchOneTests(TempRaw):
    def test_file_url_download_recorded(self):
        result = fetch.Result()
        dest = self.raw / "cdot" / "x.geojson"
        fetch.fetch_one(self.raw, self.manifest, result, dataset="cdot", url=uri(SAMPLE),
                        dest=dest, refresh=False, layer=3)
        self.assertEqual(result.fetched, ["cdot/x.geojson"])
        self.assertEqual(dest.read_bytes(), SAMPLE.read_bytes())
        entry = mf.load(self.raw)["files"]["cdot/x.geojson"]
        self.assertEqual(entry["source"], uri(SAMPLE))
        self.assertEqual(entry["dataset"], "cdot")
        self.assertEqual(entry["bytes"], SAMPLE.stat().st_size)
        self.assertEqual(entry["sha256"], mf.sha256_file(SAMPLE))
        self.assertEqual(entry["layer"], 3)
        self.assertRegex(entry["retrieved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")

    def test_current_file_skipped(self):
        dest = self.raw / "cdot" / "x.geojson"
        fetch.fetch_one(self.raw, self.manifest, fetch.Result(), dataset="cdot", url=uri(SAMPLE),
                        dest=dest, refresh=False)
        result = fetch.Result()
        fetch.fetch_one(self.raw, self.manifest, result, dataset="cdot", url=uri(SAMPLE),
                        dest=dest, refresh=False)
        self.assertEqual(result.skipped, ["cdot/x.geojson"])
        self.assertEqual(result.fetched, [])

    def test_unreachable_url_fails_with_instructions(self):
        result = fetch.Result()
        dest = self.raw / "cdot" / "x.geojson"
        bad = uri(FX / "does-not-exist.geojson")
        fetch.fetch_one(self.raw, self.manifest, result, dataset="cdot", url=bad,
                        dest=dest, refresh=False)
        self.assertEqual(len(result.failed), 1)
        self.assertFalse(dest.exists())
        self.assertFalse(dest.with_name(dest.name + ".part").exists())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fetch.report(result)
        self.assertEqual(code, 1)
        self.assertIn(bad, out.getvalue())
        self.assertIn(str(dest), out.getvalue())

    def test_unreachable_host_fails(self):
        result = fetch.Result()
        fetch.fetch_one(self.raw, self.manifest, result, dataset="cdot",
                        url="http://127.0.0.1:9/nothing", dest=self.raw / "x", refresh=False)
        self.assertEqual(len(result.failed), 1)


class LodesTests(TempRaw):
    def test_pick_latest_year_needs_main_and_aux(self):
        listing = (LODES_SITE / "od" / "listing.html").read_text()
        self.assertEqual(fetch.pick_latest_lodes_year(listing), 2023)

    def test_pick_latest_year_none(self):
        with self.assertRaises(fetch.FetchError):
            fetch.pick_latest_lodes_year("<html>nothing here</html>")

    def test_fetch_lodes_records_year(self):
        result = fetch.Result()
        fetch.fetch_lodes(self.raw, self.manifest, result, refresh=False,
                          od_url=uri(LODES_SITE / "od") + "/", state_url=uri(LODES_SITE) + "/",
                          listing_url=uri(LODES_SITE / "od" / "listing.html"))
        self.assertEqual(result.failed, [])
        files = mf.load(self.raw)["files"]
        self.assertEqual(sorted(files), ["lodes/co_od_aux_JT00_2023.csv.gz",
                                         "lodes/co_od_main_JT00_2023.csv.gz",
                                         "lodes/co_xwalk.csv.gz"])
        self.assertEqual(files["lodes/co_od_main_JT00_2023.csv.gz"]["lodes_year"], 2023)
        self.assertEqual(files["lodes/co_od_main_JT00_2023.csv.gz"]["job_type"], "JT00")


class ManualTests(TempRaw):
    def make_gtfs(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("feed_info.txt", "feed_publisher_name,feed_version,feed_start_date,feed_end_date\n"
                                        "Synthetic,v1,20260927,20270110\n")
            z.writestr("calendar.txt", "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
                                       "WK,1,1,1,1,1,0,0,20260927,20270109\n"
                                       "SA,0,0,0,0,0,1,0,20261001,20270110\n")

    def test_register_manual_records_source_manual(self):
        dest = self.raw / "rtd" / "google_transit.zip"
        self.make_gtfs(dest)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fetch.main(["--raw-dir", str(self.raw), "--register-manual", str(dest), "--dataset", "rtd"])
        self.assertEqual(code, 0)
        entry = mf.load(self.raw)["files"]["rtd/google_transit.zip"]
        self.assertEqual(entry["source"], "manual")
        self.assertEqual(entry["bytes"], dest.stat().st_size)
        self.assertEqual(entry["sha256"], mf.sha256_file(dest))
        self.assertEqual(entry["feed_version"], "v1")
        self.assertEqual(entry["calendar_start_date"], "20260927")
        self.assertEqual(entry["calendar_end_date"], "20270110")

    def test_register_outside_raw_rejected(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = fetch.main(["--raw-dir", str(self.raw), "--register-manual", str(SAMPLE), "--dataset", "cdot"])
        self.assertEqual(code, 1)

    def test_rtd_missing_reports_manual_path(self):
        result = fetch.Result()
        fetch.check_rtd(self.raw, self.manifest, result)
        self.assertEqual(len(result.failed), 1)
        dataset, url, path, reason = result.failed[0]
        self.assertEqual(path, self.raw / "rtd" / "google_transit.zip")
        self.assertIn("manual download required", reason)

    def test_rtd_registered_is_current(self):
        dest = self.raw / "rtd" / "google_transit.zip"
        self.make_gtfs(dest)
        fetch.register_manual(self.raw, self.manifest, dest, "rtd")
        result = fetch.Result()
        fetch.check_rtd(self.raw, mf.load(self.raw), result)
        self.assertEqual(result.failed, [])


class VerifyRawTests(TempRaw):
    def setUp(self):
        super().setUp()
        self.file = self.raw / "cdot" / "x.geojson"
        self.file.parent.mkdir()
        self.file.write_bytes(SAMPLE.read_bytes())
        fetch.register_manual(self.raw, self.manifest, self.file, "cdot")

    def test_clean_passes(self):
        self.assertEqual(verify_raw.verify(self.raw), [])

    def test_altered_file_fails(self):
        self.file.write_bytes(SAMPLE.read_bytes().replace(b"[]", b"[ ]"))
        problems = verify_raw.verify(self.raw)
        self.assertEqual(len(problems), 1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(verify_raw.main(["x", str(self.raw)]), 1)

    def test_same_size_alteration_fails(self):
        self.file.write_bytes(SAMPLE.read_bytes().replace(b"Feature", b"feature"))
        self.assertEqual(verify_raw.verify(self.raw), ["sha differs cdot/x.geojson"])

    def test_missing_and_unrecorded(self):
        self.file.unlink()
        (self.raw / "stray.txt").write_text("x")
        problems = verify_raw.verify(self.raw)
        self.assertIn("missing     cdot/x.geojson", problems)
        self.assertIn("unrecorded  stray.txt", problems)


if __name__ == "__main__":
    unittest.main()
