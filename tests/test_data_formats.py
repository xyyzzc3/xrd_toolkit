"""常见探测器格式的导入白名单（2026-12-02）。

不造每种仪器的真实文件（仓库里没有），只锁三件事：
  * 白名单包含这批常见格式；
  * 文件选择框的过滤器跟白名单同源，不会一边加了一边忘；
  * fabio 的真实读取链路仍能读一张普通 TIFF（格式放宽后没把主路碰坏）。
"""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from xrd_toolkit.cli import CURVE_EXTS, SUPPORTED_EXTS  # noqa: E402
from xrd_toolkit.gui.files.model import (  # noqa: E402
    CURVE_FILTER, DATA_FILTER, IMAGE_FILTER)
from xrd_toolkit.services.data_loader import load_diffraction_image  # noqa: E402


class TestCommonDetectorFormats(unittest.TestCase):
    def test_common_detector_extensions_are_listed(self):
        for ext in (".tif", ".tiff", ".edf", ".cbf",
                    ".img", ".sfrm", ".mar3450", ".mar2300", ".mccd"):
            self.assertIn(ext, SUPPORTED_EXTS, ext)

    def test_filters_are_built_from_the_whitelists(self):
        for ext in SUPPORTED_EXTS:
            self.assertIn(f"*{ext}", IMAGE_FILTER, ext)
            self.assertIn(f"*{ext}", DATA_FILTER, ext)
        for ext in CURVE_EXTS:
            self.assertIn(f"*{ext}", CURVE_FILTER, ext)
            self.assertIn(f"*{ext}", DATA_FILTER, ext)

    def test_tiff_still_round_trips_through_fabio(self):
        import fabio
        data = np.arange(16, dtype="uint16").reshape(4, 4)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "frame.tif"
            fabio.tifimage.TifImage(data=data).write(str(path))
            got = load_diffraction_image(str(path))
        self.assertEqual(got.shape, (4, 4))
        self.assertEqual(got[0, 0], 0.0)
        self.assertEqual(got[-1, -1], 15.0)


if __name__ == "__main__":
    unittest.main()
