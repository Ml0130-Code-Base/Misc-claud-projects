import unittest

import _paths  # noqa: F401  (puts scripts/ on sys.path)
import geo

# Approximate street positions (lon, lat). Accuracy of these points doesn't
# matter: the tests compare the local projection against great-circle
# distance between the same two points.
COLFAX_SHERIDAN = (-105.0532, 39.7401)
COLFAX_COLORADO = (-104.9409, 39.7401)
BROADWAY_COLFAX = (-104.9875, 39.7401)
BROADWAY_HAMPDEN = (-104.9876, 39.6535)  # Englewood, about 9.6 km south
BOULDER_PEARL = (-105.2797, 40.0176)  # far corner of the RTD district


class ProjectionTests(unittest.TestCase):
    def assertWithinPct(self, actual, expected, pct):
        self.assertLessEqual(abs(actual - expected) / expected * 100, pct,
                             f"{actual:.1f} vs {expected:.1f}")

    def test_colfax_east_west_within_1pct(self):
        self.assertWithinPct(geo.distance_m(COLFAX_SHERIDAN, COLFAX_COLORADO),
                             geo.haversine_m(COLFAX_SHERIDAN, COLFAX_COLORADO), 1.0)

    def test_broadway_north_south_within_1pct(self):
        self.assertWithinPct(geo.distance_m(BROADWAY_COLFAX, BROADWAY_HAMPDEN),
                             geo.haversine_m(BROADWAY_COLFAX, BROADWAY_HAMPDEN), 1.0)

    def test_far_corner_within_1pct(self):
        self.assertWithinPct(geo.distance_m(BROADWAY_COLFAX, BOULDER_PEARL),
                             geo.haversine_m(BROADWAY_COLFAX, BOULDER_PEARL), 1.0)

    def test_colfax_length_plausible(self):
        # Sheridan to Colorado Blvd is roughly 9.6 km.
        self.assertAlmostEqual(geo.distance_m(COLFAX_SHERIDAN, COLFAX_COLORADO) / 1000, 9.6, delta=0.2)

    def test_round_trip(self):
        x, y = geo.to_xy(*BOULDER_PEARL)
        lon, lat = geo.to_lonlat(x, y)
        self.assertAlmostEqual(lon, BOULDER_PEARL[0], places=9)
        self.assertAlmostEqual(lat, BOULDER_PEARL[1], places=9)


class DistanceTests(unittest.TestCase):
    def test_point_segment_perpendicular(self):
        self.assertAlmostEqual(geo.point_segment_distance_xy((5, 3), (0, 0), (10, 0)), 3.0)

    def test_point_segment_past_end(self):
        self.assertAlmostEqual(geo.point_segment_distance_xy((13, 4), (0, 0), (10, 0)), 5.0)

    def test_point_segment_degenerate(self):
        self.assertAlmostEqual(geo.point_segment_distance_xy((3, 4), (0, 0), (0, 0)), 5.0)

    def test_point_line_distance(self):
        a = geo.to_lonlat(0, 0)
        b = geo.to_lonlat(1000, 0)
        p = geo.to_lonlat(500, 150)
        self.assertAlmostEqual(geo.point_line_distance_m(p, [a, b]), 150.0, places=3)


class SamplingTests(unittest.TestCase):
    def test_1km_line_at_50m_gives_21_points(self):
        line = [geo.to_lonlat(0, 0), geo.to_lonlat(1000, 0)]
        self.assertEqual(len(geo.sample_line(line, 50)), 21)

    def test_samples_across_vertices_keep_spacing(self):
        # L-shaped 1 km line: 600 m east then 400 m north.
        line = [geo.to_lonlat(0, 0), geo.to_lonlat(600, 0), geo.to_lonlat(600, 400)]
        pts = geo.sample_line(line, 50)
        self.assertEqual(len(pts), 21)
        x, y = geo.to_xy(*pts[13])  # 650 m along: 50 m up the second leg
        self.assertAlmostEqual(x, 600, places=3)
        self.assertAlmostEqual(y, 50, places=3)

    def test_end_always_included(self):
        line = [geo.to_lonlat(0, 0), geo.to_lonlat(120, 0)]
        pts = geo.sample_line(line, 50)
        self.assertEqual(len(pts), 4)  # 0, 50, 100, 120
        self.assertAlmostEqual(geo.to_xy(*pts[-1])[0], 120, places=3)

    def test_line_length(self):
        line = [geo.to_lonlat(0, 0), geo.to_lonlat(300, 0), geo.to_lonlat(300, 400)]
        self.assertAlmostEqual(geo.line_length_m(line), 700, places=3)


class UtmTests(unittest.TestCase):
    def test_central_meridian_40n(self):
        # On the central meridian, northing = k0 x meridian arc length. The
        # GRS80 arc from the equator to 40 N is 4,429,529.03 m (computed by
        # numerically integrating the meridian radius of curvature), so N is
        # 0.9996 x that = 4,427,757.22 m.
        e, n = geo.lonlat_to_utm13(-105.0, 40.0)
        self.assertAlmostEqual(e, 500000.0, places=3)
        self.assertAlmostEqual(n, 4427757.22, delta=0.05)

    def test_round_trip_across_district(self):
        for lon, lat in [(-104.99, 39.74), (-105.2797, 40.0176), (-104.6, 39.3), (-105.7, 40.3)]:
            back = geo.utm13_to_lonlat(*geo.lonlat_to_utm13(lon, lat))
            self.assertAlmostEqual(back[0], lon, places=8)
            self.assertAlmostEqual(back[1], lat, places=8)

    def test_east_of_meridian(self):
        e, _ = geo.lonlat_to_utm13(-104.99, 39.74)
        self.assertGreater(e, 500000.0)
        self.assertLess(e, 502000.0)  # 0.01 deg is about 856 m


class GridTests(unittest.TestCase):
    def test_cell_index_and_center(self):
        p = geo.to_lonlat(2500, -100)
        cell = geo.grid_cell(*p, 2000)
        self.assertEqual(cell, (1, -1))
        cx, cy = geo.to_xy(*geo.grid_cell_center(cell, 2000))
        self.assertAlmostEqual(cx, 3000, places=3)
        self.assertAlmostEqual(cy, -1000, places=3)

    def test_points_in_same_cell(self):
        a = geo.to_lonlat(100, 100)
        b = geo.to_lonlat(1900, 1900)
        self.assertEqual(geo.grid_cell(*a, 2000), geo.grid_cell(*b, 2000))


if __name__ == "__main__":
    unittest.main()
