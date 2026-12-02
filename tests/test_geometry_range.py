"""探测器几何 → 2θ 范围（自动范围按钮的纯计算，2026-12-02）。"""
import unittest

from xrd_toolkit.services.integrator import geometry_tth_range


class TestGeometryTthRange(unittest.TestCase):
    def test_lmfp_geometry_range(self):
        lo, hi = geometry_tth_range(
            (2048, 2048), 200e-6, 0.1223e-10, 1.5958,
            1045.2 * 200e-6, 1022.0 * 200e-6, -0.005, -0.163)
        self.assertGreaterEqual(lo, 0.0)
        self.assertGreater(hi, 8.0)
        self.assertLess(hi, 20.0)

    def test_cu_lab_geometry_reaches_high_angle(self):
        lo, hi = geometry_tth_range(
            (2048, 2048), 100e-6, 1.5406e-10, 0.150,
            0.1024, 0.1024, 0.0, 0.0)
        self.assertGreater(hi, 40.0)
        self.assertLessEqual(hi, 180.0)

    def test_invalid_shape(self):
        self.assertEqual(geometry_tth_range((1, 1), 1e-4, 1e-10, 0.1,
                                            0.0, 0.0), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
