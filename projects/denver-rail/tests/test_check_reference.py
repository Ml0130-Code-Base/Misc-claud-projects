import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path

import _paths
import check_reference

GOOD = _paths.FIXTURES_DIR / "reference_good"


class CheckReferenceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        for f in GOOD.iterdir():
            shutil.copy(f, self.dir / f.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def test_good_fixture_passes(self):
        self.assertEqual(check_reference.check(GOOD), [])

    def test_missing_file(self):
        (self.dir / "planned.csv").unlink()
        errors = check_reference.check(self.dir)
        self.assertEqual(errors, ["planned.csv: file is missing"])

    def test_missing_column(self):
        self.write("ridership.csv", "route,ridership_2019,ridership_2024,source\n")
        errors = check_reference.check(self.dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("ridership.csv: missing column(s) pct_change", errors[0])

    def test_bad_verdict_class(self):
        self.write("corridors.csv",
                   "corridor_id,name,routes_1946,modern_routes,rail_brt_status,verdict_text,verdict_class\n"
                   "alpha,A,1,15,none,x,maybe\n"
                   "beta,B,3,40,none,x,leave\n")
        errors = check_reference.check(self.dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("verdict_class 'maybe'", errors[0])

    def test_duplicate_corridor_id(self):
        self.write("corridors.csv",
                   "corridor_id,name,routes_1946,modern_routes,rail_brt_status,verdict_text,verdict_class\n"
                   "alpha,A,1,15,none,x,leave\n"
                   "alpha,A2,2,16,none,x,leave\n"
                   "beta,B,3,40,none,x,leave\n")
        errors = check_reference.check(self.dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("duplicate corridor_id 'alpha'", errors[0])

    def test_empty_corridor_id(self):
        self.write("corridors.csv",
                   "corridor_id,name,routes_1946,modern_routes,rail_brt_status,verdict_text,verdict_class\n"
                   "alpha,A,1,15,none,x,leave\n"
                   "beta,B,3,40,none,x,leave\n"
                   ",C,4,41,none,x,leave\n")
        errors = check_reference.check(self.dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("corridor_id is empty", errors[0])

    def test_unknown_through_pair_corridor(self):
        self.write("through_pairs_1946.csv",
                   "pair_id,description,corridor_a,corridor_b\np1,x,alpha,gamma\n")
        errors = check_reference.check(self.dir)
        self.assertEqual(len(errors), 1)
        self.assertIn("corridor_b 'gamma'", errors[0])

    def test_header_only_files_pass(self):
        self.write("ridership.csv", "route,ridership_2019,ridership_2024,pct_change,source\n")
        self.write("cdot_to_1946.csv", "SEG_ID,routes_1946,note\n")
        self.assertEqual(check_reference.check(self.dir), [])

    def test_main_exit_codes(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_reference.main(["x", str(GOOD)]), 0)
            (self.dir / "corridors.csv").unlink()
            self.assertEqual(check_reference.main(["x", str(self.dir)]), 1)


if __name__ == "__main__":
    unittest.main()
