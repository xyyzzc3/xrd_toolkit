"""1D 曲线体检：孤立尖峰检测（2026-12-02）。"""
import unittest

import numpy as np

from xrd_toolkit.services.curve_qc import find_isolated_spikes


class TestCurveQC(unittest.TestCase):
    def test_clean_gaussian_peak_is_not_flagged(self):
        x = np.linspace(1.0, 8.0, 3000)
        y = 100.0 + 1000.0 * np.exp(-0.5 * ((x - 3.0) / 0.02) ** 2)
        _pos, clusters = find_isolated_spikes(x, y)
        self.assertEqual(clusters, [])

    def test_isolated_and_two_pixel_spikes_are_flagged(self):
        x = np.linspace(1.0, 8.0, 3000)
        y = 100.0 + 1000.0 * np.exp(-0.5 * ((x - 3.0) / 0.02) ** 2)
        y[500] = 5000.0
        y[1500] = 4000.0
        y[1501] = 4500.0
        pos, clusters = find_isolated_spikes(x, y)
        self.assertGreaterEqual(len(clusters), 2)
        self.assertGreaterEqual(len(pos), 2)

    def test_short_curve_is_ignored(self):
        pos, clusters = find_isolated_spikes([1, 2, 3], [1, 2, 3])
        self.assertEqual(len(pos), 0)
        self.assertEqual(clusters, [])


if __name__ == "__main__":
    unittest.main()
