"""GUI theme tokens and button roles (2026-11-27).

不调用 apply_app_theme：那会改进程级 QStyle/QPalette，单进程全量测试
里会影响后续模块的布局断言。这里只测纯函数和 token。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QFrame, QLabel, QMdiSubWindow, QPushButton)

from xrd_toolkit.gui import theme  # noqa: E402


class TestThemeTokens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_palette_is_light_and_branded(self):
        palette = theme.build_palette()
        self.assertEqual(palette.color(QPalette.ColorRole.Window).name(),
                         theme.BG.lower())
        self.assertEqual(palette.color(QPalette.ColorRole.Highlight).name(),
                         theme.SELECT.lower())
        self.assertEqual(palette.color(QPalette.ColorRole.Text).name(),
                         theme.TEXT.lower())

    def test_style_sheet_has_button_hierarchy(self):
        self.assertIn('[role="primary"]', theme._STYLE_SHEET)
        self.assertIn('[role="danger"]', theme._STYLE_SHEET)
        self.assertIn("QToolBar", theme._STYLE_SHEET)

    def test_global_controls_use_harmonized_theme_styles(self):
        qss = theme.build_stylesheet("light")
        for selector in (
                "QPushButton {",
                "QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {",
                "QComboBox QAbstractItemView {",
                "QGroupBox {",
                "QMenu {",
                "QScrollBar:vertical {",
                "QScrollBar:horizontal {"):
            self.assertIn(selector, qss)
        self.assertIn(
            "QStatusBar {\n    background: "
            + theme.css_rgba(theme.LIGHT_TOKENS["BG"], 0.66),
            qss)
        section = qss.split("QLabel#sectionLabel {", 1)[1].split("}", 1)[0]
        self.assertIn(theme.LIGHT_TOKENS["SECTION_TEXT"], section)

    def test_spinbox_stepper_uses_themed_chevron_arrows(self):
        from pathlib import Path as _Path
        qss = theme.build_stylesheet("light")
        for token in ("::up-button", "::down-button", "::up-arrow",
                      "::down-arrow"):
            self.assertIn(token, qss)
        self.assertIn("border-radius: 4px", qss)
        up = theme._spin_arrow_path(theme.LIGHT_TOKENS["MUTED"], True)
        down = theme._spin_arrow_path(theme.LIGHT_TOKENS["MUTED"], False)
        self.assertTrue(_Path(up).is_file())
        self.assertTrue(_Path(down).is_file())
        self.assertIn(theme.LIGHT_TOKENS["MUTED"], _Path(up).read_text(
            encoding="utf-8"))
        dark = theme.build_stylesheet("dark")
        self.assertIn(theme.DARK_TOKENS["MUTED"], dark)
        self.assertNotEqual(
            theme._spin_arrow_path(theme.LIGHT_TOKENS["MUTED"], True),
            theme._spin_arrow_path(theme.DARK_TOKENS["MUTED"], True))

    def test_style_sheet_draws_region_dividers(self):
        # 工作台框和 splitter 线是“补画”的，不是换色就能有的。
        self.assertIn(theme.BORDER_STRONG, theme._STYLE_SHEET)
        self.assertIn("QMdiArea", theme._STYLE_SHEET)
        self.assertIn("QSplitter::handle:horizontal", theme._STYLE_SHEET)
        self.assertIn("QSplitter::handle:vertical", theme._STYLE_SHEET)

    def test_soft_separators_and_accent_sections(self):
        # 2026-12-18 阶段 1：去掉硬边框线，改层差/留白/渐隐发丝线，
        # 小节标题用左侧强调短条（#sectionBar），不再有通栏横线。
        qss = theme.build_stylesheet("light")
        self.assertNotIn("QFrame#sectionRule", qss)
        self.assertIn("QFrame#sectionBar", qss)
        self.assertIn("QMainWindow::separator", qss)
        self.assertIn("QSplitter::handle:horizontal:hover", qss)
        self.assertIn("QMdiArea { border: 0; }", qss)
        self.assertNotIn("QTreeWidget#file_list", qss)

    def test_set_role_sets_dynamic_property(self):
        button = QPushButton("开始")
        theme.set_role(button, "primary")
        self.assertEqual(button.property("role"), "primary")

    def test_card_rim_overlay_masks_and_supports_focus(self):
        from PySide6.QtWidgets import QWidget
        from xrd_toolkit.gui.polish import install_card_rim
        box = QWidget()
        try:
            box.resize(140, 90)
            rim = install_card_rim(box, radius=8.0, mask=True)
            box.show()
            QApplication.processEvents()
            self.assertIs(box._card_rim, rim)
            self.assertFalse(box.mask().isEmpty(),
                             "圆角卡片应设置圆角遮罩裁掉方角")
            self.assertFalse(rim._active)
            rim.set_active(True)
            self.assertTrue(rim._active)
        finally:
            box.hide()
            box.deleteLater()

    def test_glass_splitter_uses_dotted_handle(self):
        from PySide6.QtWidgets import QLabel
        from xrd_toolkit.gui.polish import (
            GlassSplitter, GlassSplitterHandle)
        split = GlassSplitter(Qt.Orientation.Horizontal)
        try:
            split.addWidget(QLabel("a"))
            split.addWidget(QLabel("b"))
            split.resize(200, 80)
            split.show()
            handle = split.handle(1)
            self.assertIsInstance(handle, GlassSplitterHandle)
        finally:
            split.hide()
            split.deleteLater()

    def test_brand_subwindow_does_not_require_an_icon(self):
        # 没有应用图标时不能炸；有图标时由真实入口设置（这里只测防御）。
        sub = QMdiSubWindow()
        try:
            theme.brand_subwindow(sub)
        finally:
            sub.deleteLater()

    def test_section_header_has_accent_bar_and_label(self):
        # 2026-12-18：小节标题改为左侧 3px 强调短条 + 标签（无通栏横线）。
        first = theme.section_header("数据", first=True)
        later = theme.section_header("背景")
        try:
            self.assertEqual(first.findChildren(QFrame, "sectionRule"), [])
            self.assertEqual(later.findChildren(QFrame, "sectionRule"), [])
            for box in (first, later):
                bars = box.findChildren(QFrame, "sectionBar")
                self.assertEqual(len(bars), 1)
                self.assertEqual(bars[0].width(), 3)
                self.assertEqual(bars[0].height(), 12)
            self.assertEqual(later.findChild(QLabel, "sectionLabel").text(),
                             "背景")
        finally:
            first.deleteLater()
            later.deleteLater()

    def test_mdi_area_uses_theme_background(self):
        # QSS 管不到 QMdiArea 的 viewport；必须走 setBackground。
        from PySide6.QtWidgets import QMainWindow
        from xrd_toolkit.gui.panel_layout import _build_center
        window = QMainWindow()
        try:
            _build_center(window)
            self.assertEqual(window.mdi.background().color().name(),
                             theme.MDI_BG.lower())
        finally:
            window.close()
            window.deleteLater()

    def test_cross_platform_ui_font_uses_fixed_pixels_and_families(self):
        # Windows/macOS 统一：固定像素字号（不随平台逻辑 dpi 的 pt 换算漂移）
        # + 固定跨平台字体族列表（Arial 打头，中文按平台回退）。
        from PySide6.QtGui import QFontInfo
        font = theme.ui_font()
        self.assertEqual(font.pixelSize(), theme.UI_FONT_PX)
        self.assertEqual(font.pixelSize(), 13)
        self.assertEqual(font.families()[0], "Arial")
        self.assertIn("Microsoft YaHei UI", font.families())
        self.assertIn("PingFang SC", font.families())
        self.assertEqual(QFontInfo(font).pixelSize(), 13)
        big = theme.ui_font(15)
        self.assertEqual(big.pixelSize(), 15)
        self.assertEqual(big.families()[0], "Arial")

    def test_theme_css_font_sizes_are_pixel_based(self):
        qss = theme.build_stylesheet("light")
        self.assertNotIn("font-size: 9pt", qss)
        self.assertEqual(theme.HINT_TEMPLATE,
                         "color: {MUTED}; font-size: 12px;")
        label = QLabel()
        try:
            theme.hint(label)
            self.assertIn("font-size: 12px", label.styleSheet())
            theme.hint(label, "8.5pt")
            self.assertIn("font-size: 11px", label.styleSheet())
            theme.hint(label, "10px")
            self.assertIn("font-size: 10px", label.styleSheet())
        finally:
            label.deleteLater()

    def test_default_spinbox_allows_direct_typing_over_special_text(self):
        from PySide6.QtTest import QTest
        from xrd_toolkit.gui.spin_widgets import DefaultDoubleSpinBox
        spin = DefaultDoubleSpinBox()
        spin.setRange(0.0, 48.0)
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.show()
        QApplication.processEvents()
        try:
            self.assertEqual(spin.text(), "默认")
            spin.setFocus()
            QApplication.processEvents()
            QTest.keyClicks(spin, "5")
            QApplication.processEvents()
            self.assertAlmostEqual(spin.value(), 5.0)
            spin.setValue(0.0)
            QApplication.processEvents()
            QTest.mouseClick(spin, Qt.MouseButton.LeftButton,
                             pos=spin.rect().center())
            QApplication.processEvents()
            QTest.keyClicks(spin, "12")
            QApplication.processEvents()
            self.assertAlmostEqual(spin.value(), 12.0)
        finally:
            spin.hide()
            spin.deleteLater()

    def test_combo_wheel_guard_ignores_wheel_and_scrolls_page(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import (
            QComboBox, QScrollArea, QVBoxLayout, QWidget)
        from xrd_toolkit.gui.spin_widgets import install_combo_wheel_guard
        install_combo_wheel_guard(self.app)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.resize(260, 160)
        host = QWidget()
        lay = QVBoxLayout(host)
        for i in range(30):
            lay.addWidget(QLabel(f"row {i}"))
        combo = QComboBox()
        combo.addItems(["A", "B", "C"])
        combo.setCurrentIndex(0)
        lay.addWidget(combo)
        area.setWidget(host)
        area.show()
        QApplication.processEvents()
        try:
            bar = area.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            ev = QWheelEvent(
                QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                QPoint(0, -120), Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(combo, ev)
            QApplication.processEvents()
            self.assertEqual(combo.currentIndex(), 0,
                             "滚轮不应改变下拉框选项")
            self.assertGreater(bar.value(), 0,
                               "滚轮应滚动所在页面而不是被吞掉")
        finally:
            area.hide()
            area.deleteLater()

    def test_gui_source_has_no_point_font_sizes(self):
        # 防止后续又在界面里写 pt 字号（Windows 96dpi / macOS 72dpi 会差 1/3）。
        import re
        gui_dir = Path(__file__).resolve().parents[1] / "src" / "xrd_toolkit" / "gui"
        offenders = []
        pat = re.compile(r"font-size:\s*[0-9.]+pt")
        for file in gui_dir.rglob("*.py"):
            text = file.read_text(encoding="utf-8")
            if pat.search(text):
                offenders.append(str(file.relative_to(gui_dir)))
        self.assertEqual(offenders, [], f"界面字号必须用 px：{offenders}")


if __name__ == "__main__":
    unittest.main()
