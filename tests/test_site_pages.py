"""落地页守卫（2026-12-12）：中英文两个首页必须保持同步。

网站改成两份静态页后，版本号、统计数字和下载按钮的 data 属性
都各写一份；发版时漏改其中一份就会出现“中文页 v0.2.6、英文页
v0.2.5”。这里做静态比对，不跑浏览器。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
ZH = DOCS / "index.html"
EN = DOCS / "index.en.html"
ASSETS = DOCS / "assets"

ASSET_NAMES = (
    "XRD-Toolkit-windows.zip",
    "XRD-Toolkit-macos-apple-silicon.zip",
    "XRD-Toolkit-macos-intel.zip",
    "XRD-Toolkit-manual-zh.html",
)


class TestLandingPages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zh = ZH.read_text(encoding="utf-8")
        cls.en = EN.read_text(encoding="utf-8")

    def test_pages_exist(self):
        self.assertTrue(ZH.is_file())
        self.assertTrue(EN.is_file())
        self.assertTrue((ASSETS / "site.css").is_file())
        self.assertTrue((ASSETS / "site.js").is_file())

    def test_language_and_switch_links(self):
        self.assertIn('<html lang="zh-CN">', self.zh)
        self.assertIn('<html lang="en">', self.en)
        self.assertIn('hreflang="en"', self.zh)
        self.assertIn('href="index.en.html"', self.zh)
        self.assertIn('hreflang="zh-CN"', self.en)
        self.assertIn('href="index.html"', self.en)
        for page in (self.zh, self.en):
            self.assertIn('rel="alternate"', page)
            self.assertIn('hreflang="x-default"', page)

    def test_version_and_date_match(self):
        versions = [
            set(re.findall(r"v(\d+\.\d+\.\d+)", page))
            for page in (self.zh, self.en)
        ]
        self.assertTrue(versions[0])
        self.assertEqual(versions[0], versions[1])

        dates = [
            set(re.findall(r"20\d\d-\d\d-\d\d", page))
            for page in (self.zh, self.en)
        ]
        self.assertTrue(dates[0])
        self.assertEqual(dates[0], dates[1])

    def test_stats_match(self):
        pattern = r'<div class="stat"><b>([^<]+)</b>'
        zh_stats = re.findall(pattern, self.zh)
        en_stats = re.findall(pattern, self.en)
        self.assertEqual(len(zh_stats), 4)
        self.assertEqual(zh_stats, en_stats)

    def test_download_hooks_match(self):
        for asset in ASSET_NAMES:
            self.assertIn(f'data-dl-asset="{asset}"', self.zh)
            self.assertIn(f'data-dl-asset="{asset}"', self.en)

    def test_download_total_hooks_match(self):
        for page in (self.zh, self.en):
            self.assertIn('data-dl-total-wrap', page)
            self.assertIn('data-dl-total', page)

    def test_shared_assets_are_linked(self):
        for page in (self.zh, self.en):
            self.assertIn('href="assets/site.css"', page)
            self.assertIn('src="assets/site.js"', page)
            self.assertNotIn("<style>", page)


if __name__ == "__main__":
    unittest.main()
