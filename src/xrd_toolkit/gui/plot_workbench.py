"""画图工作台（第一阶段）：选图 → 改外观 → 导出。

用户 2026-12-27 拍板：
  * 所有图面板的「外观…」入口统一成跳转到画图工作台；
  * 导出入口保留，导出弹窗里增加「去画图继续编辑」；
  * 工作台里左侧选图、中间预览、右侧改外观，修改即时生效；
  * 非破坏性编辑：原图仍在后台，退出回到分析界面时保持改后的样子。

第一阶段覆盖分析区的图面板（1D / 2D / 剖面 / 瀑布 / 对比 / 热图），
把原「外观…」对话框里的能力全部搬进来，并补上对比/热图/2D/瀑布里
纯外观的显示项（配色、堆叠、色图、对比度、行距等）。高级 Origin
功能（自定义画布尺寸/字体/线型/图例/标注/模板等）放后续阶段。
"""
from __future__ import annotations

import io

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMdiSubWindow, QPushButton, QScrollArea, QSizePolicy,
    QSplitter, QVBoxLayout, QWidget)

from xrd_toolkit.gui import theme
from xrd_toolkit.gui.customize import _default_texts
from xrd_toolkit.gui.panel_state import (
    PLOT_CMAP_CHOICES, _DISPLAY_DEFAULTS, _GRADIENT_FAMILY_ORDER,
    _auto_y_range, _content, _family_label, _heat_shown, _log, _panel_param)

_AXES_ATTRS = ("axes_1d", "axes_2d", "axes_profile", "axes_waterfall",
               "axes_heat")
_VIEW_NAMES = {"1D": "1D 积分曲线", "2D": "2D 衍射图", "剖面": "强度剖面",
               "瀑布": "扇区瀑布", "对比": "多曲线对比", "热图": "强度热图"}

# 各视图可重置的显示参数（恢复默认时写回快照）
_RESET_KEYS = {
    "对比": ("渐变色系", "色标说明", "色标位置", "对比堆叠", "手动行距",
             "行距倍数", "显示数据名", "色标"),
    "热图": ("热图色图", "热图归一化", "热图对数", "热图自动范围",
             "热图下限", "热图上限", "热图显示数据名"),
    "2D": ("2D 色图", "自动对比度", "对比度下限", "对比度上限", "显示束心"),
    "1D": ("渐变色系",),
    "剖面": ("渐变色系",),
    "瀑布": ("瀑布手动行距", "瀑布行距倍数"),
}


def _first_axes(content):
    for name in _AXES_ATTRS:
        ax = getattr(content, name, None)
        if ax is not None:
            return ax
    return None


class _FigurePreview(QWidget):
    """白底图画布预览（随窗口自适应缩放）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("figurePreview")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 220)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.label = QLabel("在左侧选择一张图")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        self.label.setWordWrap(True)
        theme.hint(self.label)
        lay.addWidget(self.label)
        self._pix = None
        theme.style(
            self,
            lambda t: (
                "QWidget#figurePreview {"
                f" background: {t['SURFACE_ALT']};"
                f" border: 1px solid {t['BORDER']};"
                " border-radius: 8px; }"))

    def set_pixmap(self, pix: QPixmap) -> None:
        self._pix = pix
        self._update_scaled()

    def clear(self, text: str = "") -> None:
        self._pix = None
        self.label.setPixmap(QPixmap())
        self.label.setText(text)

    def resizeEvent(self, event):                    # noqa: N802
        super().resizeEvent(event)
        self._update_scaled()

    def _update_scaled(self) -> None:
        if self._pix is None or self._pix.isNull():
            return
        w = max(1, self.width() - 24)
        h = max(1, self.height() - 24)
        self.label.setPixmap(self._pix.scaled(
            w, h, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))


class PlotWorkbench(QWidget):
    """画图工作台主内容。"""

    def __init__(self, window: QMainWindow):
        super().__init__()
        self.window = window
        self._current_key = None
        self._syncing = False
        self._fields = {}
        self._docs = []
        self._external = {}
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._render_preview)
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.timeout.connect(self._apply_axis_fields)
        self._build_ui()

    # ── UI ────────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(6)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)

        # 左：图列表
        left = QWidget()
        left.setMinimumWidth(210)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 4, 0)
        left_lay.setSpacing(4)
        cap = QLabel("图列表")
        theme.style(cap, lambda t: f"color: {t['SECTION_TEXT']};"
                                   " font-weight: 600;")
        left_lay.addWidget(cap)
        hint = QLabel("点选要修改或导出的图。")
        hint.setWordWrap(True)
        theme.hint(hint)
        left_lay.addWidget(hint)
        self.list = QListWidget()
        self.list.setObjectName("draw_figure_list")
        self.list.setToolTip("当前打开的所有图面板；点一项在中间预览、右侧编辑")
        self.list.currentRowChanged.connect(self._on_row_changed)
        left_lay.addWidget(self.list, 1)
        split.addWidget(left)

        # 中：预览
        center = QWidget()
        c_lay = QVBoxLayout(center)
        c_lay.setContentsMargins(4, 0, 4, 0)
        c_lay.setSpacing(4)
        self.preview_title = QLabel("画图工作台")
        theme.style(self.preview_title,
                    lambda t: f"color: {t['TEXT']}; font-size: 15px;"
                              " font-weight: 600;")
        self.preview_sub = QLabel("")
        theme.hint(self.preview_sub)
        c_lay.addWidget(self.preview_title)
        c_lay.addWidget(self.preview_sub)
        self.preview = _FigurePreview()
        self.preview.setObjectName("preview")
        c_lay.addWidget(self.preview, 1)
        split.addWidget(center)

        # 右：属性
        right = QWidget()
        right.setMinimumWidth(310)
        right.setMaximumWidth(400)
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(4, 0, 0, 0)
        r_lay.setSpacing(4)
        rcap = QLabel("图外观")
        theme.style(rcap, lambda t: f"color: {t['SECTION_TEXT']};"
                                    " font-weight: 600;")
        r_lay.addWidget(rcap)
        self.props_scroll = QScrollArea()
        self.props_scroll.setWidgetResizable(True)
        self.props_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.props_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        r_lay.addWidget(self.props_scroll, 1)
        split.addWidget(right)

        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([230, 760, 340])
        root.addWidget(split, 1)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setObjectName("draw_reset_btn")
        self.reset_btn.setToolTip("把这幅图的标题/轴/边距和外观显示项恢复默认")
        self.reset_btn.clicked.connect(self._reset_current)
        self.status_label = QLabel("")
        theme.hint(self.status_label)
        self.export_btn = QPushButton("导出图片…")
        self.export_btn.setObjectName("draw_export_btn")
        theme.style_save_button(self.export_btn)
        self.export_btn.setToolTip("导出当前图（PNG/TIF/PDF/SVG）")
        self.export_btn.clicked.connect(self._export_current)
        self.return_btn = QPushButton("返回分析")
        self.return_btn.setObjectName("draw_return_btn")
        self.return_btn.setToolTip("退出画图工作台，回到分析界面")
        self.return_btn.clicked.connect(self._exit_workbench)
        bar.addWidget(self.reset_btn)
        bar.addWidget(self.status_label, 1)
        bar.addWidget(self.export_btn)
        bar.addWidget(self.return_btn)
        root.addLayout(bar)

    # ── 文档列表与选择 ────────────────────────────────────────────
    def refresh_documents(self, select_key: str | None = None) -> None:
        docs = []
        for key, dock in list(self.window.plot_docks.items()):
            if dock is None:
                continue
            content = _content(dock)
            if content is None or getattr(content, "figure", None) is None:
                continue
            title = (dock.windowTitle() or getattr(dock, "panel_display", "")
                     or key)
            docs.append((key, str(title)))
        for key, doc in self._external.items():
            docs.append((key, str(doc.get("title") or key)))
        self._docs = docs
        target = select_key or self._current_key
        keys = [k for k, _ in docs]
        if target not in keys:
            target = getattr(self.window, "focus_panel", None)
        if target not in keys and keys:
            target = keys[0]
        self._syncing = True
        self.list.blockSignals(True)
        self.list.clear()
        for key, title in docs:
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(key)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._syncing = False
        if target in keys:
            self.list.setCurrentRow(keys.index(target))
            self._select_key(target)
        else:
            self._current_key = None
            self._show_empty_state()
        self._update_buttons()

    def _update_buttons(self) -> None:
        ok = self._current_key is not None and (
            self.window.plot_docks.get(self._current_key) is not None
            or self._current_key in self._external)
        self.reset_btn.setEnabled(ok)
        self.export_btn.setEnabled(ok)
        self.return_btn.setEnabled(True)

    def _show_empty_state(self) -> None:
        self._clear_property_widget()
        self.preview_title.setText("画图工作台")
        self.preview_sub.setText("还没有打开的图")
        self.preview.clear(
            "还没有可以修改的图。\n\n"
            "先在分析界面出图（1D / 2D / 剖面 / 瀑布 / 对比 / 热图），\n"
            "再回到画图工作台选图、修改和导出。")
        self.status_label.setText("")

    def _on_row_changed(self, row: int) -> None:
        if self._syncing or row < 0:
            return
        item = self.list.item(row)
        if item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key and key != self._current_key:
            self._select_key(str(key))

    def _current_dock(self):
        if self._current_key is None:
            return None
        return self.window.plot_docks.get(self._current_key)

    def _current_external(self):
        if self._current_key is None:
            return None
        return self._external.get(self._current_key)

    def _current_figure(self):
        ext = self._current_external()
        if ext is not None:
            try:
                return ext["figure_getter"]()
            except Exception:                      # noqa: BLE001
                return None
        dock = self._current_dock()
        if dock is None:
            return None
        return getattr(_content(dock), "figure", None)

    def register_external(self, key: str, title: str,
                          figure_getter, get_opts, apply_opts,
                          view_label: str = "工作台图") -> None:
        """登记一张外部工作台图（精修/物相/原位等）供画图工作台编辑。

        外部图的可用外观项与原「图外观」对话框一致：标题/轴标签/范围/
        对数/网格；apply_opts 回调负责写回宿主并重画。
        """
        self._external[str(key)] = {
            "title": str(title), "figure_getter": figure_getter,
            "get_opts": get_opts, "apply_opts": apply_opts,
            "view_label": str(view_label),
        }

    def _get_current_axes_and_fig(self):
        ext = self._current_external()
        if ext is not None:
            fig = None
            try:
                fig = ext["figure_getter"]()
            except Exception:                      # noqa: BLE001
                fig = None
            ax = fig.axes[0] if fig is not None and fig.axes else None
            return ax, fig
        dock = self._current_dock()
        if dock is None:
            return None, None
        content = _content(dock)
        return _first_axes(content), getattr(content, "figure", None)

    def _select_key(self, key: str) -> None:
        self._apply_timer.stop()
        self._preview_timer.stop()
        self._current_key = key
        ext = self._external.get(key)
        if ext is not None:
            self.preview_title.setText(str(ext.get("title") or key))
            self.preview_sub.setText(
                f"{ext.get('view_label', '工作台图')} · 右侧修改即时生效")
            self._build_external_properties(ext)
            self._render_preview()
            self.status_label.setText("")
            self._update_buttons()
            return
        dock = self.window.plot_docks.get(key)
        if dock is None:
            self._show_empty_state()
            return
        view = key.split("|", 1)[0]
        title = dock.windowTitle() or getattr(dock, "panel_display", key)
        self.preview_title.setText(str(title))
        self.preview_sub.setText(
            f"{_VIEW_NAMES.get(view, view)} · 右侧修改即时生效；退出后仍保留")
        self._build_properties(dock, key)
        self._render_preview()
        self.status_label.setText("")
        self._update_buttons()

    # ── 属性面板 ──────────────────────────────────────────────────
    def _clear_property_widget(self) -> None:
        old = self.props_scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self._fields = {}

    def _build_external_properties(self, ext) -> None:
        """外部工作台图的属性面板（标题/轴标签/范围/对数/网格）。"""
        fig = None
        try:
            fig = ext["figure_getter"]()
        except Exception:                          # noqa: BLE001
            fig = None
        ax = fig.axes[0] if fig is not None and fig.axes else None
        opts = {}
        try:
            opts = dict(ext["get_opts"]() or {})
        except Exception:                          # noqa: BLE001
            opts = {}
        self._syncing = True
        try:
            host = QWidget()
            lay = QVBoxLayout(host)
            lay.setContentsMargins(2, 2, 4, 2)
            lay.setSpacing(8)
            self._fields = {"external": True}
            box = QGroupBox("图外观")
            form = QFormLayout(box)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                                   | Qt.AlignmentFlag.AlignVCenter)
            fields = {}
            for key, label, default in (
                    ("title", "标题",
                     opts.get("title", ax.get_title() if ax else "")),
                    ("xlabel", "X 轴标签",
                     opts.get("xlabel", ax.get_xlabel() if ax else "")),
                    ("ylabel", "Y 轴标签",
                     opts.get("ylabel", ax.get_ylabel() if ax else "")),
                    ("xmin", "X 最小", opts.get("xmin", "")),
                    ("xmax", "X 最大", opts.get("xmax", "")),
                    ("ymin", "Y 最小", opts.get("ymin", "")),
                    ("ymax", "Y 最大", opts.get("ymax", ""))):
                val = "" if default is None else str(default)
                edit = QLineEdit(val)
                edit.setCursorPosition(0)
                fields[key] = edit
                form.addRow(label, edit)
            ylog = QCheckBox("纵轴对数刻度")
            ylog.setChecked(bool(opts.get(
                "ylog", ax is not None and ax.get_yscale() == "log")))
            grid = QCheckBox("网格")
            grid.setChecked(bool(opts.get("grid", False)))
            form.addRow(ylog)
            form.addRow(grid)
            lay.addWidget(box)
            tip = QLabel("留空的范围 = 保留自动/当前范围；修改即时生效，"
                         "导出用下方 [导出图片…]。")
            tip.setWordWrap(True)
            theme.hint(tip)
            lay.addWidget(tip)
            lay.addStretch(1)
            self.props_scroll.setWidget(host)
            self._fields.update(fields)
            self._fields["ylog"] = ylog
            self._fields["grid"] = grid
        finally:
            self._syncing = False
        for key, edit in self._fields.items():
            if key in ("external", "ylog", "grid"):
                continue
            edit.textChanged.connect(self._schedule_text_apply)
            edit.editingFinished.connect(self._apply_axis_fields)
        self._fields["ylog"].toggled.connect(
            lambda _on: self._apply_axis_fields())
        self._fields["grid"].toggled.connect(
            lambda _on: self._apply_axis_fields())

    def _apply_external_fields(self, ext) -> None:
        f = self._fields
        if "title" not in f:
            return
        out = {}
        for key in ("title", "xlabel", "ylabel"):
            text = f[key].text().strip()
            if text:
                out[key] = text
        for key in ("xmin", "xmax", "ymin", "ymax"):
            text = f[key].text().strip()
            if not text:
                continue
            try:
                out[key] = float(text)
            except ValueError:
                continue
        out["ylog"] = bool(f["ylog"].isChecked())
        out["grid"] = bool(f["grid"].isChecked())
        try:
            ext["apply_opts"](out)
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"图外观修改失败：{err}")
            return
        self.status_label.setText("已应用外观修改")
        self._schedule_preview()

    def _build_properties(self, dock, key: str) -> None:
        content = _content(dock)
        ax = _first_axes(content)
        fig = getattr(content, "figure", None)
        if ax is None or fig is None:
            self._clear_property_widget()
            return
        view = key.split("|", 1)[0]
        self._syncing = True
        try:
            host = QWidget()
            lay = QVBoxLayout(host)
            lay.setContentsMargins(2, 2, 4, 2)
            lay.setSpacing(8)
            self._fields = {}

            # 通用：标题/轴标签/纵轴刻度/边距（原「外观…」对话框内容）
            box = QGroupBox("标题与坐标轴")
            form = QFormLayout(box)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                                   | Qt.AlignmentFlag.AlignVCenter)
            title = QLineEdit(ax.get_title())
            xlabel = QLineEdit(ax.get_xlabel())
            ylabel = QLineEdit(ax.get_ylabel())
            for edit in (title, xlabel, ylabel):
                edit.setCursorPosition(0)
            form.addRow("标题", title)
            form.addRow("X 轴标签", xlabel)
            form.addRow("Y 轴标签", ylabel)
            scale = QComboBox()
            scale.addItem("线性", "linear")
            scale.addItem("对数", "log")
            idx = scale.findData(ax.get_yscale())
            scale.setCurrentIndex(idx if idx >= 0 else 0)
            form.addRow("纵轴刻度", scale)

            def _margin_spin(value):
                spin = QDoubleSpinBox()
                spin.setRange(0.0, 1.0)
                spin.setDecimals(3)
                spin.setSingleStep(0.005)
                spin.setKeyboardTracking(False)
                spin.setValue(float(value))
                return spin

            sp = fig.subplotpars
            margins = {
                "left": _margin_spin(sp.left),
                "bottom": _margin_spin(sp.bottom),
                "right": _margin_spin(sp.right),
                "top": _margin_spin(sp.top),
            }
            form.addRow("左边距", margins["left"])
            form.addRow("下边距", margins["bottom"])
            form.addRow("右边距", margins["right"])
            form.addRow("上边距", margins["top"])
            lay.addWidget(box)
            self._fields.update({
                "title": title, "xlabel": xlabel, "ylabel": ylabel,
                "scale": scale, **margins, "view": view})

            # 视图专属外观项
            if view == "对比":
                self._build_compare_group(lay, dock)
            elif view == "热图":
                self._build_heatmap_group(lay, dock)
            elif view == "2D":
                self._build_2d_group(lay, dock)
            elif view in ("1D", "剖面"):
                self._build_family_group(lay, dock, "曲线配色")
            elif view == "瀑布":
                self._build_waterfall_group(lay, dock)

            tip = QLabel("修改即时生效并同步到原图；退出画图工作台后仍保留。"
                         "导出图片请用下方 [导出图片…]。")
            tip.setWordWrap(True)
            theme.hint(tip)
            lay.addWidget(tip)
            lay.addStretch(1)
            self.props_scroll.setWidget(host)
        finally:
            self._syncing = False

        # 接线放在填值之后（避免初始化时触发重画/预览）
        title.textChanged.connect(self._schedule_text_apply)
        xlabel.textChanged.connect(self._schedule_text_apply)
        ylabel.textChanged.connect(self._schedule_text_apply)
        title.editingFinished.connect(self._apply_axis_fields)
        xlabel.editingFinished.connect(self._apply_axis_fields)
        ylabel.editingFinished.connect(self._apply_axis_fields)
        scale.currentIndexChanged.connect(
            lambda _i: self._apply_axis_fields())
        for spin in margins.values():
            spin.valueChanged.connect(lambda _v: self._apply_axis_fields())

    def _family_combo(self, dock) -> QComboBox:
        combo = QComboBox()
        for name in _GRADIENT_FAMILY_ORDER:
            combo.addItem(_family_label(name), name)
        cur = _panel_param(self.window, dock, "渐变色系", "蓝")
        idx = combo.findData(cur)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.setToolTip("曲线配色；选「子刊粉紫」使用淡粉紫 Nature 子刊风色板")
        return combo

    def _build_family_group(self, lay, dock, title: str) -> None:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        combo = self._family_combo(dock)
        form.addRow("配色", combo)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo: self._write_snapshot(
                {"渐变色系": c.currentData()}))
        self._fields["family"] = combo
        lay.addWidget(box)

    def _build_compare_group(self, lay, dock) -> None:
        box = QGroupBox("对比图外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        family = self._family_combo(dock)
        form.addRow("渐变色系", family)
        note = QLineEdit(str(_panel_param(
            self.window, dock, "色标说明",
            _DISPLAY_DEFAULTS["色标说明"])))
        note.setCursorPosition(0)
        note.setPlaceholderText("留空 = 不画色标说明文字")
        form.addRow("色标说明", note)
        corner = QComboBox()
        for label, value in (("右上（默认）", "右上"), ("左上", "左上"),
                             ("右下", "右下"), ("左下", "左下")):
            corner.addItem(label, value)
        cur_corner = _panel_param(self.window, dock, "色标位置",
                                  _DISPLAY_DEFAULTS["色标位置"])
        idx = corner.findData(cur_corner)
        corner.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色标位置", corner)
        stack = QCheckBox("堆叠显示")
        stack.setChecked(bool(_panel_param(self.window, dock, "对比堆叠", False)))
        form.addRow(stack)
        manual = QCheckBox("手动行距")
        manual.setChecked(bool(_panel_param(self.window, dock, "手动行距", False)))
        mult = QDoubleSpinBox()
        mult.setRange(0.1, 10.0)
        mult.setSingleStep(0.1)
        mult.setDecimals(2)
        mult.setKeyboardTracking(False)
        mult.setValue(float(_panel_param(self.window, dock, "行距倍数", 1.0)))
        mult.setEnabled(manual.isChecked())
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(4)
        row_lay.addWidget(manual, 1)
        row_lay.addWidget(QLabel("倍数"))
        row_lay.addWidget(mult)
        form.addRow(row)
        names = QCheckBox("显示数据名")
        names.setChecked(bool(_panel_param(self.window, dock, "显示数据名", False)))
        form.addRow(names)
        scale_chk = QCheckBox("显示色标")
        scale_chk.setChecked(bool(_panel_param(self.window, dock, "色标", False)))
        form.addRow(scale_chk)
        lay.addWidget(box)
        family.currentIndexChanged.connect(
            lambda _i, c=family: self._write_snapshot(
                {"渐变色系": c.currentData()}))
        note.editingFinished.connect(
            lambda e=note: self._write_snapshot({"色标说明": e.text().strip()}))
        corner.currentIndexChanged.connect(
            lambda _i, c=corner: self._write_snapshot(
                {"色标位置": c.currentData()}))
        stack.toggled.connect(
            lambda on: self._write_snapshot({"对比堆叠": bool(on)}))
        manual.toggled.connect(self._on_manual_row_toggled)
        mult.valueChanged.connect(
            lambda v: self._write_snapshot({"行距倍数": float(v)}))
        names.toggled.connect(
            lambda on: self._write_snapshot({"显示数据名": bool(on)}))
        scale_chk.toggled.connect(
            lambda on: self._write_snapshot({"色标": bool(on)}))
        self._fields.update({"family": family, "compare_manual": manual,
                             "compare_mult": mult})

    def _on_manual_row_toggled(self, checked: bool) -> None:
        mult = self._fields.get("compare_mult")
        if mult is not None:
            mult.setEnabled(bool(checked))
        self._write_snapshot({"手动行距": bool(checked)})

    def _build_heatmap_group(self, lay, dock) -> None:
        box = QGroupBox("热图外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        cmap = QComboBox()
        for data in PLOT_CMAP_CHOICES:
            cmap.addItem(data, data)
        cur = _panel_param(self.window, dock, "热图色图", "magma")
        idx = cmap.findData(cur)
        cmap.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色图", cmap)
        norm = QComboBox()
        norm.addItem("全图最强峰", "global")
        norm.addItem("不归一化", "off")
        cnorm = _panel_param(self.window, dock, "热图归一化", "off")
        nidx = norm.findData(cnorm)
        norm.setCurrentIndex(nidx if nidx >= 0 else 1)
        form.addRow("归一化", norm)
        log_chk = QCheckBox("对数强度")
        log_chk.setChecked(bool(_panel_param(self.window, dock, "热图对数", False)))
        form.addRow(log_chk)
        auto = QCheckBox("自动范围")
        auto.setChecked(bool(_panel_param(self.window, dock,
                                          "热图自动范围", True)))
        form.addRow(auto)
        vmin = QDoubleSpinBox()
        vmax = QDoubleSpinBox()
        for spin in (vmin, vmax):
            spin.setRange(0.0, 1e12)
            spin.setDecimals(3)
            spin.setKeyboardTracking(False)
        vmin.setValue(float(_panel_param(self.window, dock, "热图下限", 1.0)))
        vmax.setValue(float(_panel_param(self.window, dock, "热图上限",
                                         100000.0)))
        data = getattr(dock, "heat_data", None)
        if auto.isChecked() and data is not None:
            try:
                shown = _heat_shown(np.asarray(data[1], dtype=float),
                                    str(norm.currentData()))
                lo, hi = _auto_y_range(shown, log_chk.isChecked())
                vmin.setValue(float(lo))
                vmax.setValue(float(hi))
            except Exception:                      # noqa: BLE001
                pass
        vmin.setEnabled(not auto.isChecked())
        vmax.setEnabled(not auto.isChecked())
        form.addRow("下限", vmin)
        form.addRow("上限", vmax)
        names = QCheckBox("显示行名")
        names.setChecked(bool(_panel_param(self.window, dock,
                                           "热图显示数据名", False)))
        form.addRow(names)
        lay.addWidget(box)
        cmap.currentIndexChanged.connect(
            lambda _i, c=cmap: self._write_snapshot(
                {"热图色图": c.currentData()}))
        norm.currentIndexChanged.connect(
            lambda _i, c=norm: self._write_snapshot(
                {"热图归一化": c.currentData()}))
        log_chk.toggled.connect(
            lambda on: self._write_snapshot({"热图对数": bool(on)}))
        auto.toggled.connect(
            lambda on: self._on_heat_auto_toggled(on, vmin, vmax))
        vmin.valueChanged.connect(
            lambda v: self._write_heat_limits(vmin, vmax))
        vmax.valueChanged.connect(
            lambda v: self._write_heat_limits(vmin, vmax))
        names.toggled.connect(
            lambda on: self._write_snapshot({"热图显示数据名": bool(on)}))
        self._fields.update({"heat_cmap": cmap, "heat_norm": norm,
                             "heat_log": log_chk, "heat_auto": auto,
                             "heat_min": vmin, "heat_max": vmax})

    def _on_heat_auto_toggled(self, on: bool, vmin, vmax) -> None:
        vmin.setEnabled(not on)
        vmax.setEnabled(not on)
        values = {"热图自动范围": bool(on)}
        if not on:
            values["热图下限"] = float(vmin.value())
            values["热图上限"] = float(vmax.value())
        self._write_snapshot(values)

    def _write_heat_limits(self, vmin, vmax) -> None:
        if self._syncing:
            return
        auto = self._fields.get("heat_auto")
        if auto is not None and auto.isChecked():
            return
        self._write_snapshot({"热图自动范围": False,
                              "热图下限": float(vmin.value()),
                              "热图上限": float(vmax.value())})

    def _build_2d_group(self, lay, dock) -> None:
        box = QGroupBox("2D 外观")
        form = QFormLayout(box)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft
                               | Qt.AlignmentFlag.AlignVCenter)
        cmap = QComboBox()
        for data in PLOT_CMAP_CHOICES:
            cmap.addItem(data, data)
        cur = _panel_param(self.window, dock, "2D 色图", "magma")
        idx = cmap.findData(cur)
        cmap.setCurrentIndex(idx if idx >= 0 else 0)
        form.addRow("色图", cmap)
        auto = QCheckBox("自动对比度")
        auto.setChecked(bool(_panel_param(self.window, dock,
                                          "自动对比度", True)))
        form.addRow(auto)
        vmin = QDoubleSpinBox()
        vmax = QDoubleSpinBox()
        for spin in (vmin, vmax):
            spin.setRange(0.0, 1e12)
            spin.setDecimals(1)
            spin.setKeyboardTracking(False)
        vmin.setValue(float(_panel_param(self.window, dock,
                                         "对比度下限", 1.0)))
        vmax.setValue(float(_panel_param(self.window, dock,
                                         "对比度上限", 100000.0)))
        vmin.setEnabled(not auto.isChecked())
        vmax.setEnabled(not auto.isChecked())
        form.addRow("下限", vmin)
        form.addRow("上限", vmax)
        beam = QCheckBox("显示束心")
        beam.setChecked(bool(_panel_param(self.window, dock, "显示束心", False)))
        form.addRow(beam)
        lay.addWidget(box)
        cmap.currentIndexChanged.connect(
            lambda _i, c=cmap: self._write_snapshot(
                {"2D 色图": c.currentData()}))
        auto.toggled.connect(
            lambda on: self._on_2d_auto_toggled(on, vmin, vmax))
        vmin.valueChanged.connect(
            lambda v: self._write_2d_limits(vmin, vmax))
        vmax.valueChanged.connect(
            lambda v: self._write_2d_limits(vmin, vmax))
        beam.toggled.connect(
            lambda on: self._write_snapshot({"显示束心": bool(on)}))
        self._fields.update({"2d_cmap": cmap, "2d_auto": auto,
                             "2d_min": vmin, "2d_max": vmax})

    def _on_2d_auto_toggled(self, on: bool, vmin, vmax) -> None:
        vmin.setEnabled(not on)
        vmax.setEnabled(not on)
        values = {"自动对比度": bool(on)}
        if not on:
            values["对比度下限"] = float(vmin.value())
            values["对比度上限"] = float(vmax.value())
        self._write_snapshot(values)

    def _write_2d_limits(self, vmin, vmax) -> None:
        if self._syncing:
            return
        auto = self._fields.get("2d_auto")
        if auto is not None and auto.isChecked():
            return
        self._write_snapshot({"自动对比度": False,
                              "对比度下限": float(vmin.value()),
                              "对比度上限": float(vmax.value())})

    def _build_waterfall_group(self, lay, dock) -> None:
        box = QGroupBox("瀑布外观")
        form = QFormLayout(box)
        manual = QCheckBox("手动行距")
        manual.setChecked(bool(_panel_param(self.window, dock,
                                            "瀑布手动行距", False)))
        mult = QDoubleSpinBox()
        mult.setRange(0.1, 10.0)
        mult.setSingleStep(0.1)
        mult.setDecimals(2)
        mult.setKeyboardTracking(False)
        mult.setValue(float(_panel_param(self.window, dock,
                                         "瀑布行距倍数", 1.0)))
        mult.setEnabled(manual.isChecked())
        form.addRow(manual)
        form.addRow("行距倍数", mult)
        lay.addWidget(box)
        manual.toggled.connect(
            lambda on: self._on_waterfall_manual_toggled(on, mult))
        mult.valueChanged.connect(
            lambda v: self._write_snapshot({"瀑布行距倍数": float(v)}))
        self._fields.update({"wf_manual": manual, "wf_mult": mult})

    def _on_waterfall_manual_toggled(self, on: bool, mult) -> None:
        mult.setEnabled(bool(on))
        self._write_snapshot({"瀑布手动行距": bool(on)})

    # ── 应用修改 ──────────────────────────────────────────────────
    def _schedule_text_apply(self, *_args) -> None:
        if self._syncing:
            return
        self._apply_timer.start(220)

    def _apply_axis_fields(self) -> None:
        if self._syncing:
            return
        self._apply_timer.stop()
        ext = self._current_external()
        if ext is not None:
            self._apply_external_fields(ext)
            return
        dock = self._current_dock()
        if dock is None:
            return
        content = _content(dock)
        ax = _first_axes(content)
        fig = getattr(content, "figure", None)
        if ax is None or fig is None:
            return
        f = self._fields
        title = f.get("title")
        if title is None:
            return
        try:
            ax.set_title(title.text())
            ax.set_xlabel(f["xlabel"].text())
            ax.set_ylabel(f["ylabel"].text())
            scale_w = f.get("scale")
            if scale_w is not None:
                scale = scale_w.currentData()
                if scale != ax.get_yscale():
                    ax.set_yscale(scale)
                    view = f.get("view", "")
                    if (view in ("1D", "对比", "剖面")
                            and _panel_param(self.window, dock,
                                             "纵轴自动", True)):
                        try:
                            ax.relim()
                            ax.autoscale_view(scaley=True)
                        except Exception:          # noqa: BLE001
                            pass
            left = float(f["left"].value())
            bottom = float(f["bottom"].value())
            right = float(f["right"].value())
            top = float(f["top"].value())
            if left < right and bottom < top:
                fig.set_layout_engine(None)
                fig.subplots_adjust(left=left, bottom=bottom,
                                    right=right, top=top)
            dock.figure_saved = False
            self.status_label.setText("已应用外观修改")
            self._schedule_preview()
        except Exception as err:                   # noqa: BLE001
            self.status_label.setText(f"外观修改失败：{err}")

    def _write_snapshot(self, values: dict) -> None:
        if self._syncing:
            return
        dock = self._current_dock()
        if dock is None:
            return
        snap = dict(getattr(dock, "params_snapshot", None) or {})
        snap.update(values)
        dock.params_snapshot = snap
        dock.figure_saved = False
        self._redraw_current()
        self.status_label.setText("已应用外观修改")
        self._schedule_preview()

    def _redraw_current(self) -> None:
        key = self._current_key
        if key is None:
            return
        from xrd_toolkit.gui.plot.refresh import _redraw_panel
        reason = _redraw_panel(self.window, key)
        if reason:
            self.status_label.setText(f"暂时不能重画：{reason}")

    def _schedule_preview(self) -> None:
        self._preview_timer.start(90)

    def _render_preview(self) -> None:
        self._preview_timer.stop()
        fig = self._current_figure()
        if fig is None:
            self.preview.clear("这张图还没有可预览的画布")
            return
        try:
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=150,
                        facecolor="white", edgecolor="white")
            pix = QPixmap()
            pix.loadFromData(buf.getvalue(), "PNG")
            if pix.isNull():
                self.preview.clear("预览渲染失败")
            else:
                self.preview.set_pixmap(pix)
        except Exception as err:                   # noqa: BLE001
            self.preview.clear(f"预览渲染失败：{err}")

    def render_now(self) -> None:
        """工作台上屏时由 _show_workbench_window 调用：确保首帧有图。"""
        if self._current_key is not None:
            self._render_preview()

    # ── 恢复默认 / 导出 / 退出 ────────────────────────────────────
    def _reset_current(self) -> None:
        ext = self._current_external()
        if ext is not None:
            try:
                ext["apply_opts"]({"ylog": False, "grid": False})
            except Exception as err:               # noqa: BLE001
                self.status_label.setText(f"恢复默认失败：{err}")
                return
            self._build_external_properties(ext)
            self._render_preview()
            self.status_label.setText("已恢复默认外观")
            return
        dock = self._current_dock()
        if dock is None:
            return
        key = self._current_key
        view = key.split("|", 1)[0]
        content = _content(dock)
        fig = getattr(content, "figure", None)
        ax = _first_axes(content)
        if ax is None or fig is None:
            return
        title, xlabel, ylabel = _default_texts(
            view, getattr(dock, "panel_display", dock.windowTitle()))
        f = self._fields
        self._syncing = True
        try:
            if "title" in f:
                f["title"].setText(title)
                f["xlabel"].setText(xlabel)
                f["ylabel"].setText(ylabel)
                idx = f["scale"].findData("linear")
                if idx >= 0:
                    f["scale"].setCurrentIndex(idx)
                for name, value in (("left", 0.125), ("bottom", 0.11),
                                    ("right", 0.9), ("top", 0.88)):
                    f[name].setValue(value)
        finally:
            self._syncing = False
        # 先把通用字段套回坐标轴（即时生效）
        self._apply_axis_fields()
        # 再把视图专属显示项恢复默认并重画
        snap = dict(getattr(dock, "params_snapshot", None) or {})
        for name in _RESET_KEYS.get(view, ()):
            if name in _DISPLAY_DEFAULTS:
                snap[name] = _DISPLAY_DEFAULTS[name]
        dock.params_snapshot = snap
        dock.figure_saved = False
        self._redraw_current()
        self._build_properties(dock, key)
        self._render_preview()
        self.status_label.setText("已恢复默认外观")

    def _export_current(self) -> None:
        ext = self._current_external()
        dock = self._current_dock()
        fig = self._current_figure()
        if fig is None:
            self._log_and_status("这张图还没有可导出的画布")
            return
        from xrd_toolkit.gui.plot_export import save_figure_with_options
        if ext is not None:
            stem = str(ext.get("title") or "figure")
        else:
            stem = str(dock.windowTitle()
                       or getattr(dock, "panel_display", "figure"))
        saved = save_figure_with_options(
            self.window, fig, stem, title="导出图片",
            on_edit=lambda: self.status_label.setText("继续编辑当前图"))
        if saved is not None:
            if dock is not None:
                dock.figure_saved = True
            self.status_label.setText(f"已导出：{saved.name}")

    def _log_and_status(self, text: str) -> None:
        self.status_label.setText(text)
        _log(self.window, text)

    def _exit_workbench(self) -> None:
        closer = getattr(self.window, "exit_draw_workbench", None)
        if callable(closer):
            closer()
            return
        btn = getattr(self.window, "draw_btn", None)
        if btn is not None and btn.isChecked():
            btn.setChecked(False)
            return
        parent = self.parentWidget()
        if parent is not None:
            parent.hide()


def open_external_figure(window: QMainWindow, key: str, title: str,
                         figure_getter, get_opts, apply_opts,
                         view_label: str = "工作台图") -> None:
    """从精修/物相/原位等专业工作台跳转画图工作台编辑其当前图。"""
    ensure = getattr(window, "ensure_draw_editor", None)
    if callable(ensure):
        ensure()
    opener = getattr(window, "open_draw_workbench", None)
    if not callable(opener):
        return
    if getattr(window, "draw_editor", None) is None:
        opener(None)
    editor = getattr(window, "draw_editor", None)
    if editor is None:
        return
    editor.register_external(key, title, figure_getter, get_opts,
                             apply_opts, view_label)
    opener(key)


class DrawSubWindow(QMdiSubWindow):
    """画图工作台的中央子窗口：× 只退出模式，不销毁工作台状态。"""

    def __init__(self, window):
        super().__init__()
        self._window = window
        self.panel_key = "Draw|workbench"

    def closeEvent(self, event):                   # noqa: N802
        window = self._window
        if (not getattr(window, "_closing", False)
                and getattr(window, "draw_btn", None) is not None
                and window.draw_btn.isChecked()):
            window.draw_btn.setChecked(False)
        event.ignore()
        self.hide()
