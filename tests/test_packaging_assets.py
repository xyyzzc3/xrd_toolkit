"""打包资产守卫（2026-10-03）：说明书与许可声明必须真的随包。

用户要求"按行业规范、市场规范来做"：桌面软件的发行包里要有
《使用说明》和第三方许可声明（LGPL/MIT/BSD 都要求随二进制分发文本），
并且 zip 里也要放一份（同事转发的就是 zip，文档得跟着文件走）。
这条测试静态扫打包配置——漏收、改名、挪位置都当场报出来。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xrd_toolkit import __version__, paths

ROOT = Path(__file__).resolve().parents[1]

MANUAL = "使用说明.html"
NOTICES = "THIRD_PARTY_NOTICES.txt"


class TestShippedFiles(unittest.TestCase):
    """paths.shipped_file：开发模式按仓库找、打包后按包目录找。"""

    def test_manual_resolves_in_dev(self):
        got = paths.shipped_file(MANUAL, "docs/使用说明.html")
        self.assertIsNotNone(got, "开发模式应能按仓库相对路径找到使用说明")
        self.assertTrue(got.is_file())

    def test_notices_resolves_in_dev(self):
        got = paths.shipped_file(
            NOTICES, "packaging/THIRD_PARTY_NOTICES.txt")
        self.assertIsNotNone(got)
        self.assertTrue(got.is_file())

    def test_missing_returns_none(self):
        self.assertIsNone(paths.shipped_file("不存在.html", "也不存在.html"))

    def test_structures_dir_falls_back_to_cwd(self):
        """非 editable 安装（CI）在仓库根跑时，参考 CIF 仍要找到。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data = root / "data" / "structures"
            data.mkdir(parents=True)
            (data / "LaB6_NIST660c.cif").write_text(
                "data_LaB6\n", encoding="utf-8")
            old = Path.cwd()
            try:
                os.chdir(root)
                with mock.patch.object(paths, "ROOT",
                                       root / "not-the-repo"):
                    got = paths.structures_dir()
                self.assertEqual(got.resolve(), data.resolve())
            finally:
                os.chdir(old)


class TestBundledInApp(unittest.TestCase):
    def test_spec_ships_manual_and_notices(self):
        spec = (ROOT / "packaging" / "xrd_toolkit.spec").read_text(
            encoding="utf-8")
        self.assertIn("使用说明.html", spec, "PyInstaller spec 要把使用说明打进包")
        self.assertIn("THIRD_PARTY_NOTICES.txt", spec,
                      "第三方许可声明必须随包（合规硬要求）")
        self.assertIn("phase_library_packs", spec,
                      "扩展相库的离线兜底包要随包（在线超时也能装）")


class TestZipContents(unittest.TestCase):
    def test_release_workflow_ships_manual_beside_app(self):
        wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8")
        self.assertIn("使用说明.html", wf,
                      "zip 里要带说明书（macOS 与 Windows 两侧都要）")
        self.assertEqual(wf.count("使用说明.html"), 3,
                         "mac 与 win 各一次 + 发布页资产一次（2026-10-08 起"
                         "说明书也作为 Release 资产上传，供「先看说明书」"
                         "直链用）；漏一边同事拿到的包里就没有文档")


class TestNoticesContent(unittest.TestCase):
    def test_notices_lists_qt_and_has_full_texts(self):
        text = (ROOT / "packaging" / NOTICES).read_text(encoding="utf-8")
        for needle in ("PySide6", "pyFAI", "numpy", "matplotlib",
                       "GNU LESSER GENERAL PUBLIC LICENSE",
                       "GNU GENERAL PUBLIC LICENSE"):
            self.assertIn(needle, text, f"许可声明里应当有 {needle}")


class TestDocsVersion(unittest.TestCase):
    """带版本号的发布文书，版本必须跟 __version__ 同步（2026-10-04）。

    用户："添加版本号，你不要再忘记了。"——发版正文（RELEASE_NOTES.md，
    也就是 GitHub Release 页面的正文）、随包说明书（使用说明.md）的
    标题都写成 "（vX.Y.Z 试用版）"，CITATION.cff 的 version 也得跟；
    忘了改，页面上就会出现"0.1.1 里写着 0.1"那种自相矛盾（CITATION
    在 0.1.1 时漏过一次，0.1.2 补进这条护栏）。这条测试进 CI 快测试
    （release.yml），打包前先拦住。
    """

    def _title(self, rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8").splitlines()[0]

    def test_release_notes_title_carries_current_version(self):
        first = self._title("docs/RELEASE_NOTES.md")
        self.assertIn(f"v{__version__}", first,
                      f"RELEASE_NOTES.md 标题应含 v{__version__}（发版别忘改）")

    def test_manual_title_carries_current_version(self):
        first = self._title("docs/使用说明.md")
        self.assertIn(f"v{__version__}", first,
                      f"使用说明.md 标题应含 v{__version__}（发版别忘改）")

    def test_quickstart_title_carries_current_version(self):
        first = self._title("docs/快速上手.md")
        self.assertIn(f"v{__version__}", first,
                      f"快速上手.md 标题应含 v{__version__}（发版别忘改）")

    def test_citation_carries_current_version(self):
        text = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        # 只认顶层的 version: 行（cff-version 是 CFF 格式版本，不是软件版本）
        ver_lines = [ln for ln in text.splitlines()
                     if ln.startswith("version:")]
        self.assertEqual(len(ver_lines), 1, "CITATION.cff 应恰有一行 version:")
        self.assertIn(f"version: {__version__}", ver_lines[0],
                      f"CITATION.cff 的版本号应跟 __version__（0.1.1 时漏过）")

    def test_third_party_notices_carry_current_version(self):
        head = (ROOT / "packaging" / "THIRD_PARTY_NOTICES.txt").read_text(
            encoding="utf-8").splitlines()[:3]
        self.assertTrue(any(f"XRD Toolkit {__version__}" in ln for ln in head),
                        "随包许可声明的头部版本应跟 __version__"
                        "（改版本后要重跑 packaging/make_licenses.py）")


class TestManualDualView(unittest.TestCase):
    """唯一说明书 HTML：默认简洁版、可切完整版、旧锚点保留（2026-12-24）。"""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / "docs" / "使用说明.html").read_text(
            encoding="utf-8")
        head, tail = cls.text.split('id="full-view"', 1)
        cls.quick_part, cls.full_part = head, tail

    def test_default_is_quick_with_full_hidden(self):
        self.assertIn('id="quick-view"', self.text)
        self.assertIn('id="full-view" hidden', self.text)
        self.assertIn('data-view="quick"', self.text)
        self.assertIn('data-view="full"', self.text)

    def test_full_anchor_ids_preserved(self):
        for anchor in ("1", "2", "3", "5-mask", "6-1d", "9", "10",
                       "11", "12-html", "14", "_4", "_5"):
            self.assertIn(f'id="{anchor}"', self.full_part)

    def test_quick_heading_ids_are_prefixed(self):
        self.assertIn('id="quick-1"', self.quick_part)
        self.assertNotIn('id="1"', self.quick_part)

    def test_all_ids_unique_and_quick_links_resolve(self):
        import re
        from collections import Counter
        ids = re.findall(r'\bid="([^"]+)"', self.text)
        self.assertEqual([k for k, v in Counter(ids).items() if v > 1], [])
        targets = set(ids)
        links = re.findall(r'href="#([^"]+)"', self.quick_part)
        self.assertTrue(links)
        for target in links:
            self.assertIn(target, targets)

    def test_script_supports_hash_switch(self):
        self.assertIn("#full", self.text)
        self.assertIn("showHashTarget", self.text)
        self.assertIn("scroll-margin-top", self.text,
                      "完整版标题滚动时要避开顶部吸顶切换条")


if __name__ == "__main__":
    unittest.main()
