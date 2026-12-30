"""外观设置对话框（2026-12-17 / 2026-12-18）：主题 + 用户背景照片。

工具栏独立 [外观] 按钮打开；切换即时生效并写进 ui_state.json 的
`theme` 一节（下次启动沿用）。

  * 主题：跟随系统（默认）/ 日间 / 夜间；
  * 背景照片（阶段 3）：选择本地图片 → 复制到用户目录；铺在空工作区/
    欢迎页与主窗口边缘；透明度、压暗可调；照片丢失/损坏自动回退纯色。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout)

from xrd_toolkit.gui import backdrop, dialog_style, theme, theme_styles

_THEME_LABELS = (
    ("跟随系统", "system"),
    ("日间", "light"),
    ("夜间", "dark"),
)
_PHOTO_FILTER = ("图片 (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff);;"
                 "所有文件 (*)")


class AppearanceDialog(QDialog):
    """外观设置：主题（即时生效）+ 背景照片（即时生效）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("appearance_dialog")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("appearance_theme_combo")
        for label, key in _THEME_LABELS:
            self.theme_combo.addItem(label, key)
        current = theme.preference()
        idx = self.theme_combo.findData(current)
        if idx >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(idx)
            self.theme_combo.blockSignals(False)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        form.addRow("主题", self.theme_combo)

        # 内置主题风格（2026-12-18）：程序生成的渐变背景 + 毛玻璃
        self.style_combo = QComboBox()
        self.style_combo.setObjectName("appearance_style_combo")
        for key in theme_styles.STYLE_ORDER:
            self.style_combo.addItem(theme_styles.style_label(key), key)
        style_now = backdrop.load_settings().get("style", "default")
        sidx = self.style_combo.findData(style_now)
        if sidx >= 0:
            self.style_combo.blockSignals(True)
            self.style_combo.setCurrentIndex(sidx)
            self.style_combo.blockSignals(False)
        self.style_combo.currentIndexChanged.connect(self._on_style_changed)
        form.addRow("主题风格", self.style_combo)
        root.addLayout(form)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        theme.hint(self.status)
        root.addWidget(self.status)
        self._refresh_status()
        style_hint = QLabel(
            "内置风格（森林 / 海洋 / 晚霞 / 极光）自带程序生成的渐变背景"
            "与毛玻璃效果，可与日间 / 夜间 / 跟随系统任意组合；有照片时"
            "照片作背景。")
        style_hint.setWordWrap(True)
        theme.hint(style_hint)
        root.addWidget(style_hint)

        # ── 背景照片 ──────────────────────────────────────────
        photo_box = QGroupBox("背景照片")
        pl = QVBoxLayout(photo_box)
        pl.setSpacing(6)
        photo_hint = QLabel(
            "照片铺满整个窗口作为统一的柔焦背景（工具栏、文件区、参数区、"
            "日志区等以毛玻璃透出）；图表和工作台显示为浮在上面的纸面"
            "卡片，不会铺进图表画布，也不影响保存的图片和 HTML 报告。")
        photo_hint.setWordWrap(True)
        theme.hint(photo_hint)
        pl.addWidget(photo_hint)

        self.photo_status = QLabel("")
        self.photo_status.setWordWrap(True)
        self.photo_status.setObjectName("appearance_photo_status")
        theme.hint(self.photo_status)
        pl.addWidget(self.photo_status)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        self.photo_choose_btn = QPushButton("选择图片…")
        self.photo_choose_btn.setObjectName("appearance_photo_choose")
        self.photo_choose_btn.setToolTip(
            "选一张本地图片作为界面背景（会复制到用户目录）")
        self.photo_choose_btn.clicked.connect(self._choose_photo)
        self.photo_clear_btn = QPushButton("清除照片")
        self.photo_clear_btn.setObjectName("appearance_photo_clear")
        self.photo_clear_btn.setToolTip("清除背景照片，恢复纯色主题背景")
        self.photo_clear_btn.clicked.connect(self._clear_photo)
        btn_row.addWidget(self.photo_choose_btn)
        btn_row.addWidget(self.photo_clear_btn)
        btn_row.addStretch(1)
        pl.addLayout(btn_row)

        settings = backdrop.load_settings()
        # 界面配色跟随照片（默认开；关掉只铺照片，界面回默认品牌蓝）
        theme_row = QHBoxLayout()
        theme_row.setContentsMargins(0, 0, 0, 0)
        self.photo_theme_chk = QCheckBox("界面配色跟随照片")
        self.photo_theme_chk.setObjectName("appearance_photo_theme_chk")
        self.photo_theme_chk.setToolTip(
            "根据照片主色调生成整套界面配色（日间/夜间决定明暗）；"
            "取消勾选则只铺照片，界面配色按所选主题风格（默认品牌蓝）")
        self.photo_theme_chk.setChecked(bool(settings["photo_theme"]))
        self.photo_theme_chk.toggled.connect(self._on_photo_theme_toggled)
        theme_row.addWidget(self.photo_theme_chk)
        theme_row.addStretch(1)
        swatch_caption = QLabel("配色")
        theme.hint(swatch_caption)
        theme_row.addWidget(swatch_caption)
        self._swatches = []
        for token in ("BG", "SURFACE", "ACCENT", "ACCENT_TEXT"):
            chip = QLabel()
            chip.setObjectName(f"appearance_swatch_{token.lower()}")
            chip.setFixedSize(16, 16)
            chip.setToolTip("当前配色预览：" + token)
            theme.style(
                chip,
                f"background: {{{token}}};"
                " border: 1px solid {BORDER_STRONG}; border-radius: 3px;")
            theme_row.addWidget(chip)
            self._swatches.append(chip)
        pl.addLayout(theme_row)
        self.opacity_slider, self.opacity_value = self._slider_row(
            pl, "照片透明度", int(round(settings["photo_opacity"] * 100)),
            self._on_opacity_changed)
        self.dim_slider, self.dim_value = self._slider_row(
            pl, "压暗程度", int(round(settings["photo_dim"] * 100)),
            self._on_dim_changed)
        self.blur_slider, self.blur_value = self._slider_row(
            pl, "背景柔化", int(round(settings["photo_blur"] * 100)),
            self._on_blur_changed)
        root.addWidget(photo_box)
        self._refresh_photo_status()

        self.close_btn = dialog_style.close_footer(self, root, text="关闭")
        self.close_btn.setObjectName("appearance_close_btn")
        # 布局建好后再设置尺寸/夹屏（2026-12-21）：提前调用会把弹窗
        # 锁在空布局的高度，说明文字和按钮会被挤扁。
        dialog_style.prepare_dialog(self, title="外观", modal=True,
                                    min_width=420)

    def _slider_row(self, lay, label: str, value: int, slot):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(label))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 100)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setValue(max(0, min(100, int(value))))
        slider.setToolTip(f"{label}（0 = 最弱，100 = 最强）")
        row.addWidget(slider, 1)
        val_label = QLabel(f"{slider.value()}%")
        val_label.setMinimumWidth(38)
        val_label.setAlignment(Qt.AlignmentFlag.AlignRight
                               | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(val_label)
        slider.valueChanged.connect(slot)
        lay.addLayout(row)
        return slider, val_label

    # ── 主题 ───────────────────────────────────────────────────
    def _refresh_status(self) -> str:
        pref = theme.preference()
        mode = theme.effective_mode()
        mode_text = "夜间" if mode == "dark" else "日间"
        if pref == "system":
            text = f"当前：跟随系统 → {mode_text}（切换即时生效）"
        else:
            text = f"当前：{mode_text}（切换即时生效，选择会自动记住）"
        self.status.setText(text)
        return text

    def _on_theme_changed(self, _index: int) -> None:
        pref = self.theme_combo.currentData()
        theme.set_preference(pref, persist=True)
        self._refresh_status()

    def _on_style_changed(self, _index: int) -> None:
        style = self.style_combo.currentData() or "default"
        backdrop.save_settings(style=style)
        st = backdrop.photo_state()
        if st["valid"] and st["photo_theme"]:
            # 用户明确选主题风格：关闭「配色跟随照片」以便看到该风格配色
            # （照片仍作背景；想用照片配色再勾选即可）
            backdrop.set_theme_follow_photo(False)
        else:
            backdrop.notify_photo_changed()
        self._refresh_photo_status()

    # ── 背景照片 ──────────────────────────────────────────────
    def _refresh_photo_status(self) -> str:
        st = backdrop.photo_state()
        name = st["photo"]
        if not name:
            style = backdrop.load_settings().get("style", "default")
            if style != "default":
                text = (f"未设置背景照片（使用内置「{theme_styles.style_label(style)}」"
                        "渐变背景）")
            else:
                text = "未设置背景照片（使用纯色主题背景）"
            theme.hint(self.photo_status)
            self.photo_clear_btn.setEnabled(False)
        elif st["valid"]:
            text = f"当前照片：{name}（已复制到用户目录，使用中）"
            theme.hint(self.photo_status)
            self.photo_clear_btn.setEnabled(True)
        elif not st["exists"]:
            text = ("照片文件已丢失，已自动回退纯色主题；"
                    "可重新选择图片或清除。")
            theme.tone(self.photo_status, "warn")
            self.photo_clear_btn.setEnabled(True)
        else:
            text = ("照片文件无法读取（可能已损坏），已自动回退纯色主题；"
                    "请重新选择图片或清除。")
            theme.tone(self.photo_status, "danger")
            self.photo_clear_btn.setEnabled(True)
        self.photo_status.setText(text)
        self.photo_theme_chk.blockSignals(True)
        self.photo_theme_chk.setChecked(bool(st.get("photo_theme", True)))
        self.photo_theme_chk.blockSignals(False)
        self.photo_theme_chk.setEnabled(bool(st["valid"]))
        return text

    def _choose_photo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择背景照片",
            str(dialog_style.last_dir("backdrop_photo", Path.home())),
            _PHOTO_FILTER)
        if not path:
            return
        dialog_style.remember_dir("backdrop_photo", path)
        ok, msg = backdrop.install_photo(path)
        if not ok:
            theme.tone(self.photo_status, "danger")
            self.photo_status.setText(msg)
            return
        backdrop.refresh_all()
        self._refresh_photo_status()

    def _clear_photo(self) -> None:
        backdrop.clear_photo()
        backdrop.refresh_all()
        self._refresh_photo_status()

    def _on_photo_theme_toggled(self, checked: bool) -> None:
        backdrop.set_theme_follow_photo(bool(checked))
        self._refresh_status()

    def _on_opacity_changed(self, value: int) -> None:
        self.opacity_value.setText(f"{int(value)}%")
        backdrop.save_settings(opacity=int(value) / 100.0)
        backdrop.refresh_all()

    def _on_dim_changed(self, value: int) -> None:
        self.dim_value.setText(f"{int(value)}%")
        backdrop.save_settings(dim=int(value) / 100.0)
        backdrop.refresh_all()

    def _on_blur_changed(self, value: int) -> None:
        self.blur_value.setText(f"{int(value)}%")
        backdrop.save_settings(blur=int(value) / 100.0)
        backdrop.refresh_all()


def _open_appearance_dialog(window) -> None:
    """工具栏 [外观] 入口：打开模态外观设置。"""
    dlg = AppearanceDialog(window)
    dlg.exec()
