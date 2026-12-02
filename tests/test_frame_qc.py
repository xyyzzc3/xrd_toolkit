"""单帧体检（2026-12-02）：饱和/零值/无束流标记。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xrd_toolkit.services.frame_qc import frame_quality  # noqa: E402


class TestFrameQuality(unittest.TestCase):
    def test_ok_frame(self):
        img = np.full((20, 20), 100.0)
        qc = frame_quality(img, saturation=65535)
        self.assertEqual(qc["qc_flag"], "ok")
        self.assertAlmostEqual(qc["qc_sat_frac"], 0.0)
        self.assertAlmostEqual(qc["qc_zero_frac"], 0.0)
        self.assertAlmostEqual(qc["qc_total"], 40000.0)

    def test_saturated_frame(self):
        img = np.full((20, 20), 100.0)
        img[:5] = 65535.0       # 25% 饱和
        qc = frame_quality(img, saturation=65535)
        self.assertEqual(qc["qc_flag"], "saturated")
        self.assertGreater(qc["qc_sat_frac"], 0.2)

    def test_no_beam(self):
        qc = frame_quality(np.zeros((20, 20)), saturation=65535)
        self.assertEqual(qc["qc_flag"], "no_beam")

    def test_masked_pixels_excluded(self):
        img = np.full((20, 20), 100.0)
        img[:5] = 65535.0
        mask = np.zeros_like(img, dtype=bool)
        mask[:10] = True            # 把饱和区连同更多一起遮掉
        qc = frame_quality(img, mask, saturation=65535)
        self.assertEqual(qc["qc_flag"], "ok")
        self.assertAlmostEqual(qc["qc_masked_frac"], 0.5)

    def test_fully_masked_is_no_beam(self):
        img = np.ones((10, 10))
        qc = frame_quality(img, np.ones_like(img, dtype=bool))
        self.assertEqual(qc["qc_flag"], "no_beam")
        self.assertAlmostEqual(qc["qc_masked_frac"], 1.0)


if __name__ == "__main__":
    unittest.main()
