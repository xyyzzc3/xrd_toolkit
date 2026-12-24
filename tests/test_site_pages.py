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

        # 公开页面的版本/日期必须跟包版本和 CITATION 一致，避免只改了一半
        init = (ROOT / "src" / "xrd_toolkit" / "__init__.py").read_text(
            encoding="utf-8")
        version = re.search(r'__version__\s*=\s*"([^"]+)"', init).group(1)
        self.assertEqual(versions[0], {version})
        citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        released = re.search(r"^date-released:\s*(\S+)", citation,
                             re.MULTILINE).group(1)
        self.assertEqual(dates[0], {released})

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

    def test_update_feature_card_and_hero_hint_in_both_pages(self):
        """官网「软件内检查更新」说明 + 当前最新版本提示，中英文同步。"""
        import re
        init = (ROOT / "src" / "xrd_toolkit" / "__init__.py").read_text(
            encoding="utf-8")
        version = re.search(r'__version__\s*=\s*"([^"]+)"', init).group(1)
        citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        released = re.search(r"^date-released:\s*(\S+)", citation,
                             re.MULTILINE).group(1)
        for page in (self.zh, self.en):
            self.assertIn('id="update"', page)
            self.assertIn('class="update-card reveal"', page)
            self.assertIn('class="hero-update"', page)
            self.assertIn('href="#update"', page)
            self.assertIn(f"v{version}", page)
            self.assertIn(released, page)
            self.assertIn("SHA256", page)
            # 顺序：下载卡片 -> 格式与要求 -> 首次打开提示（英文还有界面语言）-> 更新条 -> 扩展相库
            self.assertLess(page.index('class="downloads reveal"'),
                            page.index('class="specs reveal"'))
            self.assertLess(page.index('class="specs reveal"'),
                            page.index('class="note"'))
            self.assertLess(page.rindex('class="note"'),
                            page.index('id="update"'))
            self.assertLess(page.index('id="update"'),
                            page.index('id="phase-libraries"'))
        self.assertIn("帮助 → 检查更新…", self.zh)
        self.assertIn("不后台轮询、不采集数据", self.zh)
        self.assertIn("注意更新 · 当前最新", self.zh)
        self.assertIn("首次安装可直接用上方安装包", self.zh)
        self.assertIn("Help → Check for updates…", self.en)
        self.assertIn("no background polling and no telemetry", self.en)
        self.assertIn("Stay up to date · Latest", self.en)
        self.assertIn("for a fresh install, use the installers above", self.en)
        # 更新卡片只介绍检查更新功能 + 当前最新版本，不塞发版摘要
        self.assertNotIn("统一图表放大镜", self.zh)
        self.assertNotIn("unified zoom/reset", self.en)

    def test_star_callout_in_both_pages(self):
        """两页都要有去 GitHub 点 Star 的标语（不带实时数）。"""
        for page in (self.zh, self.en):
            self.assertIn('class="star-card"', page)
            self.assertIn('id="star"', page)
            self.assertIn('class="btn star-btn" '
                          'href="https://github.com/xyyzzc3/xrd_toolkit"',
                          page)
            # 2026-12-15：标语挪到 workflow 前面（首屏附近）
            self.assertLess(page.index('id="star"'),
                            page.index('id="workflow"'))

    def test_phase_library_guide_in_both_pages(self):
        """扩展相库三路教程 + 外部晶体库链接两页同步。"""
        urls = (
            "https://www.crystallography.net/cod/",
            "https://www.rruff.net/amcsd/",
            "https://materialsproject.org/",
        )
        markers = (
            "[相库…]", "[从文件安装…]", "[选目录…]",
            "[刷新列表]", "[下载并安装]", "[使用这个库]",
            "[外部晶体库…]", "[更新相库]",
            "phase_libraries/mineral-phases.zip",
        )
        for page in (self.zh, self.en):
            self.assertIn('id="phase-libraries"', page)
            for url in urls:
                self.assertIn(url, page)
            for marker in markers:
                self.assertIn(marker, page)
            self.assertIn("CC BY 4.0", page)
            self.assertIn("不代下载" if page is self.zh else "neither downloads",
                          page)

    def test_hero_carousel_slides_match(self):
        """顶部主图轮播：中英两页 9 张 slide 顺序一致、资源存在、角标双语齐全。"""
        files = {}
        for page in (self.zh, self.en):
            hero = page.split('<div class="hero-shot">', 1)[1].split(
                "</header>", 1)[0]
            imgs = re.findall(
                r'<img\b[^>]*class="hero-slide[^"]*"[^>]*>', hero)
            self.assertEqual(len(imgs), 9)
            srcs = []
            for tag in imgs:
                match = re.search(r'(?:data-src|src)="([^"]+)"', tag)
                self.assertIsNotNone(match, tag)
                src = match.group(1)
                self.assertTrue((DOCS / src).is_file(), src)
                srcs.append(src)
                for attr in ("data-title-zh", "data-desc-zh",
                             "data-title-en", "data-desc-en", "alt"):
                    self.assertIn(attr + "=", tag)
            self.assertEqual(srcs[0], "assets/gui_main.webp")
            self.assertEqual(len(set(srcs)), 9)
            files[page] = srcs
            self.assertIn('id="hero-dots"', hero)
            self.assertIn('class="shot-badge"', hero)
        self.assertEqual(files[self.zh], files[self.en])


if __name__ == "__main__":
    unittest.main()
