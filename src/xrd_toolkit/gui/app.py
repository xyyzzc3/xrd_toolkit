"""GUI 主程序：窗口组装（文件坞 / 参数坞 / 日志坞 / 工具栏 / 保存关窗流程）。

入口：python -m xrd_toolkit.gui（__main__.py 转发到 main()）。
create_window() 与 main() 分离：测试里可以只建窗口、不进事件循环。

模块图（2026-09-18 从 3622 行单文件拆分，调用方向永远从上往下，
循环导入无路可走）：
    app.py（本模块：窗口组装与保存/关窗流程）
      → plot_views.py   视图注册表 + 出图调度（2D/剖面/1D/瀑布全接
                         线）+ 悬停取点 + 手势（扩展点：
                         _VIEW_BUILDERS/_VIEW_RUNNERS 两张注册表）
      → file_dock.py    左侧文件坞：文件栏（树：原始数据 + 各阶段产物
                         分组）+ 导入/拖放 + 选择工具
      → sources.py      条目的"数据来源"：条目是原始文件还是哪个阶段的
                         产物、该去哪儿取数（跨组读勾选集合的地方只认它）
      → calib.py        校准工作台：参数坞第 2 页表单 + 中央校准图
                         面板 + 自动/手动校准后台任务
      → panels.py        面板容器生命周期：MDI 子窗口/弹出窗口、
                         关闭即遗忘、抓手、平铺、总缩放
      → customize.py     Customize 自绘轴属性对话框
      → panel_state.py   共享层：_log/_content/参数快照/焦点回放/
                         几何收集/自动显示区间
      → tasks.py         后台任务运行器（耗时计算挪出界面线程）

窗口上的公共接口（供面板与测试使用）：
  window.log(text)        写日志区 + 状态行
  window.add_files(paths) 把文件加进左侧文件栏（默认不勾选，见 file_dock）
  window.drop_folder(path) 扫描文件夹加入文件栏（与 [打开文件夹] 同逻辑）
  window.refresh_groups() 重建文件栏里的产物分组（批量处理/算完 1D/
                          清空缓存之后调；实现见 file_dock）
  window.mdi              QMdiArea（绘图区，所有图子窗口的父场地）
  window.plot_docks       {面板键: QMdiSubWindow 或 _FloatedWindow}，
                          键 = f"{视图}|{路径}"，重复文件改名条目再补
                          |显示名 区分；已关闭的面板不在登记表里
  window.focus_panel      参数面板编辑对象 = 面板键（点窗口任意处/
                          计算完成时设定）
  window.params           参数面板控件字典
  window.config_name      当前选中的配置条目 key（如 lmfp1_lab6）
  window.config           完整条目 dict（label / geometry / beam_center）
  各视图面板的画布/坐标轴在面板内容上：_content(dock).axes_1d
  （2D/剖面/瀑布 = axes_2d / axes_profile / axes_waterfall）

兼容再导出：拆分前全部函数都住在 app 模块里，测试等外部代码继续
经 gui_app 访问它们（下方 import 即再导出）。mock.patch 的目标请
指到实现所在的新模块（tests 里已改为 gui_views / gui_customize）。
"""
import os
import re
import sys
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("qtagg")   # 必须在导入 FigureCanvasQTAgg 之前选定 Qt 后端
# 图标题取自文件显示名（重复文件改名可输入中文）→ 字体回退链补上
# macOS 中文字体，缺字形时逐字体回退，标题不会渲染成方框。
# 注意要设 font.family 直接给列表：实测 qtagg 后端下 font.sans-serif
# 列表不触发回退（Agg 可以），中文仍会变方框
# 中文字体**按平台给**（2026-10-04 试用反馈：Windows 上图内中文是方框
# ——原列表全是 Mac 字体 + DejaVu（无中文字形））。matplotlib ≥3.6 按
# 这个列表逐字回退，所以只写"该系统一定有"的那几个；跨平台混着写会在
# 另一个平台上白报 "Font family not found"。
# 2026-12-30：统一套用顶刊风论文图基线（Arial/Helvetica + 平台中文回退、
# 字号/轴线/刻度/图例/TrueType 嵌字体都在 simulation.plot_style 一处管）。
from xrd_toolkit.simulation import plot_style as _plot_style
_plot_style.apply_plot_style()
from PySide6.QtCore import (QEvent, QLibraryInfo, QObject, QPoint,
                            QRectF, Qt, QSize, QTranslator, QUrl)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QIcon,
                            QKeySequence, QPainter, QPainterPath, QShortcut)
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
    QLabel, QInputDialog, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QMdiSubWindow,  # 兼容再导出：测试 isinstance 用
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QSplitter, QStackedWidget, QToolBar,
    QVBoxLayout, QWidget, QDockWidget, QApplication)

from xrd_toolkit import config, paths
from xrd_toolkit.cli import CURVE_EXTS, SUPPORTED_EXTS   # 文件夹导入的格式白名单（与 CLI 菜单一致）
from xrd_toolkit.gui.appearance_dialog import _open_appearance_dialog
from xrd_toolkit.gui.theme import apply_app_theme
from xrd_toolkit.gui import theme as gui_theme
from xrd_toolkit.gui.polish import (
    ToolbarSeparator, install_card_rim, install_dock_titlebars, paint_card_rim)
from xrd_toolkit.config import CONFIGS, DEFAULT_CONFIG, entry_display
# ── 兼容再导出（见模块 docstring）：测试继续经本模块访问 ──
from xrd_toolkit.gui.plot_export import (
    _ask_save_options, _build_export_dialog, _checked_1d_results,
    _run_export, _save_figures, _write_csv_summary, _write_export)
from xrd_toolkit.gui.file_dock import (
    FILE_FILTER, FileTree, _ask_duplicate, _ask_rename, _build_file_dock,
    _dropped_items, _on_file_selected, _refresh_file_label, _scan_folder,
    _sync_current_to_checks, _sync_select_label, _unique_display_name,
    add_files, refresh_open_marks, refresh_product_groups)
# 校准相关按职责分了三块（2026-09-23 拆分）：页面与流程在 calib，
# 中央校准图面板在 calib_panel，配置条目进出在 config_ops。这里全部
# 再导出（见模块 docstring 的"兼容再导出"），外部照旧经 gui_app 取用。
from xrd_toolkit.gui.calib import (
    _build_calib_form, _enter_calib, _exit_calib, _start_auto_calib,
    _start_manual_calib)
from xrd_toolkit.gui.calib_panel import (
    _CalibSubWindow, _clear_calib_points, _close_calib_panel,
    _draw_calib_image, _on_calib_click, _open_calib_panel,
    _undo_calib_point)
from xrd_toolkit.gui.customize import (
    _apply_customize, _build_customize_dialog, _open_customize_dialog)
from xrd_toolkit.gui.panels import (
    _apply_area_zoom, _build_center, _close_panel, _ElideLabel,
    _FloatedWindow, _FocusElideLabel, _PlotSubWindow,
    _set_bottom_strip_visible, _toggle_pop_out)
from xrd_toolkit.gui.panel_state import (
    DATA_PARAM_DEFAULTS, FOCUS_EMPTY_TEXT,
    _apply_auto_contrast, _apply_auto_heatlim, _apply_auto_ylim,
    _bg_geom_sig, _collect_geometry, _content,
    _family_label, _GRADIENT_FAMILY_ORDER, _log,
    _note_user_edit, _param_box_set, _pending_names, _proc_settings,
    _reload_config_combo, _set_focus, set_geometry)
from xrd_toolkit.gui.panel_layout import (
    _restore_param_dock_width, _settle, _widen_param_dock_for_task)
from xrd_toolkit.gui.panel_state import _proc_curve
from xrd_toolkit.gui.plot_compare import (
    _plot_compare, _plot_heatmap, _refresh_compare, _refresh_compare_family,
    _refresh_heat, _refresh_heat_view, _refresh_heatmap_view)
from xrd_toolkit.gui.plot_export import _ask_save_options
from xrd_toolkit.gui.plot_panels import (
    _home_key_reset, _hover_leave, _hover_motion, _magnifier_on,
    _open_plot_panel, _pan_motion, _pan_press, _pan_release, _sync_bar_active,
    _wheel_zoom)
from xrd_toolkit.gui.plot_views import (
    _apply_params, _proc_batch_apply, _proc_keep_this, _proc_save,
    _compute_integration, _draw_1d, _open_source_group, _open_source_view,
    _plot_view, _refresh_1d_display, _refresh_image_display,
    _refresh_heatmap_names, _refresh_profile_angle, _refresh_proc,
    _refresh_waterfalls,
    _retarget_product_panel_to_source, _spawn_task)
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.files.open_figures import set_workbench_open
from xrd_toolkit.gui import watchdog
from xrd_toolkit.services.instrument_baseline import (
    active_baseline_name, load_baseline)
# 自动基线窗口的**默认值**（0.2°，见 background 里的来历）：控件初始值、
# 悬停提示都读它，免得"引擎默认 / 面板默认 / 恢复默认 / 控件初始值"四处
# 各写一个字面量、改一个漏一个（2026-09-28 之前控件就是写死的 1.0）
from xrd_toolkit.services.background import AUTO_WINDOW_DEG

# 参数坞背景/处理设置 helper（2026-10-21 从本文件原样搬出，只改结构）
from xrd_toolkit.gui.param_dock.helpers import (
    _bg_anchor_count, _bg_anchor_file,
    _bg_edit_dock, _connect_pending_hooks, _fit_max_width, _on_bg_mode,
    _on_choose_blank, _on_clear_anchors, _on_pick_anchor,
    _load_processing_recipe_dialog, _save_processing_recipe_dialog,
    _sync_bg_rows, _sync_proc_recipe_rows, _update_bg_count)
from xrd_toolkit.gui.param_dock.pages import (
    _build_check_summary, _build_plot_type_row, _cut_text, _on_cut_add,
    _on_cut_clear, _on_cut_toggled, _select_plot_type, _sync_cut_label,
    _sync_data_row, _sync_geom_row, _sync_smooth_rows)
from xrd_toolkit.gui.param_dock.builder import _build_param_dock

VIEW_NAMES = ("2D", "剖面", "1D", "瀑布")   # 四个图面板（作图按钮的顺序）
# 启动默认几何（新窗口/没有会话时；测试夹具可改这个全局）
STARTUP_GEOMETRY = "cu_lab_1d"

class _GlassToolBar(QToolBar):
    """主工具栏：有背景照片时毛玻璃（模糊照片 + 半透明底色）。"""

    def paintEvent(self, event):                      # noqa: N802
        tokens = None
        painted = False
        try:
            win = self.window()
            bd = getattr(win, "_photo_backdrop", None) \
                if win is not None else None
            if bd is not None and getattr(bd, "active", False):
                tokens = gui_theme.tokens()
                painter = QPainter(self)
                try:
                    painted = bd.paint_frosted_widget(
                        painter, self, self.rect(),
                        tint_hex=tokens["BG"], tint_alpha=0.66)
                finally:
                    painter.end()
        except RuntimeError:
            painted = False
        if not painted:
            super().paintEvent(event)
            tokens = tokens or gui_theme.tokens()
        # 底部发丝渐隐线（中间略深、两端淡出），替代硬边框线
        try:
            painter = QPainter(self)
            try:
                gui_theme.paint_hairline_h(
                    painter, 0, self.width(), self.height() - 0.5,
                    tokens["BORDER_STRONG"], 0.55)
            finally:
                painter.end()
        except RuntimeError:
            pass


class _MainWindow(QMainWindow):
    """顶层窗口：接受拖入文件或文件夹（拖到窗口任意位置）。

    文件 → 加进文件列表；文件夹 → 扫描其中的数据文件。至少拖进
    一个支持类型的文件或一个目录才"接住"（光标变 +）；子控件默认
    不接拖放（日志区显式关掉了文本拖放），事件会冒泡到顶层窗口
    ——一个入口覆盖整个窗口面。drop_callback / drop_folder 由
    create_window 接到 add_files / _scan_folder 上。
    """

    def changeEvent(self, event):                 # noqa: N802（Qt 命名）
        """从最小化/显示桌面回来（"最小化 → 恢复"）的那一步：对一次三个
        坞的显隐（背景见 _resync_docks）。

        **只在真的"最小化 → 不最小化"那一步动手**：2026-10-04 写这版时
        条件写成了"任何状态变化、只要当前不是最小化"，于是进/出 macOS
        全屏（也是 WindowStateChange、也不最小化）会顺带对一次显隐
        （用户 2026-10-16："全屏会导致参数栏隐藏"——坞是入口按钮露出来的、
        当时意图没记上，一对就被收起）。现在按 docstring 的原意收窄成
        最小化恢复的那一步；意图记账同时补齐（见 _switch_entrance /
        _clear_entrance / calib._enter_calib），两层都不再漏。
        """
        super().changeEvent(event)
        if event.type() != QEvent.WindowStateChange:
            return
        now = self.isMinimized()
        was = getattr(self, "_was_minimized", False)
        self._was_minimized = now
        if was and not now:
            _resync_docks(self)

    def __init__(self):
        super().__init__()
        self.drop_callback = None
        self.drop_folder = None
        self.setAcceptDrops(True)

    def paintEvent(self, event):                      # noqa: N802
        """底层：背景照片（模糊）或主题底色，再给卡片/坞画很淡的阴影。"""
        painted = False
        bd = getattr(self, "_photo_backdrop", None)
        if bd is not None:
            try:
                if bd.active:
                    painter = QPainter(self)
                    try:
                        painted = bd.paint_window_background(
                            painter, self.rect())
                    finally:
                        painter.end()
            except RuntimeError:
                painted = False
        if not painted:
            super().paintEvent(event)
        self._paint_card_shadows()
        self._paint_dock_connectors()

    def _card_shadow_targets(self):
        """真正可见的卡片/侧栏（isVisible 会看父级：堆叠页隐藏时不算）。"""
        targets = []
        bd = getattr(self, "_photo_backdrop", None)
        photo_on = bool(bd is not None and getattr(bd, "active", False))
        for attr in ("file_dock", "param_dock", "log_dock",
                     "_workspace_card"):
            if attr == "_workspace_card" and photo_on:
                # 有壁纸时中央空工作区与整窗底图同材质、无缝；不再给
                # 这片透明区域画卡片阴影，免得又出现一条“框”。
                continue
            w = getattr(self, attr, None)
            if w is None:
                continue
            try:
                if not w.isVisible() or w.width() <= 0 or w.height() <= 0:
                    continue
            except RuntimeError:
                continue
            targets.append(w)
        return targets

    def _paint_card_shadows(self):                    # noqa: N802
        """在卡片/侧栏圆角玻璃后面画很淡的柔和阴影（阶段 2）。"""
        targets = self._card_shadow_targets()
        connectors = []
        for rect in self._dock_connector_rects():
            pth = QPainterPath()
            pth.addRect(rect)
            connectors.append(pth)
        painter = QPainter(self)
        try:
            dark = gui_theme.effective_mode() == "dark"
            base_alpha = 72 if dark else 36
            for w in targets:
                if w is None:
                    continue
                try:
                    top = w.mapTo(self, QPoint(0, 0))
                    rect = QRectF(top.x(), top.y(), w.width(), w.height())
                    if w is getattr(self, "_bottom_strip", None):
                        weight = 0.55
                    elif w in (getattr(self, "file_dock", None),
                               getattr(self, "param_dock", None),
                               getattr(self, "log_dock", None)):
                        weight = 1.15
                    else:
                        weight = 0.9
                    # 阴影只画在卡片外侧：卡片本身是半透明玻璃，若把
                    # 阴影也铺到它下面，整张卡的玻璃色会偏暗，并且与无
                    # 阴影处补画的连接玻璃（分隔热区）对不上色。
                    outer_base = QPainterPath()
                    outer_base.addRoundedRect(rect, 8.0, 8.0)
                    for spread, frac, dy in (
                            (5.0, 0.22, 2.0), (2.5, 0.50, 2.0),
                            (0.0, 1.0, 1.0)):
                        r = rect.adjusted(-spread, -spread + dy,
                                          spread, spread + dy)
                        path = QPainterPath()
                        path.addRoundedRect(r, 8.0 + spread, 8.0 + spread)
                        shell = path.subtracted(outer_base)
                        for cut in connectors:
                            shell = shell.subtracted(cut)
                        alpha = int(round(base_alpha * frac * weight))
                        painter.fillPath(shell, QColor(0, 0, 0, alpha))
                except RuntimeError:
                    continue
        finally:
            painter.end()

    def _dock_connector_rects(self):
        """各处 6px 分隔热区的矩形（2026-12-31 统一玻璃接缝）。

        不再只补日志坞两边的缝：文件栏/参数栏与中央区之间的整条竖缝、
        中央区与日志坞之间的横缝，也用同一档玻璃填平，避免壁纸在卡片
        和侧栏之间露出一条黑缝（工作台尤其明显）。
        """
        rects = []
        win_w = float(self.width())
        win_h = float(self.height())
        log = getattr(self, "log_dock", None)
        log_rect = None
        try:
            if (log is not None and not log.isHidden()
                    and not log.isFloating() and log.width() > 0):
                lt = log.mapTo(self, QPoint(0, 0))
                log_rect = (float(lt.x()), float(lt.y()),
                            float(lt.x() + log.width()),
                            float(lt.y() + log.height()))
        except RuntimeError:
            log_rect = None
        stack = getattr(self, "center_stack", None)
        center_rect = None
        try:
            if stack is not None and not stack.isHidden() and stack.width() > 0:
                ct = stack.mapTo(self, QPoint(0, 0))
                center_rect = (float(ct.x()), float(ct.y()),
                               float(ct.x() + stack.width()),
                               float(ct.y() + stack.height()))
        except RuntimeError:
            center_rect = None
        for attr, side in (("file_dock", "left"),
                           ("param_dock", "right")):
            dock = getattr(self, attr, None)
            if dock is None:
                continue
            try:
                if (dock.isHidden() or dock.isFloating()
                        or dock.width() <= 0):
                    continue
                top = dock.mapTo(self, QPoint(0, 0))
                d_left = float(top.x())
                d_right = d_left + dock.width()
                d_y1 = float(top.y())
                d_y2 = min(win_h, d_y1 + dock.height())
            except RuntimeError:
                continue
            if side == "left":
                targets = []
                if center_rect is not None and center_rect[0] > d_right + 0.5:
                    targets.append(center_rect[0])
                if log_rect is not None and log_rect[0] > d_right + 0.5:
                    targets.append(log_rect[0])
                if not targets:
                    continue
                x1, x2 = d_right, min(targets)
            else:
                targets = []
                if center_rect is not None and center_rect[2] < d_left - 0.5:
                    targets.append(center_rect[2])
                if log_rect is not None and log_rect[2] < d_left - 0.5:
                    targets.append(log_rect[2])
                if not targets:
                    continue
                x1, x2 = max(targets), d_left
            if x2 <= x1:
                continue
            rects.append(QRectF(x1, d_y1, x2 - x1, d_y2 - d_y1))
        # 中央区与日志坞之间的 6px 横缝：整条补成玻璃，不露壁纸
        if center_rect is not None and log_rect is not None:
            y1 = center_rect[3]
            y2 = log_rect[1]
            if y2 > y1 + 0.5:
                rects.append(QRectF(center_rect[0], y1,
                                    center_rect[2] - center_rect[0],
                                    y2 - y1))
        return rects

    def _paint_dock_connectors(self):                 # noqa: N802
        """方案 A：把日志坞与左右侧栏之间的 6px 分隔热区补成同色玻璃。

        QMainWindow 的分隔条必须保留 6px 才能拖动调宽（隐藏热区），
        但它原来是一段透明缝；这里按与侧栏相同的 0.66 透明度补画
        玻璃色（照片/渐变主题下透出同款模糊背景），视觉上让日志栏
        贴住文件栏/参数栏。画布四周的 6px 内缩保持不变。
        """
        rects = self._dock_connector_rects()
        if not rects:
            return
        tokens = gui_theme.tokens()
        glass = QColor(tokens["BG"])
        glass.setAlpha(int(round(0.66 * 255)))
        log = getattr(self, "log_dock", None)
        log_y1 = log_y2 = None
        try:
            if (log is not None and not log.isHidden()
                    and not log.isFloating() and log.width() > 0):
                lt = log.mapTo(self, QPoint(0, 0))
                log_y1 = float(lt.y())
                log_y2 = float(lt.y() + log.height())
        except RuntimeError:
            pass
        painter = QPainter(self)
        try:
            painter.setPen(Qt.PenStyle.NoPen)
            for rect in rects:
                painter.fillRect(rect, glass)
            # 侧栏竖缝经过日志坞的那一段：在日志顶/底边补同款描边，
            # 让线条跨过 6px 热区连成一条（否则像露缝）。
            if log_y1 is not None and log_y2 is not None:
                for rect in rects:
                    if rect.height() > 80.0 and rect.width() <= 12.0:
                        if rect.top() <= log_y1 <= rect.bottom():
                            paint_card_rim(
                                painter,
                                QRectF(rect.x(), log_y1, rect.width(), 1.0),
                                radii=(0.0, 0.0, 0.0, 0.0),
                                sides=("top",), emphasis=True)
                        if rect.top() <= log_y2 - 1.0 <= rect.bottom():
                            paint_card_rim(
                                painter,
                                QRectF(rect.x(), log_y2 - 1.0,
                                       rect.width(), 1.0),
                                radii=(0.0, 0.0, 0.0, 0.0),
                                sides=("bottom",), emphasis=True)
        finally:
            painter.end()

    def _on_theme_changed(self):
        """换主题时同步重刷背景照片与文件栏打开标记的颜色。"""
        bd = getattr(self, "_photo_backdrop", None)
        if bd is not None:
            bd.refresh()
        if getattr(self, "file_list", None) is not None:
            try:
                refresh_open_marks(self)
            except Exception:                          # noqa: BLE001
                pass

    def dragEnterEvent(self, event):
        if (self.drop_callback or self.drop_folder) and _dropped_items(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        files, dirs = [], []
        for p in _dropped_items(event):
            (dirs if p.is_dir() else files).append(p)
        if not files and not dirs:
            event.ignore()
            return
        if files and self.drop_callback:
            self.drop_callback([str(p) for p in files])
        for d in dirs:
            if self.drop_folder:
                self.drop_folder(str(d))
        event.acceptProposedAction()

class _PanelClickTracker(QObject):
    """应用级事件过滤器：点任何面板窗口内任何位置都选中该面板。

    与用户讨论定稿：选中子窗口 = 选中参数，不必非点图本体（标题
    栏、边框、图、工具栏都算）。为什么必须是应用级：探针实证
    QWidget 的父过滤器收不到子部件事件（子部件 accept 后事件不
    向上传播，matplotlib 画布恰恰会 accept 鼠标按下）——只有挂
    在 QApplication 上的过滤器能看到一切。收到鼠标按下后从落点
    逐级向上找面板容器（_PlotSubWindow / _FloatedWindow），且该
    容器必须登记在本窗口 plot_docks 里（测试会同时开多个窗口，
    各窗口的过滤器只认自己登记的面板，防止串窗）。只"监听"不
    "拦截"：返回 False，事件照常传递。
    """

    def __init__(self, window: QMainWindow):
        super().__init__(window)   # 挂在窗口上，随窗口销毁
        # 刻意不存 window 引用：QApplication 的过滤器表 → 过滤器 →
        # window 会形成引用环，关掉的窗口永不回收（探针实测全套件
        # 30 个窗口全存活）。窗口就是父对象，用时 self.parent() 取。

    def eventFilter(self, obj, event):
        if event.type() != QEvent.MouseButtonPress:
            return False
        window = self.parent()
        if not isinstance(window, QMainWindow):
            return False   # 窗口已销毁：过滤器随父摘除前的兜底
        w = obj if isinstance(obj, QWidget) else None
        while w is not None:
            if isinstance(w, (_PlotSubWindow, _FloatedWindow)):
                key = w.panel_key
                if window.plot_docks.get(key) is w:
                    _set_focus(window, key, w.windowTitle())
                    # 同键再点也要重新跟随当前图（_set_focus 同键早退）
                    sync = getattr(window, "sync_param_page_to_focus", None)
                    if callable(sync):
                        sync()
                break
            w = w.parentWidget()
        return False   # 不消费事件

# _ElideLabel 已搬到 panels.py（2026-10-07：坐标读数进了绘图区横带，
# 横带建在 panels；这里 import 进来，兼容再导出照旧）

# ══ 底部：日志区（两层之一，状态行在 _build_status 里）════════
def _build_log_dock(window: QMainWindow) -> QDockWidget:
    """日志坞：累积输出（校准结果 / 积分统计都滚在这里），可收起。"""
    dock = QDockWidget("日志", window)
    dock.setObjectName("log_dock")
    window.log_text = QPlainTextEdit()
    window.log_text.setObjectName("log_text")
    window.log_text.setReadOnly(True)
    window.log_text.setMaximumBlockCount(5000)   # 只留最近 5000 行，防涨爆
    # 文本编辑器默认接受拖放：不关掉的话，文件拖到日志区会被它
    # 吞掉（塞成文字），到不了顶层窗口的"拖入文件"入口
    window.log_text.setAcceptDrops(False)
    # 2026-12-18 阶段 2：日志内容包一层圆角玻璃卡片（底部圆角/内边距）
    log_content = QWidget()
    log_content.setObjectName("log_dock_content")
    ll = QVBoxLayout(log_content)
    ll.setContentsMargins(4, 2, 4, 4)
    ll.addWidget(window.log_text)
    dock.setWidget(log_content)
    window.addDockWidget(Qt.BottomDockWidgetArea, dock)
    return dock

def _build_status(window: QMainWindow) -> None:
    """状态行（两层之二）：左侧常驻文字（"就绪"/瞬时消息）+ 右侧
    进度条 | 竖分隔线 | 当前文件。用常驻 QLabel 而不是 showMessage——
    后者超时清空后状态栏会变成看不见的细条。

    实时**坐标读数 2026-10-07 搬去绘图区横带**（panels._build_center：
    看图时眼睛够不着窗口最底部）——本条只剩"消息 + 进度 + 当前文件"，
    竖分隔线改分隔进度条与文件信息。"""
    # 状态栏留一点内边距：毛玻璃/照片背景更舒展，也不会压到文字（2026-12-18）
    window.statusBar().setContentsMargins(6, 0, 6, 4)
    window.status_text = QLabel("就绪")
    window.statusBar().addWidget(window.status_text)
    # 批量进度条（[1D] 等一次勾多张时出现）：开面板、后台积分、只算不画
    # 都走它（见 plot_views._progress_show/_batch_step）。平时藏起来，
    # 不占状态栏的地方；宽度固定，出现时右侧那几项不会左右跳。
    window.batch_progress = QProgressBar()
    window.batch_progress.setObjectName("batch_progress")
    window.batch_progress.setFixedWidth(150)
    window.batch_progress.setMaximumHeight(14)
    window.batch_progress.setTextVisible(True)
    window.batch_progress.setFormat("%v/%m")
    window.batch_progress.setVisible(False)
    window.statusBar().addPermanentWidget(window.batch_progress)
    sep = QFrame()
    sep.setFrameShape(QFrame.Shape.VLine)
    sep.setFrameShadow(QFrame.Shadow.Sunken)
    window.statusBar().addPermanentWidget(sep)
    window.file_label = QLabel("未打开任何文件")
    window.statusBar().addPermanentWidget(window.file_label)

# ══ 顶部：工具栏 ═══════════════════════════════════════════
def _set_app_icon(window: QMainWindow) -> None:
    """把随包的 icon.png 设成应用图标（2026-10-04 试用反馈）。

    Windows 的任务栏/窗口用的是**运行时窗口的图标**：打包时设的 exe
    图标只在资源管理器里显示，运行起来仍是 Qt 的默认图标。这里显式设上
    （macOS 不受影响——它用 .app 里的 icns）。

    **每个进程只设一次**（图标是 application 级属性）：第一版每建一个
    窗口都调，而 setWindowIcon 会同步派发事件（走事件过滤器做枚举转换）
    ——全套件几百个窗口，把测试套件从 29 分钟拖过看门狗线、连着误杀
    两轮（2026-10-04 的转储拍到主线程就停在这条调用里）。
    """
    app = QApplication.instance()
    if app is None or not app.windowIcon().isNull():
        return                     # 进程级属性：设过一次就不再设
    icon_path = paths.shipped_file("icon.png", "packaging/icon.png")
    if icon_path is None:
        return
    app.setWindowIcon(QIcon(str(icon_path)))

def _resync_docks(window: QMainWindow) -> None:
    """把三个坞的显隐对齐到工具栏按钮（幂等；见 _MainWindow.changeEvent）。

    2026-10-04 试用反馈：Windows 上"点右下角显示桌面"、再点任务栏图标
    回来之后，文件/参数/日志三个坞都不见了，要再点一次才出来。本机复现
    不了，这里做**防御**：窗口状态一变就把三个坞对回**用户意图**并重绘。

    为什么不用按钮的勾选状态当依据：坞的显隐是**双向同步**的
    （dock.visibilityChanged → btn.setChecked），坞被程序/系统藏起来时
    按钮会跟着取消勾选——按按钮恢复等于"恢复成不显示"（写这版时测试
    当场逮到）。所以意图只在用户**真点击**按钮时记录（clicked 信号；
    setChecked 不触发它），系统把坞藏了也改不动它。

    **程序自己按用户动作显隐坞的三处也记账**（2026-10-16 补：入口选了
    曝坞、退出入口收坞、进校准曝坞——此前只有按钮点击记，入口露出来的
    坞意图一直是开局那个 False，一对显隐就被收走），见 _switch_entrance /
    _clear_entrance / calib._enter_calib。
    """
    for name, dock in (("文件", window.file_dock),
                       ("参数", window.param_dock),
                       ("日志", window.log_dock)):
        want = getattr(window, "_dock_intent", {}).get(name, True)
        if dock.isVisible() != want:
            dock.setVisible(want)
    window.update()

def _open_with_system(window: QMainWindow, path, what: str,
                      hint: str = "") -> None:
    """用系统默认程序打开一个随包文件（使用说明进浏览器、许可进文本编辑器）。

    path 为 None（随包文件缺失，理论上只会在手改过的包里发生）时记一行
    日志并给出去哪找——不弹错误框吓人。
    """
    if path is None:
        _log(window, f"{what}无法读取（随包文件缺失）{hint}")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

def _open_manual(window: QMainWindow) -> None:
    """[帮助 → 使用说明]：打开随包的《使用说明》HTML（系统浏览器）。"""
    _open_with_system(
        window, paths.shipped_file("使用说明.html", "docs/使用说明.html"),
        "使用说明", "；项目主页 docs/ 下有一份")


def _open_report(window: QMainWindow) -> None:
    """[报告]：把当前会话的 1D/峰/拟合/W-H/物相/精修/原位汇成 HTML。

    模块级延迟导入（同掩膜/精修等入口）：report_export 会 import
    panel_state/peak_view，放在模块顶部容易绕成 app ↔ 这些模块的环。
    """
    from xrd_toolkit.gui.report_export import open_report_dialog
    open_report_dialog(window)


def _open_notices(window: QMainWindow) -> None:
    """打开第三方许可声明（随包分发的那一份）。"""
    _open_with_system(
        window,
        paths.shipped_file("THIRD_PARTY_NOTICES.txt",
                           "packaging/THIRD_PARTY_NOTICES.txt"),
        "第三方许可声明")

def _show_about(window: QMainWindow) -> None:
    """「关于 XRD Toolkit」：名称 / 版本 / 作者 / 许可 + 两个打开入口。

    2026-10-03 加（用户："按照行业规范、市场规范来做"）：桌面软件都有
    这个入口——版本号、许可、说明书从这找。macOS 上经 MenuRole 归入
    应用菜单（顺带补齐 Cmd+Q 等原生项），Windows 上在 [帮助] 里。
    """
    from xrd_toolkit import __version__
    box = QMessageBox(window)
    box.setWindowTitle("关于 XRD Toolkit")
    box.setText(f"<b>XRD Toolkit</b> {__version__}")
    box.setInformativeText(
        "2D / 1D XRD 数据处理：二维图像做标样几何校准与方位角积分，"
        "或直接分析现成 1D 曲线；背景扣除、峰形拟合、全谱精修、"
        "批量对比与热图。\n\n"
        "© 2026 BIAN Chenze · MIT 许可\n"
        "随附的第三方组件（Qt/PySide6、pyFAI、NumPy、SciPy、"
        "Matplotlib 等）各按其许可分发")
    manual_btn = box.addButton("使用说明", QMessageBox.ActionRole)
    lic_btn = box.addButton("第三方许可", QMessageBox.ActionRole)
    box.addButton(QMessageBox.Close)
    box.exec()
    if box.clickedButton() is manual_btn:
        _open_manual(window)
    elif box.clickedButton() is lic_btn:
        _open_notices(window)

def _check_updates(window: QMainWindow) -> None:
    """[帮助 → 检查更新…]：按需联网，不后台轮询。"""
    from xrd_toolkit.gui.update_dialog import check_for_updates
    check_for_updates(window)


# 官网反馈锚点（网站侧同号 #feedback）：界面当前只有中文；保留英文页
# 常量供以后英文界面使用（与官网 index.en.html 对齐）。
FEEDBACK_URL_ZH = "https://xyyzzc3.github.io/xrd_toolkit/#feedback"
FEEDBACK_URL_EN = "https://xyyzzc3.github.io/xrd_toolkit/index.en.html#feedback"


def _feedback_url(language: str = "zh") -> str:
    """按界面语言选反馈页：en* → 英文页，其余 → 中文页。"""
    return FEEDBACK_URL_EN if str(language).lower().startswith("en") \
        else FEEDBACK_URL_ZH


def _open_feedback(window: QMainWindow, language: str = "zh") -> None:
    """[帮助 → 问题反馈]：用系统浏览器打开官网的反馈区。"""
    QDesktopServices.openUrl(QUrl(_feedback_url(language)))
    _log(window, "已打开官网问题反馈页")


def _show_welcome(window: QMainWindow) -> None:
    """Help 菜单 / 空工作区入口：重新显示欢迎页。"""
    from xrd_toolkit.gui.welcome_card import show_welcome, visible_subwindows
    show_welcome(window)
    if visible_subwindows(window.mdi):
        _log(window, "已恢复欢迎页；关掉当前图后会显示出来")


def _build_menu(window: QMainWindow) -> None:
    """菜单栏：帮助 → 使用说明 / 关于（2026-10-03，按桌面软件惯例）。

    0.1 打包分发之后，"这是什么、哪一版、谁做的、许可怎么算、说明书在哪"
    必须有地方可看；F1 开说明书是 Windows 侧的通用习惯（QKeySequence.
    HelpContents），macOS 上系统还会给帮助菜单配搜索框。

    **Windows/Linux 上这条菜单栏是隐藏的**（2026-10-07 用户："windows 是在
    功能栏的上方多出一行，仅有帮助一个选项"——它只装一个「帮助」，白占
    窗口里一整条）。帮助全走工具栏的 [帮助▾]（同一批 QAction，见
    _build_toolbar）。**macOS 保留**：那里的菜单栏是系统级的（屏幕顶部
    全局那条），不占窗口，也是 Apple 惯例里「关于」该住的地方
    （AboutRole 靠它搬到应用菜单）。隐藏后 F1 照常生效（动作显式挂到
    窗口上保底，离屏实测过）。
    """
    help_menu = window.menuBar().addMenu("帮助")
    act_update = help_menu.addAction("检查更新…")
    act_update.triggered.connect(lambda: _check_updates(window))
    act_manual = help_menu.addAction("使用说明")
    act_manual.setShortcut(QKeySequence.HelpContents)      # F1
    act_manual.triggered.connect(lambda: _open_manual(window))
    act_feedback = help_menu.addAction("问题反馈")
    act_feedback.setToolTip("用系统浏览器打开官网的问题反馈区")
    act_feedback.triggered.connect(lambda: _open_feedback(window))
    act_about = help_menu.addAction("关于 XRD Toolkit")
    # macOS：这句让系统把它挪进应用菜单的「关于」位（原生惯例）
    act_about.setMenuRole(QAction.AboutRole)
    act_about.triggered.connect(lambda: _show_about(window))
    help_menu.addSeparator()
    act_welcome = help_menu.addAction("显示欢迎页")
    act_welcome.triggered.connect(lambda: _show_welcome(window))
    window.menu_actions = {"welcome": act_welcome,
                           "update": act_update,
                           "manual": act_manual,
                           "feedback": act_feedback, "about": act_about}
    if sys.platform != "darwin":
        window.menuBar().setVisible(False)
        # F1 保底：动作既在（隐藏的）菜单里、也在 [帮助▾] 菜单里，这里再
        # 挂到窗口这一级——实测"隐藏菜单栏"后它仍能触发
        window.addAction(act_manual)

_MASK_TIP = ("掩膜工作台：画掩膜/自动检测 beamstop/模块缝/坏点，"
             "生成掩膜后的 2D 数据（原图 + 掩膜），再去做 1D")

# 所有工作台按钮（校准 + 四个中央工作台）：同一时刻只许亮一个。
# 新增工作台只要把按钮命名成 <name>_btn 并进这张表。
_WORKBENCH_BUTTONS = ("calib", "mask", "refine", "phase", "insitu",
                      "draw")


def _exit_other_workbenches(window: QMainWindow, keep, *,
                            include_calib=True) -> None:
    """退出除 keep 外的所有工作台（再点按钮走各自的 toggled → 退出流程）。

    include_calib=False 只给 `_switch_entrance` 用：那条路要先判断
    "用户点的是不是当前已亮着的入口"，而退出校准会走 `_clear_entrance`
    把刚点的入口按钮也熄灭——先退校准会把这次点击误判成"再点一次退出"。
    """
    for name in _WORKBENCH_BUTTONS:
        if name == keep or (name == "calib" and not include_calib):
            continue
        btn = getattr(window, f"{name}_btn", None)
        if btn is not None and btn.isChecked():
            btn.setChecked(False)
    # 防御（2026-11-12）：按钮可能已经被弹起、但校准面板还活着（卡顿/半
    # 状态时点过一次切换）。只要目标不是校准，就把残留面板关干净，免得
    # 后面的工作台子窗口被 MDI 的半状态挡住、看着像"打不开"。
    calib_btn = getattr(window, "calib_btn", None)
    if (keep != "calib"
            and getattr(window, "calib_dock", None) is not None
            and calib_btn is not None and not calib_btn.isChecked()):
        from xrd_toolkit.gui.calib_mode import _exit_calib   # 破循环
        _exit_calib(window)


def _open_entry_in_workbench(window: QMainWindow, item) -> bool:
    """文件栏双击的路由：工作台开着时，这一条就是"当前对象"。

    校准：换标样；掩膜：换当前图像（批量范围仍用勾选）；物相/精修：
    换当前 1D 曲线（含处理产物）；序列批处理：提示用勾选批量。返回
    True = 这一下已经消费掉，不再走默认的"打开 2D/1D 面板"。
    """
    src = gui_sources.source_of(item)
    if src is None:
        return False
    if (getattr(window, "calib_btn", None) is not None
            and window.calib_btn.isChecked()):
        if src.kind != gui_sources.RAW:
            return False
        from xrd_toolkit.gui.calib_mode import _select_calib_file
        _select_calib_file(window, src.path)
        return True
    if getattr(window, "_mask_active", False):
        if src.kind != gui_sources.RAW:
            return False
        editor = getattr(window, "mask_editor", None)
        if editor is None:
            return False
        editor.load_image(Path(src.path))
        return True
    if getattr(window, "_phase_active", False) or getattr(
            window, "_refine_active", False):
        if src.kind not in (gui_sources.ONED, gui_sources.BG,
                            gui_sources.CURVE):
            return False
        editor = (window.phase_editor if getattr(window, "_phase_active", False)
                  else window.refine_editor)
        if editor is None or not hasattr(editor, "select_source"):
            return False
        return editor.select_source(src)
    if (getattr(window, "_insitu_active", False)
            and src.kind == gui_sources.RAW):
        _log(window, "序列批处理是按帧批量：先勾选帧，"
                     "再点 [用勾选的帧]")
        return True
    if getattr(window, "_draw_active", False):
        editor = getattr(window, "draw_editor", None)
        if editor is not None:
            path = str(src.path)
            for key, dock in list(window.plot_docks.items()):
                if (str(getattr(dock, "panel_file", "") or "") == path
                        or str(getattr(dock, "panel_display", "")) ==
                        str(src.display)):
                    editor.refresh_documents(select_key=key)
                    return True
            _log(window, "画图工作台：从左侧图列表选择要修改的图")
            return True
    return False


def _open_mask_workbench(window: QMainWindow) -> None:
    """打开/前置中央掩膜工作台（工具栏 [掩膜]）。

    内容（MaskWorkbench）常驻主窗口；中央堆叠页只是显示容器。× 关闭 =
    退出掩膜模式（参数坞/日志坞恢复），内容不销毁，下次原样继续。
    模块级延迟导入避开 app ↔ mask_editor 的环。
    """
    from xrd_toolkit.gui.mask_editor import MaskWorkbench
    from xrd_toolkit.gui.workbench_page import WorkbenchPage
    if getattr(window, "mask_editor", None) is None:
        window.mask_editor = MaskWorkbench(window)
        pending_mask = getattr(window, "_legacy_mask_preset", None)
        if isinstance(pending_mask, dict):
            window._legacy_mask_preset = None
            apply_legacy = getattr(window.mask_editor,
                                   "apply_legacy_mask_recipe", None)
            if callable(apply_legacy):
                apply_legacy(pending_mask)
    dock = getattr(window, "mask_dock", None)
    if dock is None:
        def _close():
            btn = getattr(window, "mask_btn", None)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            else:
                _exit_mask_mode(window)

        dock = WorkbenchPage(
            window, "掩膜工作台", on_close=_close,
            panel_key="Mask|workbench", object_name="mask_workbench")
        dock.setWidget(window.mask_editor)
        stack = getattr(window, "center_stack", None)
        if stack is not None:
            stack.addWidget(dock)
        window.mask_dock = dock
    window.mask_editor.prefer_checked_image()
    _show_workbench_page(window, dock)


def _enter_mask_mode(window: QMainWindow) -> None:
    """进入掩膜工作台：露出参数坞「掩膜」页，中央换成掩膜工作台。

    2026-11-14 用户：和校准一样——中间只放图，调整控件在参数栏。
    日志坞继续收起（工作台自带消息/状态行），文件栏保留（双击 =
    换当前图像），参数坞按"不缩小中央 2D 图"的余量拉宽。
    """
    if getattr(window, "_mask_active", False):
        return
    # 五种工作台互斥：先把校准/精修/物相/原位退掉（各自恢复自己的状态）
    _exit_other_workbenches(window, "mask")
    window._mask_active = True
    window._mask_prev_entrance = getattr(window, "_last_entrance", None)
    window._mask_param_prev = window.param_stack.currentIndex()
    window._mask_dock_saved = {
        name: window._dock_intent.get(name, False)
        for name in ("文件", "参数", "日志")}
    window._dock_intent["文件"] = True
    window._dock_intent["参数"] = True
    window._dock_intent["日志"] = False
    _resync_docks(window)
    # 五个分析入口熄灯（参数页不动，退出时按 _mask_prev_entrance 复原）
    _highlight_entrance(window, None)
    window.mode_label.setText("掩膜模式")
    # 首次构建掩膜台/载入 2048² 图要几百毫秒：亮等待光标
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        _open_mask_workbench(window)
        mask_page = window.PARAM_PAGES.get("掩膜")
        if mask_page is not None:
            window.param_stack.setCurrentIndex(mask_page)
        mask_exit = getattr(window, "mask_exit_btn", None)
        if mask_exit is not None:
            mask_exit.setVisible(True)
        _settle(window)          # 页面/子窗口先摆好，下面量宽度才准
        _widen_param_dock_for_task(
            window, getattr(window.mask_editor, "ax_img", None))
    finally:
        QApplication.restoreOverrideCursor()
    # Home 键：工作台自己的 [复位视图] 接管；主窗口那条先让开，
    # 否则两个 WindowShortcut 同键 = Qt 判定歧义、两条都不触发
    main_home = getattr(window, "home_shortcut", None)
    if main_home is not None:
        main_home.setEnabled(False)
    window.mask_editor.home_sc.setEnabled(True)
    window.mask_btn.setText("退出掩膜")
    window.mask_btn.setToolTip("退出掩膜工作台，回到分析模式")
    _log(window, "进入掩膜模式")


def _exit_mask_mode(window: QMainWindow) -> None:
    """退出掩膜工作台：隐藏子窗口（状态保留）+ 恢复参数/日志坞。"""
    if not getattr(window, "_mask_active", False):
        return
    window._mask_active = False
    set_workbench_open(window, None)   # 工作台图不再显示：蓝点收回
    # Home 键还给主窗口（工作台隐藏后它的快捷键不该再抢）
    editor = getattr(window, "mask_editor", None)
    if editor is not None:
        editor.home_sc.setEnabled(False)
    main_home = getattr(window, "home_shortcut", None)
    if main_home is not None:
        main_home.setEnabled(True)
    # 参数坞翻回进入前的页、宽度还原（2026-11-14）。宽度要在坞还露着
    # 时还原：QDockWidget 隐藏后 resizeDocks 不生效。
    pages = getattr(window, "PARAM_PAGES", {})
    prev_page = getattr(window, "_mask_param_prev", None)
    window._mask_param_prev = None
    if prev_page is None or prev_page == pages.get("掩膜"):
        prev_page = pages.get("1D", 0)
    window.param_stack.setCurrentIndex(prev_page)
    mask_exit = getattr(window, "mask_exit_btn", None)
    if mask_exit is not None:
        mask_exit.setVisible(False)
    _restore_param_dock_width(window)
    saved = getattr(window, "_mask_dock_saved", None) or {}
    for name, want in saved.items():
        window._dock_intent[name] = want
    window._mask_dock_saved = None
    stack = getattr(window, "center_stack", None)
    page = getattr(window, "_center_workspace_page", None)
    if stack is not None and page is not None:
        stack.setCurrentWidget(page)
    _resync_docks(window)
    prev = getattr(window, "_mask_prev_entrance", None)
    if prev is not None:
        _highlight_entrance(window, prev)
    window.mode_label.setText("分析模式")
    window.mask_btn.setText("掩膜")
    window.mask_btn.setToolTip(_MASK_TIP)
    _log(window, "退出掩膜模式")


def _on_mask_mode(window: QMainWindow, on: bool) -> None:
    if on:
        _enter_mask_mode(window)
    else:
        _exit_mask_mode(window)


def prepare_refine_source(window: QMainWindow, curve_key, cif_path):
    """[送去精修] 进入精修模式前先把曲线/CIF 选好（2026-11-18）。

    先选好再显示，工作台第一帧就是观测曲线，不会先闪一张空白/占位。
    这里只造编辑器，不建子窗口；随后正常走 [精修] 入口。
    """
    from xrd_toolkit.gui.refine_workbench import RefineWorkbench
    editor = getattr(window, "refine_editor", None)
    if editor is None:
        editor = RefineWorkbench(window)
        window.refine_editor = editor
    editor.set_source(curve_key, str(cif_path) if cif_path else None)
    return editor


def _select_checked_curve(window: QMainWindow, editor) -> bool:
    """进入物相/精修：文件栏勾选的第一条 1D/处理产物优先（2026-11-12）。

    勾选是唯一的选择表达；没有勾选时保持编辑器原来的当前对象
    （下拉/上次用过的那条）。认 1D 产物、处理产物和外部 1D 曲线；
    原始 2D 图要先积分。
    """
    src = gui_sources.first_checked_source(
        window, (gui_sources.ONED, gui_sources.BG, gui_sources.CURVE))
    if src is None:
        return False
    if editor.select_source(src):
        _log(window, f"物相/精修：用文件栏勾选的第 1 条曲线 {src.display}")
        return True
    return False


_REFINE_TIP = ("精修工作台：选一条 1D 曲线和一张 CIF，"
               "做 Le Bail 或结构全谱拟合")


def _open_refine_workbench(window: QMainWindow) -> None:
    """打开/前置中央精修工作台（工具栏 [精修]）。

    与掩膜工作台同一套做法：内容常驻，中央堆叠页只是显示容器；× 关闭
    = 退出精修模式，内容不销毁。模块级延迟导入避开 app ↔
    refine_workbench 的环。
    """
    from xrd_toolkit.gui.refine_workbench import RefineWorkbench
    from xrd_toolkit.gui.workbench_page import WorkbenchPage
    if getattr(window, "refine_editor", None) is None:
        window.refine_editor = RefineWorkbench(window)
        from xrd_toolkit.gui import ui_state
        ui_state.restore_workbench_layout(window.refine_editor, "refine")
    dock = getattr(window, "refine_dock", None)
    if dock is None:
        def _close():
            btn = getattr(window, "refine_btn", None)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            else:
                _exit_refine_mode(window)

        dock = WorkbenchPage(
            window, "精修工作台", on_close=_close,
            panel_key="Refine|workbench", object_name="refine_workbench")
        dock.setWidget(window.refine_editor)
        stack = getattr(window, "center_stack", None)
        if stack is not None:
            stack.addWidget(dock)
        window.refine_dock = dock
    window.refine_editor.refresh_curves()
    window.refine_editor.refresh_cifs()
    _select_checked_curve(window, window.refine_editor)
    # 堆叠页显示：切页 + 同步画一帧（render_now），首帧不再闪白。
    _show_workbench_page(window, dock)


def _enter_refine_mode(window: QMainWindow) -> None:
    """进入精修工作台：收起参数/日志坞，中央换成精修工作台。"""
    if getattr(window, "_refine_active", False):
        return
    # 五种工作台互斥：先把校准/掩膜/物相/原位退掉
    _exit_other_workbenches(window, "refine")
    window._refine_active = True
    window._refine_prev_entrance = getattr(window, "_last_entrance", None)
    window._refine_dock_saved = {
        name: window._dock_intent.get(name, False)
        for name in ("文件", "参数", "日志")}
    # 窗口化（2026-12-16）：窄窗口（<1200）工作台自动收起文件栏，
    # 给物相/精修/批处理的最小内容宽腾地方；工具栏 [文件] 仍可展开。
    window._dock_intent["文件"] = window.width() >= 1200
    window._dock_intent["参数"] = False
    window._dock_intent["日志"] = False
    _resync_docks(window)
    _highlight_entrance(window, None)
    window.mode_label.setText("精修模式")
    _open_refine_workbench(window)
    window.refine_btn.setText("退出精修")
    window.refine_btn.setToolTip("退出精修工作台，回到分析模式")
    _log(window, "进入精修模式")


def _exit_refine_mode(window: QMainWindow) -> None:
    """退出精修工作台：隐藏子窗口（状态保留）+ 恢复参数/日志坞。"""
    if not getattr(window, "_refine_active", False):
        return
    window._refine_active = False
    set_workbench_open(window, None)
    saved = getattr(window, "_refine_dock_saved", None) or {}
    for name, want in saved.items():
        window._dock_intent[name] = want
    window._refine_dock_saved = None
    stack = getattr(window, "center_stack", None)
    page = getattr(window, "_center_workspace_page", None)
    if stack is not None and page is not None:
        stack.setCurrentWidget(page)
    _resync_docks(window)
    prev = getattr(window, "_refine_prev_entrance", None)
    if prev is not None:
        _highlight_entrance(window, prev)
    window.mode_label.setText("分析模式")
    window.refine_btn.setText("精修")
    window.refine_btn.setToolTip(_REFINE_TIP)
    _log(window, "退出精修模式")


def _on_refine_mode(window: QMainWindow, on: bool) -> None:
    if on:
        _enter_refine_mode(window)
    else:
        _exit_refine_mode(window)


_PHASE_TIP = ("物相工作台：选一条 1D 曲线，对相库里的 CIF 打峰位匹配分")


def _open_phase_workbench(window: QMainWindow) -> None:
    """打开/前置中央物相工作台（工具栏 [物相]）。"""
    from xrd_toolkit.gui.phase_workbench import PhaseWorkbench
    from xrd_toolkit.gui.workbench_page import WorkbenchPage
    if getattr(window, "phase_editor", None) is None:
        window.phase_editor = PhaseWorkbench(window)
        from xrd_toolkit.gui import ui_state
        ui_state.restore_workbench_layout(window.phase_editor, "phase")
    dock = getattr(window, "phase_dock", None)
    if dock is None:
        def _close():
            btn = getattr(window, "phase_btn", None)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            else:
                _exit_phase_mode(window)

        dock = WorkbenchPage(
            window, "物相工作台", on_close=_close,
            panel_key="Phase|workbench", object_name="phase_workbench")
        dock.setWidget(window.phase_editor)
        stack = getattr(window, "center_stack", None)
        if stack is not None:
            stack.addWidget(dock)
        window.phase_dock = dock
    window.phase_editor.refresh_curves()
    _select_checked_curve(window, window.phase_editor)
    _show_workbench_page(window, dock)


def _enter_phase_mode(window: QMainWindow) -> None:
    """进入物相工作台：收起参数/日志坞，中央换成物相工作台。"""
    if getattr(window, "_phase_active", False):
        return
    # 五种工作台互斥：先把校准/掩膜/精修/原位退掉
    _exit_other_workbenches(window, "phase")
    window._phase_active = True
    window._phase_prev_entrance = getattr(window, "_last_entrance", None)
    window._phase_dock_saved = {
        name: window._dock_intent.get(name, False)
        for name in ("文件", "参数", "日志")}
    # 窗口化（2026-12-16）：窄窗口（<1200）工作台自动收起文件栏，
    # 给物相/精修/批处理的最小内容宽腾地方；工具栏 [文件] 仍可展开。
    window._dock_intent["文件"] = window.width() >= 1200
    window._dock_intent["参数"] = False
    window._dock_intent["日志"] = False
    _resync_docks(window)
    _highlight_entrance(window, None)
    window.mode_label.setText("物相模式")
    _open_phase_workbench(window)
    window.phase_btn.setText("退出物相")
    window.phase_btn.setToolTip("退出物相工作台，回到分析模式")
    _log(window, "进入物相模式")


def _exit_phase_mode(window: QMainWindow) -> None:
    """退出物相工作台：隐藏子窗口（状态保留）+ 恢复参数/日志坞。"""
    if not getattr(window, "_phase_active", False):
        return
    window._phase_active = False
    set_workbench_open(window, None)
    saved = getattr(window, "_phase_dock_saved", None) or {}
    for name, want in saved.items():
        window._dock_intent[name] = want
    window._phase_dock_saved = None
    stack = getattr(window, "center_stack", None)
    page = getattr(window, "_center_workspace_page", None)
    if stack is not None and page is not None:
        stack.setCurrentWidget(page)
    _resync_docks(window)
    prev = getattr(window, "_phase_prev_entrance", None)
    if prev is not None:
        _highlight_entrance(window, prev)
    window.mode_label.setText("分析模式")
    window.phase_btn.setText("物相")
    window.phase_btn.setToolTip(_PHASE_TIP)
    _log(window, "退出物相模式")


def _on_phase_mode(window: QMainWindow, on: bool) -> None:
    if on:
        _enter_phase_mode(window)
    else:
        _exit_phase_mode(window)


_INSITU_TIP = ("序列批处理工作台（通用多相·批处理设置）：任意相逐帧精修，"
               "原位、加热、合成等时间序列都能跑；逐帧继承种子，"
               "结果表 + 趋势图")


def _open_insitu_workbench(window: QMainWindow) -> None:
    """打开/前置中央序列批处理工作台（工具栏 [序列批处理]）。"""
    from xrd_toolkit.gui.insitu_workbench import InSituWorkbench
    from xrd_toolkit.gui.workbench_page import WorkbenchPage
    if getattr(window, "insitu_editor", None) is None:
        window.insitu_editor = InSituWorkbench(window)
        from xrd_toolkit.gui import ui_state
        ui_state.restore_workbench_layout(window.insitu_editor, "insitu")
    dock = getattr(window, "insitu_dock", None)
    if dock is None:
        def _close():
            btn = getattr(window, "insitu_btn", None)
            if btn is not None and btn.isChecked():
                btn.setChecked(False)
            else:
                _exit_insitu_mode(window)

        dock = WorkbenchPage(
            window, "序列批处理工作台（通用多相）", on_close=_close,
            panel_key="InSitu|workbench", object_name="insitu_workbench")
        dock.setWidget(window.insitu_editor)
        stack = getattr(window, "center_stack", None)
        if stack is not None:
            stack.addWidget(dock)
        window.insitu_dock = dock
    _show_workbench_page(window, dock)


def _enter_insitu_mode(window: QMainWindow) -> None:
    """进入序列批处理工作台：收起参数/日志坞，中央换成该工作台。"""
    if getattr(window, "_insitu_active", False):
        return
    _exit_other_workbenches(window, "insitu")
    window._insitu_active = True
    set_workbench_open(window, None)   # 批处理没有单一"当前图"
    window._insitu_prev_entrance = getattr(window, "_last_entrance", None)
    window._insitu_dock_saved = {
        name: window._dock_intent.get(name, False)
        for name in ("文件", "参数", "日志")}
    # 窗口化（2026-12-16）：窄窗口（<1200）工作台自动收起文件栏，
    # 给物相/精修/批处理的最小内容宽腾地方；工具栏 [文件] 仍可展开。
    window._dock_intent["文件"] = window.width() >= 1200
    window._dock_intent["参数"] = False
    window._dock_intent["日志"] = False
    _resync_docks(window)
    _highlight_entrance(window, None)
    window.mode_label.setText("序列批处理模式")
    _open_insitu_workbench(window)
    editor = window.insitu_editor
    checked_raw = [s for s in gui_sources.checked_sources(window)
                   if s.kind == gui_sources.RAW]
    if checked_raw and not editor.frames:
        # 还没有帧：直接用勾选（2026-11-12 用户：进入要跟随勾选）。
        editor._use_checked_frames()
    elif checked_raw:
        # 已有文件夹/方案帧：不悄悄覆盖，提示可切换。
        editor._set_status(
            f"文件栏有 {len(checked_raw)} 张勾选原始图；"
            "点 [用勾选的帧] 可改用它们")
    window.insitu_btn.setText("退出序列批处理")
    window.insitu_btn.setToolTip("退出序列批处理工作台，回到分析模式")
    _log(window, "进入序列批处理模式")


def _exit_insitu_mode(window: QMainWindow) -> None:
    """退出序列批处理工作台：隐藏子窗口（状态保留）+ 恢复参数/日志坞。"""
    if not getattr(window, "_insitu_active", False):
        return
    window._insitu_active = False
    set_workbench_open(window, None)
    saved = getattr(window, "_insitu_dock_saved", None) or {}
    for name, want in saved.items():
        window._dock_intent[name] = want
    window._insitu_dock_saved = None
    stack = getattr(window, "center_stack", None)
    page = getattr(window, "_center_workspace_page", None)
    if stack is not None and page is not None:
        stack.setCurrentWidget(page)
    _resync_docks(window)
    prev = getattr(window, "_insitu_prev_entrance", None)
    if prev is not None:
        _highlight_entrance(window, prev)
    window.mode_label.setText("分析模式")
    window.insitu_btn.setText("序列批处理")
    window.insitu_btn.setToolTip(_INSITU_TIP)
    _log(window, "退出序列批处理模式")


def _on_insitu_mode(window: QMainWindow, on: bool) -> None:
    if on:
        _enter_insitu_mode(window)
    else:
        _exit_insitu_mode(window)


_DRAW_TIP = ("画图工作台：选一张图 → 修改标题/坐标轴/配色/外观 → 导出图片；"
             "所有图面板的改图入口统一跳到这里")


def _open_draw_workbench_dock(window: QMainWindow):
    """创建/取得画图工作台页面（方案 C：中央堆叠页，不进 MDI）。"""
    from xrd_toolkit.gui.plot_workbench import PlotWorkbench, DrawPage
    if getattr(window, "draw_editor", None) is None:
        window.draw_editor = PlotWorkbench(window)
    dock = getattr(window, "draw_dock", None)
    if dock is None:
        dock = DrawPage(window)
        dock.setObjectName("draw_workbench")
        dock.setWidget(window.draw_editor)
        stack = getattr(window, "center_stack", None)
        if stack is not None:
            stack.addWidget(dock)
        window.draw_dock = dock
        dock.setWindowTitle("画图工作台")
    return dock


def _show_workbench_page(window: QMainWindow, dock=None) -> None:
    """把中央堆叠页切到某个工作台并确保首帧已画（底层 MDI 完全不动）。"""
    if dock is None:
        return
    stack = getattr(window, "center_stack", None)
    if stack is not None and stack.indexOf(dock) >= 0:
        if stack.currentWidget() is not dock:
            stack.setCurrentWidget(dock)
    dock.setVisible(True)
    dock.raise_()
    widget = dock.widget() if hasattr(dock, "widget") else None
    if widget is not None:
        widget.ensurePolished()
        layout = widget.layout()
        if layout is not None:
            layout.activate()
        render = getattr(widget, "render_now", None)
        if callable(render):
            try:
                render()
            except Exception:                  # noqa: BLE001
                pass


def _show_draw_workbench_page(window: QMainWindow, dock=None) -> None:
    """画图工作台版本：保持旧函数名，转调通用堆叠页显示。"""
    if dock is None:
        dock = getattr(window, "draw_dock", None)
    _show_workbench_page(window, dock)


def _open_draw_workbench(window: QMainWindow, select_key=None) -> None:
    """打开/前置画图工作台；select_key 指定先选中哪张图。"""
    transfer = getattr(window, "_draw_pending_transfer", None)
    window._draw_pending_transfer = None
    if select_key is not None:
        window._draw_pending_key = select_key
        window._draw_pending_transfer = (
            transfer if transfer == select_key else None)
    else:
        window._draw_pending_key = None
        window._draw_pending_transfer = None
    if getattr(window, "_draw_active", False):
        dock = _open_draw_workbench_dock(window)
        pending = getattr(window, "_draw_pending_key", None)
        transfer_key = getattr(window, "_draw_pending_transfer", None)
        window._draw_pending_key = None
        window._draw_pending_transfer = None
        window.draw_editor.refresh_documents(
            select_key=pending, transfer_key=transfer_key)
        _show_draw_workbench_page(window, dock)
        return
    btn = getattr(window, "draw_btn", None)
    if btn is not None and not btn.isChecked():
        btn.setChecked(True)          # 触发 _on_draw_mode → 进入工作台
    else:
        _enter_draw_mode(window)


def _enter_draw_mode(window: QMainWindow) -> None:
    """进入画图工作台：收起参数/日志坞，中央换成工作台（互斥）。"""
    if getattr(window, "_draw_active", False):
        return
    _exit_other_workbenches(window, "draw")
    window._draw_active = True
    window._draw_prev_entrance = getattr(window, "_last_entrance", None)
    window._draw_dock_saved = {
        name: window._dock_intent.get(name, False)
        for name in ("文件", "参数", "日志")}
    # 画图工作台自带图列表，文件栏默认收起，把宽度让给预览；
    # 顶部 [文件] 开关仍可随时展开（同参数/日志）。
    window._dock_intent["文件"] = False
    window._dock_intent["参数"] = False
    window._dock_intent["日志"] = False
    _resync_docks(window)
    _highlight_entrance(window, None)
    window.mode_label.setText("画图模式")
    # 不再隐藏底栏/记 MDI 几何/最大化子窗口：只切中央堆叠页，底层
    # MDI 子窗口的尺寸与画布一像素不动。
    dock = _open_draw_workbench_dock(window)
    pending = getattr(window, "_draw_pending_key", None)
    transfer_key = getattr(window, "_draw_pending_transfer", None)
    window._draw_pending_key = None
    window._draw_pending_transfer = None
    window.draw_editor.refresh_documents(
        select_key=pending, transfer_key=transfer_key)
    _show_draw_workbench_page(window, dock)
    btn = getattr(window, "draw_btn", None)
    if btn is not None:
        btn.setText("退出画图")
        btn.setToolTip("退出画图工作台，回到分析模式")
    _log(window, "进入画图工作台")


def _exit_draw_mode(window: QMainWindow) -> None:
    """退出画图工作台：切回分析页 + 恢复坞（底层 MDI 完全不动）。"""
    if not getattr(window, "_draw_active", False):
        return
    window._draw_active = False
    set_workbench_open(window, None)
    editor = getattr(window, "draw_editor", None)
    if editor is not None:
        for attr in ("_apply_timer", "_preview_timer"):
            timer = getattr(editor, attr, None)
            if timer is not None and timer.isActive():
                timer.stop()
    saved = getattr(window, "_draw_dock_saved", None) or {}
    for name, want in saved.items():
        window._dock_intent[name] = want
    window._draw_dock_saved = None
    # 先切回分析页，再恢复坞：若反过来（画图页还前台时把文件坞露出），
    # 画图页最小宽度 + 文件坞会把主窗口撑宽，退出后窗口/图就“变形”。
    # 底层 MDI 子窗口从未被改尺寸/最大化状态，所以不需要几何快照
    # 恢复，也不需要逐个伪造 resize 或同步重画（方案 C）。
    stack = getattr(window, "center_stack", None)
    page = getattr(window, "_center_workspace_page", None)
    if stack is not None and page is not None:
        stack.setCurrentWidget(page)
    _resync_docks(window)
    prev = getattr(window, "_draw_prev_entrance", None)
    if prev is not None:
        _highlight_entrance(window, prev)
    window.mode_label.setText("分析模式")
    _set_bottom_strip_visible(window, True)
    btn = getattr(window, "draw_btn", None)
    if btn is not None:
        prev = btn.blockSignals(True)
        btn.setChecked(False)
        btn.blockSignals(prev)
        btn.setText("画图")
        btn.setToolTip(_DRAW_TIP)
    _sync_param_page_to_focus(window)
    _log(window, "退出画图工作台")


def _on_draw_mode(window: QMainWindow, on: bool) -> None:
    if on:
        _enter_draw_mode(window)
    else:
        _exit_draw_mode(window)


def _toolbar_sep(tb) -> None:
    """工具栏分组分隔：留白 + 上下渐隐的竖发丝线（QToolBar::separator
    在毛玻璃自绘模式下不会被画出来，所以用真正的子控件）。"""
    tb.addWidget(ToolbarSeparator(tb))


def _build_toolbar(window: QMainWindow) -> None:
    """工具栏 = 五个入口 + [掩膜] / [精修] / [物相] / [序列批处理] 工作台 + 面板开关 + [帮助]。

    分组与顺序（用户 2026-10-07 两轮讨论定稿，2026-10-27 加掩膜，
    2026-10-30 加 精修；2026-12-02 原位改名"序列批处理"并单独成组）：
    `[校准][掩膜] │ [原图] [1D] [处理] [对比] │ [物相][精修] │
    [序列批处理] │ [报告] │ [文件][参数][日志] │ [帮助▾]`——左边一格是
    "一次性设置"（校准 / mask），中间四个是每天干活的循环，按数据流排：
    **原图**（直接看/直接算原图：2D / 剖面 / 瀑布）→ **1D**（积分主台）→
    **处理**（链加工）→ **对比**（多文件汇总）；再右边是重分析工作台
    （物相 → 精修），与掩膜一样开中央子窗口，不占参数页；序列批处理
    单独一组（不只原位，加热/合成等逐帧序列都走它）；[报告]（2026-11-08，
    v1.1 起含精修/序列批处理）把当前会话的结果汇成一份自包含 HTML。

    入口（位置 A = 窗口顶部，用户 2026-09-24 定稿）：点一个 = 参数坞翻到
    那一页（见 _switch_entrance）；出图动作由各页底部的产出按钮负责
    （1D：[重算这张图][出图…]；处理：[存成产物]（合并了原 [批量处理]）；
    对比：[出对比][出热图]；原图：[出图…]）；存图走面板自己的 [保存图片…]
    （[导出图片…] 已于 2026-10-01 删除）。

    类型行拆分（2026-10-07）：「原图」页只剩 2D / 剖面 / 瀑布 三个类型
    按钮；1D / 对比 / 热图各回自己的家（兼容别名：window.view_buttons
    ["1D"] / compare_btn / heat_btn 指向那三颗产出按钮）。
    """
    tb = _GlassToolBar("主工具栏", window)
    tb.setMovable(False)
    window.addToolBar(tb)

    # 五个入口：可勾选（当前页高亮）。[校准] 另有一层含义——进出校准
    # 工作台（开/关校准面板），那条走 toggled → _on_mode（calib.py 的
    # [返回分析模式] 也走同一条路：setChecked(False)）
    window.entrance_buttons = {}
    # 退出校准翻回哪一页：None = 还没选过任何一个入口（开局就是这样，
    # 退出校准就回到"什么都没选"，见 _clear_entrance / _on_mode）
    window._last_entrance = None
    btn_calib = QPushButton("校准")
    btn_calib.setCheckable(True)
    btn_calib.setToolTip(_ENTRANCE_TIPS["校准"][0])
    tb.addWidget(btn_calib)
    window.entrance_buttons["校准"] = btn_calib
    btn_calib.clicked.connect(lambda checked=False: _switch_entrance(window, "校准"))
    # [掩膜] 与 [校准] 并列：都属"一次性设置"，但它开的是中央工作台
    # （不进 entrance_buttons / PARAM_PAGES）。可勾选：点亮 = 掩膜模式，
    # 再点一次 = 退出（参数坞/日志坞恢复原样）。
    window._mask_active = False
    window._mask_prev_entrance = None
    window._mask_dock_saved = None
    btn_mask = QPushButton("掩膜")
    btn_mask.setCheckable(True)
    btn_mask.setToolTip(_MASK_TIP)
    btn_mask.toggled.connect(lambda on: _on_mask_mode(window, on))
    tb.addWidget(btn_mask)
    window.mask_btn = btn_mask
    _toolbar_sep(tb)      # 设置 │ 干活的循环（见 docstring 的分组说明）
    for name in ("原图", "1D", "处理", "对比"):
        btn = QPushButton(name)
        btn.setCheckable(True)
        btn.setToolTip(_ENTRANCE_TIPS[name][0])
        tb.addWidget(btn)
        window.entrance_buttons[name] = btn
        btn.clicked.connect(lambda checked=False, n=name:
                            _switch_entrance(window, n))

    # [物相][精修][序列批处理] 与 [掩膜] 同类：打开中央工作台（不进
    # entrance_buttons / PARAM_PAGES）。可勾选：点亮 = 该模式，再点一次
    # = 退出。顺序按数据流：先认相（物相），再定量精修，最后逐帧批处理
    # （物相工作台的 [送去精修] 就是把 CIF 交给精修）。
    _toolbar_sep(tb)

    window._phase_active = False
    window._phase_prev_entrance = None
    window._phase_dock_saved = None
    btn_phase = QPushButton("物相")
    btn_phase.setCheckable(True)
    btn_phase.setToolTip(_PHASE_TIP)
    btn_phase.toggled.connect(lambda on: _on_phase_mode(window, on))
    tb.addWidget(btn_phase)
    window.phase_btn = btn_phase

    window._refine_active = False
    window._refine_prev_entrance = None
    window._refine_dock_saved = None
    btn_refine = QPushButton("精修")
    btn_refine.setCheckable(True)
    btn_refine.setToolTip(_REFINE_TIP)
    btn_refine.toggled.connect(lambda on: _on_refine_mode(window, on))
    tb.addWidget(btn_refine)
    window.refine_btn = btn_refine

    # 序列批处理与物相/精修分开：它处理的是"一串帧"，不是单张曲线/
    # 单个结构，工具栏上加一条竖线单独成组（用户 2026-12-02）。
    _toolbar_sep(tb)

    window._insitu_active = False
    window._insitu_prev_entrance = None
    window._insitu_dock_saved = None
    btn_insitu = QPushButton("序列批处理")
    btn_insitu.setCheckable(True)
    btn_insitu.setToolTip(_INSITU_TIP)
    btn_insitu.toggled.connect(lambda on: _on_insitu_mode(window, on))
    tb.addWidget(btn_insitu)
    window.insitu_btn = btn_insitu

    # 兼容：旧名字 [校准] 开关（测试与 calib.py 都按 window.calib_btn 找）
    # 文字与提示由 _highlight_entrance 统一换（选中时变「退出校准」）
    window.calib_btn = window.entrance_buttons["校准"]
    window.calib_btn.toggled.connect(
        lambda on: _on_calib_toggled(window, on))

    # [报告]：把当前会话的 1D / 峰表 / 拟合 / W-H / 物相 / 精修 /
    # 序列批处理汇成一份自包含 HTML（2026-11-08；v1.1 加精修/批处理）。
    # 普通动作按钮，不进工作台模式——它只读当前结果，不改变任何面板状态。
    _toolbar_sep(tb)
    window._draw_active = False
    window._draw_prev_entrance = None
    window._draw_dock_saved = None
    btn_draw = QPushButton("画图")
    btn_draw.setObjectName("draw_btn")
    btn_draw.setCheckable(True)
    btn_draw.setToolTip(_DRAW_TIP)
    # 顶部导航栏的 [画图] 不带小铅笔图标（只保留文字）；
    # 面板标题栏/工作台内「跳转画图工作台」的入口仍用统一小铅笔。
    btn_draw.toggled.connect(lambda on: _on_draw_mode(window, on))
    tb.addWidget(btn_draw)
    window.draw_btn = btn_draw
    btn_report = QPushButton("报告")
    btn_report.setObjectName("report_btn")
    btn_report.setToolTip(
        "把当前会话的 1D / 峰表 / 拟合 / W-H / 物相 / 精修 / 序列批处理"
        "汇成一份自包含 HTML（浏览器可打印 PDF）")
    btn_report.clicked.connect(lambda: _open_report(window))
    tb.addWidget(btn_report)
    window.report_btn = btn_report

    _toolbar_sep(tb)

    # 面板开关：[文件][参数][日志] 三个勾选按钮，收起/展开对应坞。
    # 全收起来 = 中央只剩绘图区，看图视野最大。双向同步：按钮点
    # 击 → 坞显隐；坞被标题栏 × 关掉 → 按钮自动弹起（visibilityChanged
    # 信号），下次点按钮还能再展开
    window.panel_toggles = {}   # 登记按钮（测试用）
    # 用户意图（见 _resync_docks）：只在**真点击**时记录；参数的初始状态
    # 是收起（"开界面时右边参数栏是隐藏的"），所以它的默认意图是 False
    window._dock_intent = {"文件": True, "参数": False, "日志": True}
    for name, dock in (("文件", window.file_dock),
                       ("参数", window.param_dock),
                       ("日志", window.log_dock)):
        btn = QPushButton(name)
        btn.setCheckable(True)
        btn.setChecked(window._dock_intent[name])
        tb.addWidget(btn)
        window.panel_toggles[name] = btn
        dock.visibilityChanged.connect(btn.setChecked)
        btn.toggled.connect(dock.setVisible)
        btn.clicked.connect(          # 只认真点击：setChecked 不触发 clicked
            lambda checked=False, n=name:
            window._dock_intent.__setitem__(n, checked))

    # 帮助：**挨着 [日志]，不再只是菜单栏里那一条**（用户 2026-10-07：
    # "把帮助放到日志旁边，不在外面了"）。点开一个小菜单（使用说明 /
    # 关于）。与菜单栏那两个 QAction **同一批对象**——两条入口，一份行为。
    # 菜单栏那条保留：macOS 的「关于」必须住在系统应用菜单里（AboutRole），
    # F1 快捷键也归它管，删了会破坏平台惯例。
    _toolbar_sep(tb)
    # [外观]：主题切换（跟随系统 / 日间 / 夜间，即时生效；2026-12-17）
    btn_appearance = QPushButton("外观")
    btn_appearance.setObjectName("appearance_btn")
    btn_appearance.setToolTip("主题：跟随系统 / 日间 / 夜间（即时生效）")
    btn_appearance.clicked.connect(
        lambda: _open_appearance_dialog(window))
    tb.addWidget(btn_appearance)
    window.appearance_btn = btn_appearance
    # 用 QPushButton（不是 QToolButton）：工具栏里其余按钮都是 QPushButton，
    # 同一个外观（QToolButton 在 macOS 上是无边框的，混在一排里像少了壳）
    btn_help = QPushButton("帮助")
    btn_help.setObjectName("help_btn")
    btn_help.setToolTip("使用说明（F1）、问题反馈与关于本软件")
    help_menu = QMenu(btn_help)
    help_menu.addAction(window.menu_actions["update"])
    help_menu.addSeparator()
    help_menu.addAction(window.menu_actions["manual"])
    help_menu.addAction(window.menu_actions["feedback"])
    help_menu.addAction(window.menu_actions["about"])
    help_menu.addSeparator()
    help_menu.addAction(window.menu_actions["welcome"])
    btn_help.setMenu(help_menu)       # 单击即弹菜单（按钮带一个小三角）
    tb.addWidget(btn_help)
    window.help_btn = btn_help

    # 开局谁都不选（参数坞建好才动得了，所以放在这里）：不点亮任何入口
    # + 收起参数坞。用户 2026-09-25 定：开界面时上面什么都不选、右边
    # 参数栏是隐藏的——"选到谁才放谁的参数"。
    _clear_entrance(window)

def _clear_entrance(window: QMainWindow) -> None:
    """"什么都没选"状态：入口全不点亮 + 收起参数坞。

    两个调用点：开局（_build_toolbar 收尾）与"没选过入口就退出校准"
    （_on_mode(False)）。参数坞的显隐与 [参数] 开关双向同步
    （见 _build_toolbar），所以收坞 = 按钮自动弹起，不用额外接线。
    """
    window._last_entrance = None
    _highlight_entrance(window, None)
    # 收起时停在分析侧的默认页：用户手动点 [参数] 展开时看到的是分析页，
    # 而不是上一次停在的校准页（页号唯一来源就在入口切换这一处）
    window.param_stack.setCurrentIndex(window.PARAM_PAGES["1D"])
    window.param_dock.setVisible(False)
    # 收起是**用户意图**（退出入口）：记进意图表，_resync_docks 才不会
    # 在下一步（最小化恢复）把它顶回来（见 _switch_entrance 的同款记账）
    if hasattr(window, "_dock_intent"):
        window._dock_intent["参数"] = False

def _switch_entrance(window: QMainWindow, name: str) -> None:
    """切到某个入口：参数坞翻页 + 五个按钮高亮。

    [校准] 是入口 + 工作台开关：切进去 = 进校准（开校准面板，见
    _on_mode），切出去 = 退校准（翻回最近用过的分析入口）。其余四个
    是纯翻页——页底部的产出按钮才负责出图。

    点入口先让参数坞露出来：开局它是收起的（_clear_entrance），
    "选到谁才放谁的参数"；[校准] 的拉宽要量坞的宽度，所以必须先可见。

    再点已亮着的 [校准] = 退出（Qt 先弹起勾选，那一刻 toggled 已经把
    _on_mode(False) 跑完了）。这里要**认出来并就此打住**：否则 clicked
    又把勾按回去，退出 + 重进在同一个点击里跑完，看着像"点了没反应"，
    还会把选到一半的选点清空（2026-09-26 用户报"没有退出校准的按钮"，
    实为这个陷阱；面板的关闭即遗忘把选点也带走了）。
    """
    pages = getattr(window, "PARAM_PAGES", {})
    if name not in pages or name not in window.entrance_buttons:
        return
    # 点分析入口 = 离开掩膜/精修/物相/原位；**校准留到后面**再退——
    # 先退校准会走 _clear_entrance，把刚点的入口按钮也熄灭，下一条
    # 判断会误以为用户是在"再点一次退出"。
    _exit_other_workbenches(
        window, "calib" if name == "校准" else None, include_calib=False)
    if name == "校准" and not window.calib_btn.isChecked():
        return                      # 这一次点击是"退出"，已由 toggled 处理
    if name != "校准" and not window.entrance_buttons[name].isChecked():
        # 再点一次已亮着的分析入口 = 退出（用户 2026-10-01：按钮此刻正写着
        # 「退出某某」，按下就该退）。四个分析入口没有"关掉这个功能"一说，
        # 退出即**回到开局那个"什么都没选"**：入口全熄灭 + 收起参数坞
        # （[参数] 按钮随时能再展开）；产物/图一张都不动。
        _clear_entrance(window)
        _log(window, f"{_exit_text(name)}（收起参数面板；[参数] 按钮可以再展开）")
        return
    window.param_dock.setVisible(True)
    # 入口"露坞"也是**用户意图**（选到谁看谁的参数）：记进意图表——不记
    # 的话它一直是开局那个 False，_resync_docks 一跑（用户 2026-10-16：
    # 进全屏）就把坞收回去（当年那条件宽、全屏也算"状态变化"）
    window._dock_intent["参数"] = True
    if name != "校准":
        window._last_entrance = name
    if name == "校准":
        window.calib_btn.setChecked(True)    # 幂等；进入走 toggled
    else:
        if window.calib_btn.isChecked():
            window.calib_btn.setChecked(False)   # → toggled → _on_mode(False)
        window.param_stack.setCurrentIndex(pages[name])
    _highlight_entrance(window, name)

# 入口按钮的**两副面孔**（用户 2026-10-01）：没选中的写入口名，选中的
# 那个改写「退出某某」——文字自己就是"怎么回去"的说明，再点一次就退出
# （见 _switch_entrance 的退出分支）。5707a6f 那版 [校准] 就是这个手感，
# 2026-09-26 改成坞顶常驻的 [返回分析模式] 之后丢了；这次五个入口一起给。
# 表里两句话：没选中时的说明、选中时（"再点一下就退出"）的说明。
_ENTRANCE_TIPS = {
    "校准": ("校准：2D 原始图进校准工作台（束心 / 距离 / 倾斜角）；"
             "1D 文本进 2θ 轴校准（标样 / CIF 内标 / 手动 zero）",
             "退出校准工作台，回到分析模式"),
    "1D": ("1D 参数：积分范围 / 输出点数 / 曲线显示",
           "再点一次退出「1D」页（收起参数面板）"),
    "处理": ("处理参数：裁剪 / 背景扣除 / 平滑（从上到下）；[存成产物] 勾了=批量、没勾=当前这张",
           "再点一次退出「处理」页（收起参数面板）"),
    "对比": ("对比 / 热图参数：归一化 / 配色 / 堆叠 / 热图颜色与范围",
           "再点一次退出「对比」页（收起参数面板）"),
    "原图": ("本页画单文件视图：2D / 剖面 / 瀑布——都直接对原图，不经过 1D 产物",
           "再点一次退出「原图」页（收起参数面板）"),
}

def _exit_text(name: str) -> str:
    """退出态的入口文字：拉丁名两侧留空格（"退出 1D"），中文名不加（"退出校准"）。"""
    return f"退出 {name}" if name.isascii() else f"退出{name}"

def _highlight_entrance(window: QMainWindow, name: str) -> None:
    """入口高亮：只有当前那一个勾着，且它的按钮写「退出某某」。

    name=None = 谁都不勾（"什么都没选"的开局态，按钮文字复位成入口名）。
    文字与提示都在这一处换：进/退/换页、开局清空，全走这里，不会各写各的。
    """
    for key, btn in getattr(window, "entrance_buttons", {}).items():
        active = key == name
        btn.setChecked(active)
        btn.setText(_exit_text(key) if active else key)
        off_tip, on_tip = _ENTRANCE_TIPS.get(
            key, (key, f"再点一次{_exit_text(key)}"))
        btn.setToolTip(on_tip if active else off_tip)


# 2026-12-27 用户拍板「参数栏通用跟随」（方案 A）：把图面板视图名映射到
# 参数坞页名。点中 / 打开哪类图，参数栏自动翻到那类图的页；顶部手动点
# 入口仍可临时切页，再点图又回来。取消聚焦行的「跟随当前图」可固定当前页。
_VIEW_PARAM_PAGE = {
    "1D": "1D",
    "2D": "原图",
    "剖面": "原图",
    "瀑布": "原图",
    "对比": "对比",
    "热图": "对比",
}


def _in_other_workbench(window: QMainWindow) -> bool:
    """校准/掩膜/精修/物相/序列批处理/画图工作台开着时，参数页由工作台管。"""
    if any(getattr(window, flag, False) for flag in (
            "_mask_active", "_phase_active", "_refine_active",
            "_insitu_active", "_draw_active")):
        return True
    calib = getattr(window, "calib_btn", None)
    return bool(calib is not None and calib.isChecked())


def _sync_param_page_to_focus(window: QMainWindow) -> None:
    """按当前编辑对象（focus_panel）自动切参数栏页（方案 A）。

    - 1D 面板 → 「1D」页；2D / 剖面 / 瀑布 → 「原图」页；
      对比 / 热图 → 「对比」页（热图参数与对比同页）。
    - 聚焦行的「跟随当前图」取消勾选时不动当前页。
    - 工作台模式（校准 / 掩膜 / 精修 / 物相 / 序列批处理 / 画图）下
      不抢页（各工作台自己的参数页由它们自己管）。
    - 参数坞露着、或顶部已有入口高亮 → 同步高亮页签；否则只悄悄改
      param_stack 的页号（开局参数坞是收起的，不主动露出也不点亮入口）。
    """
    chk = getattr(window, "follow_figure_chk", None)
    if chk is not None and not chk.isChecked():
        return
    if _in_other_workbench(window):
        return
    key = getattr(window, "focus_panel", None)
    if not key or key not in getattr(window, "plot_docks", {}):
        return
    view = str(key).split("|", 1)[0]
    name = _VIEW_PARAM_PAGE.get(view)
    pages = getattr(window, "PARAM_PAGES", {})
    if name is None or name not in pages or name not in getattr(
            window, "entrance_buttons", {}):
        return
    stack = getattr(window, "param_stack", None)
    if stack is None:
        return
    page = pages[name]
    if stack.currentIndex() != page:
        stack.setCurrentIndex(page)
    dock = getattr(window, "param_dock", None)
    dock_visible = dock is not None and dock.isVisible()
    any_checked = any(b.isChecked() for b in window.entrance_buttons.values())
    if dock_visible or any_checked:
        window._last_entrance = name
        _highlight_entrance(window, name)

def _calib_target_is_1d(window: QMainWindow) -> bool:
    """[校准] 该进 1D 2θ 校准还是 2D 校准工作台。

    焦点在 1D 面板上时看它的来源：外部 1D / 1D 产物 / 处理产物 → 1D；
    由 2D 原始图积分来的 1D 面板仍走 2D 校准。焦点不是 1D 时，只有
    勾选的全是现成 1D 曲线才走 1D；混选/原始图优先 2D。
    """
    key = getattr(window, "focus_panel", None)
    if key and str(key).startswith("1D|"):
        dock = (getattr(window, "plot_docks", {}) or {}).get(key)
        if dock is not None:
            src = getattr(dock, "panel_source", None)
            if src is not None and getattr(src, "kind", None) in (
                    gui_sources.CURVE, gui_sources.ONED, gui_sources.BG):
                return True
            suffix = Path(getattr(dock, "panel_file", "") or "").suffix.lower()
            if suffix in CURVE_EXTS:
                return True
            return False
    if key:
        return False
    checked = gui_sources.checked_sources(window)
    if not checked:
        return False
    kinds = {s.kind for s in checked}
    return bool(kinds & {gui_sources.CURVE, gui_sources.ONED,
                         gui_sources.BG}) \
        and not bool(kinds & {gui_sources.RAW, gui_sources.MASKED2D})


def _calib_has_target(window: QMainWindow) -> bool:
    """是否有可校准的数据：文件栏勾选，或当前焦点是一张 2D/1D 图。"""
    if gui_sources.checked_sources(window):
        return True
    key = getattr(window, "focus_panel", None)
    if not key:
        return False
    dock = (getattr(window, "plot_docks", {}) or {}).get(key)
    if dock is None:
        return False
    src = getattr(dock, "panel_source", None)
    if src is not None and getattr(src, "kind", None) in (
            gui_sources.RAW, gui_sources.MASKED2D, gui_sources.CURVE,
            gui_sources.ONED, gui_sources.BG):
        return True
    suffix = Path(getattr(dock, "panel_file", "") or "").suffix.lower()
    return suffix in SUPPORTED_EXTS or suffix in CURVE_EXTS


def _calib_prompt_no_file(window: QMainWindow) -> None:
    """没选文件时只提示，不进校准页/不露参数栏。"""
    window.calib_btn.blockSignals(True)
    window.calib_btn.setChecked(False)
    window.calib_btn.blockSignals(False)
    QMessageBox.information(
        window, "先选择校准文件",
        "还没有选择校准文件。\n\n"
        "• 2D 原始图：先在文件栏勾选（或双击打开）一张标样图，"
        "再点 [校准]。\n"
        "• 普通 1D：先导入/选中一条 1D 曲线，再点 [校准] 进入 2θ 轴校准。")
    _log(window, "未选择校准文件：先勾选/打开一张 2D 标样图或 1D 曲线")


def _on_calib_toggled(window: QMainWindow, on: bool) -> None:
    """[校准] 按钮的唯一入口：1D 数据开 2θ 校准对话框，2D 进工作台。"""
    if on and not _calib_has_target(window):
        _calib_prompt_no_file(window)
        return
    if on and _calib_target_is_1d(window):
        # 这个按钮是 checkable 的；1D 对话框不是"校准模式"，不能保持点亮。
        window.calib_btn.blockSignals(True)
        window.calib_btn.setChecked(False)
        window.calib_btn.blockSignals(False)
        from xrd_toolkit.gui.calib_1d import open_calib_1d_dialog
        open_calib_1d_dialog(window)
        _log(window, "进入 1D 2θ 校准（标样）")
        return
    _on_mode(window, on)


def _on_mode(window: QMainWindow, calibrating: bool) -> None:
    """模式开关：勾选 = 校准工作台，弹起 = 分析工作台。

    进入：参数坞翻到校准页（页 0 的分析参数原样保留），勾选的第一个
    文件开校准面板；没勾文件只记日志提示（不崩）。退出：翻回分析页
    + 关校准面板（校准状态清零，关闭即遗忘）。

    2026-09-24 起入口是**五个页签式按钮**（[校准][1D][处理]
    [对比][原图]，见 _build_toolbar / _switch_entrance）。退出校准有
    三条路，都汇到这里的 setChecked(False)：再点一次已亮着的 [校准]
    （见 _switch_entrance 的早退）、点别的入口、按坞顶常驻的
    [返回分析模式]。按钮文字由 _highlight_entrance 统一换（选中时写
    「退出校准」——用户 2026-10-01 要的"两副面孔"，五个入口一致）。
    """
    if calibrating:
        _exit_other_workbenches(window, "calib")   # 校准与四个工作台互斥
        window.mode_label.setText("校准模式")
        _log(window, "进入校准模式")
        window.param_stack.setCurrentIndex(window.PARAM_PAGES["校准"])
        _enter_calib(window)
    else:
        window.mode_label.setText("分析模式")
        # 翻回最近用过的分析入口；一个都没选过（开局直接进校准、
        # 或点了坞顶的 [返回分析模式]）→ 回到"什么都没选"：
        # 入口不点亮、参数坞收起（用户 2026-09-25 定）
        last = getattr(window, "_last_entrance", None)
        # 页号总归要翻回分析侧的默认页（坞是收起的，看不见；但用户手动
        # 点 [参数] 展开时该看到分析页，而不是停留在校准页）
        window.param_stack.setCurrentIndex(
            window.PARAM_PAGES.get(last, window.PARAM_PAGES["1D"]))
        _exit_calib(window)     # 先还原坞宽（收起后量不到）
        if last is None:
            _clear_entrance(window)
        else:
            # 高亮跟着回来：再点一次已亮着的 [校准] 退出时，走的是这条路
            # （没有别的入口在替它高亮——以前靠 _switch_entrance 补，
            # 现在那条路在校准分支上直接返回了）
            _highlight_entrance(window, last)
        _log(window, "回到分析模式")

# ══ 保存：勾选已输出的图 → 选分辨率/格式 → 逐个选文件名存图 ══

def _confirm_close(window: QMainWindow, n_unsaved: int) -> str:
    """关窗时询问未保存的图怎么处理；返回 "save" / "discard" / "cancel"。

    窗口从未显示过（测试等非交互场景）不弹框，直接按"不保存"关，
    免得模态对话框把测试挂死；真实使用中窗口显示过，正常弹框。
    """
    if not window.isVisible():
        return "discard"
    ans = QMessageBox.question(
        window, "关闭 XRD Toolkit",
        f"有 {n_unsaved} 张图尚未保存，是否先保存再关闭？",
        QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
        QMessageBox.Save)
    return {QMessageBox.Save: "save", QMessageBox.Discard: "discard"}.get(
        ans, "cancel")


def _running_tasks(window) -> list:
    """当前真正正在跑的后台任务；排队中的 discard 会立刻返回，不弹框。"""
    return [task for task in getattr(window, "_tasks", [])
            if getattr(task, "is_running", lambda: False)()]


def _confirm_busy_close(window, n_tasks: int) -> str:
    """关窗时还有后台计算：返回 "wait" / "abandon" / "cancel"。

    旧行为是无条件 `discard()` 等任务跑完——精修一旦陷入长时间
    数值 Jacobian，窗口就再也关不掉（2026-12-02 实测卡死 3 分钟以上）。
    这里把选择权交给用户：
      - 继续等：保留旧行为，等它跑完再安全销毁；
      - 放弃并退出：丢弃回调，直接结束进程（未保存的计算结果会丢）；
      - 取消关窗：留在程序里。
    非交互（窗口没显示，测试/脚本）保留旧的等待语义，不弹模态框。
    """
    if not window.isVisible():
        return "wait"
    # 离屏测试/脚本：没有用户能点按钮，弹模态框会把整个测试挂死；
    # 保留旧的等待语义，由测试自己保证任务会结束。
    if QApplication.platformName() == "offscreen":
        return "wait"
    box = QMessageBox(window)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle("后台计算还在运行")
    box.setText(f"还有 {n_tasks} 个后台任务在跑（精修/积分等）。")
    box.setInformativeText(
        "继续等：等它算完再退出（可能很久）。\n"
        "放弃并退出：立刻结束程序，本轮计算结果会丢失。")
    wait_btn = box.addButton("继续等", QMessageBox.AcceptRole)
    abandon_btn = box.addButton("放弃并退出", QMessageBox.DestructiveRole)
    cancel_btn = box.addButton("取消关窗", QMessageBox.RejectRole)
    box.setDefaultButton(wait_btn)
    box.exec()
    clicked = box.clickedButton()
    if clicked is abandon_btn:
        return "abandon"
    if clicked is cancel_btn:
        return "cancel"
    return "wait"

# ══ 主窗口组装 ════════════════════════════════════════════
def create_window() -> QMainWindow:
    """组装主框架：文件坞 + 参数坞 + 日志坞 + 工具栏 + 中央面板区。"""
    # 先按已保存的背景照片派生主题令牌，后续控件构造直接拿到协调配色
    from xrd_toolkit.gui import backdrop as gui_backdrop
    try:
        gui_backdrop.sync_photo_tokens()
    except Exception:                                  # noqa: BLE001
        pass
    window = _MainWindow()
    # 只有真正的 main() 入口才写 session；测试/脚本 create_window 不碰
    # 用户文件（2026-12-02 工作区续接）。
    window._session_enabled = False
    window.setWindowTitle("XRD Toolkit")
    # 窗口化初始尺寸：按屏幕可用区留边（离屏测试保持旧 1200×800）；
    # 有保存的窗口几何且与当前屏幕有交集时恢复上次位置/大小。
    from xrd_toolkit.gui import ui_state
    window._welcome_dismissed = bool(
        ui_state.window_state().get("welcome_hidden", False))
    ui_state.restore_initial_geometry(window)
    # 关窗即销毁 C++ 对象：窗口自己的 dict 里挂满了捕获自己的闭包
    # （点选/作图/保存等回调），Python 引用计数环永远归不了零；而
    # shiboken 的 C++→Python 绑定映射在 C++ 对象存活期间持有包装
    # 器，gc 视之为可达也收不掉（探针实证：裸窗口能回收、带闭包环
    # 的窗口不能）。close 时先销毁 C++ 对象 → 绑定映射解除 → 闭包
    # 环变成无根环，gc 即可收走。取消/保存失败走 event.ignore()，
    # 窗口留在程序里不受影响。
    window.setAttribute(Qt.WA_DeleteOnClose)
    # 拖文件进窗口任意位置 = 加进文件列表；拖文件夹 = 扫描加入
    # （拖放事件冒泡到顶层窗口）
    window.drop_callback = lambda paths: add_files(window, paths)
    window.drop_folder = lambda folder: _scan_folder(window, folder)

    window._status_timer = None   # _log 里的状态栏恢复计时器（懒创建）
    window.log = lambda text: _log(window, text)
    window.add_files = lambda paths, **kw: add_files(window, paths, **kw)
    # 布局/同步旗标（各自用途见 _on_canvas_resized / _tile_panels /
    # _draw_1d / _on_limits_changed 的注释）
    window._layouting = False          # 程序自己在平铺/布局（不算用户拖动）
    window._setting_limits = False     # 程序自己在画图设范围（不算用户改动）
    window._hover_panel_key = None     # 鼠标最后停留过的面板（Home 键认它）

    # Home 键 = 复位"你正在看的那张图"（回到生成它时的视图，见
    # plot_panels._home_key_reset）。三条设计要点：
    #   ① 绑在**窗口**上、作用域 WindowShortcut——不然鼠标停在文件列表
    #      上时按 Home 会被 Qt 的树控件吃掉（树的 Home = 跳到第一行），
    #      那正是用户抱怨的"乱跳"；
    #   ② 焦点在输入框里时 Home 到不了这里：QLineEdit/QAbstractSpinBox
    #      会把 Home 认成"光标到行首"，所以在数值框里打字不会被打断；
    #   ③ 只动视图、不动任何设置（见 _SlimToolbar._reset_view）。
    home_sc = QShortcut(QKeySequence(Qt.Key_Home), window)
    home_sc.setContext(Qt.WindowShortcut)
    home_sc.activated.connect(lambda: _home_key_reset(window))
    window.home_shortcut = home_sc   # 挂住引用，别被回收

    # 后台任务簿：进行中的积分任务挂在这里防垃圾回收（结束回调里
    # 移除）；关窗口时逐一 discard（等待后台函数返回，防线程悬空）
    window._tasks = []
    # 每面板的最新任务：同面板连点两次时，先开的晚到会被丢弃
    window._latest_task = {}
    # 自动对比度的图像缓存（路径 → 图像数组，上限 3 张）：同一文件
    # 反复点焦点不重复解码大 tif
    window._image_cache = {}
    # 焦点面板：参数面板"编辑对象"指向的图面板（点图/计算完成时更新）
    window.focus_panel = None
    # 掩膜工作台内容与中央子窗口（2026-10-30 起不再是独立窗口）：
    # 子窗口关闭只隐藏，内容不销毁，下次点 [掩膜] 原样继续。掩膜本身是
    # 掩膜后的 2D 产物（services/masked2d），不是窗口级开关。
    window.mask_editor = None
    window.mask_dock = None
    # 精修 / 物相工作台内容与中央子窗口（2026-10-30）：与掩膜同一套
    # 生命周期，子窗口关闭只隐藏，选中的曲线/CIF/上一次结果不销毁。
    window.refine_editor = None
    window.refine_dock = None
    window.phase_editor = None
    window.phase_dock = None
    window.insitu_editor = None
    window.insitu_dock = None
    window.draw_editor = None
    window.draw_dock = None
    window._draw_pending_key = None
    # LaB₆ 仪器基线（2026-11-05 起落盘，2026-12-07 起多份命名基线）：
    # 精修工作台保存时写 JSON，启动时读回当前选中的那一份。W-H 页和
    # 精修工作台都读这份窗口属性；文件不存在/损坏时返回 None，按
    # "还没存过基线"处理。
    window.instrument_baseline = load_baseline()
    window.instrument_baseline_name = active_baseline_name()

    # 背景扣除的窗级数据（不是快照参数，所以不随面板走、免疫面板
    # 弹出/收回——panels.py 的 _PANEL_ATTRS 白名单只搬少量 dock 属性）：
    # bg_anchors = {文件路径: [(2θ, 强度), ...]}，锚点按文件各记各的；
    # bg_blank = 空扫曲线 {"path", "tth", "intensity"}，整批实验共用一条
    window.bg_anchors = {}
    window.bg_blank = None
    # 裁剪清单（窗口级，不是快照参数：快照只认控件值，列表放不进控件）——
    # 编辑它的是「处理」页的 [添加]/[清空]，实时重画时再拷进各面板快照
    window.cut_list = []
    # 锚点计数标签的刷新入口（plot_views 里点选锚点后回调，避免
    # plot_views 反向 import app）
    window._bg_count_refresh = _update_bg_count
    # 背景扣除专用行的显隐同步入口（panel_state 回放面板快照后回调，
    # 同样避免反向 import）
    window._bg_rows_sync = _sync_bg_rows
    # 「处理设置」小节的显示刷新入口：_refresh_proc 记完"本图上次处理"之后回调
    window._proc_recipe_rows_sync = lambda: _sync_proc_recipe_rows(window)
    # 文件栏"正在打开"记号的刷新入口（面板开/关时回调，用户 2026-09-28 第 5 条）
    window.mark_open_rows = lambda: refresh_open_marks(window)
    # 焦点切换入口：当前编辑对象那块面板的标题栏深一档（plot_panels
    # 的 _sync_bar_active；panel_state 只负责回调，不反向 import）
    window._on_focus_changed = (
        lambda prev, cur: (_sync_bar_active(window, prev, cur),
                           _sync_data_row(window),
                           _sync_param_page_to_focus(window)))

    _build_center(window)
    # 点任何面板窗口内任何位置都选中该面板（应用级过滤器，原因见
    # _PanelClickTracker）。每个窗口装一个；窗口销毁时过滤器随父
    # 对象销毁，Qt 自动把它从应用事件分发里摘掉
    QApplication.instance().installEventFilter(_PanelClickTracker(window))
    window.file_dock = _build_file_dock(window)
    # 产物分组刷新入口（文件栏里的"阶段文件夹"）：批量处理 / 1D 批量
    # 算完 / 清空缓存之后要重建。挂成窗口回调而不是让 plot_views 反向
    # import 文件坞（同 _bg_count_refresh 的老规矩）
    window.refresh_groups = lambda: refresh_product_groups(window)
    # 单张 1D 算完的即时刷新（plot_views._on_integration_done）：产物照常
    # 列出，但**不**触发"新产物 = 勾选清零"——那条规矩是给"一批活干完"
    # （批量出图/批量处理）定的；单张看一眼就把勾选清掉，用户连"再点一次
    # [1D] 看缓存"都做不了（2026-10-05 实测撞上，见 plot_views 那处注释）
    window.refresh_groups_quiet = (
        lambda: refresh_product_groups(window, quiet=True))
    # 文件栏按需开图（双击条目 / 右键 [打开 1D 图] / [打开整组]）：
    # 勾选超过上限的那批只算不画，看哪张点哪张。挂回调而不是让
    # file_dock 反向 import plot_views（同 refresh_groups 的老规矩）
    window.open_view_source = (
        lambda source, name="1D": _open_source_view(window, name, source))
    window.open_view_group = (
        lambda sources, name="1D": _open_source_group(window, name, sources))
    # 2026-12-21 C 方案：不再有项目配置中间层/场景界面；启动几何由
    # STARTUP_GEOMETRY（默认实验室 1D Cu Kα）决定，隐藏的默认参数按
    # 几何类型自动判断。
    window.open_entry_in_workbench = (
        lambda item: _open_entry_in_workbench(window, item))
    window.open_draw_workbench = (
        lambda select_key=None: _open_draw_workbench(window, select_key))
    window.exit_draw_workbench = lambda: _exit_draw_mode(window)
    window.ensure_draw_editor = (
        lambda: _open_draw_workbench_dock(window).widget())
    window.param_dock = _build_param_dock(window)
    # 通用跟随（2026-12-27）：参数页跟着焦点图走；取消/勾选「跟随当前图」
    # 立即生效；手动展开参数坞时也对齐当前图的页与入口高亮。
    window.sync_param_page_to_focus = (
        lambda: _sync_param_page_to_focus(window))
    if getattr(window, "follow_figure_chk", None) is not None:
        window.follow_figure_chk.toggled.connect(
            lambda on: _sync_param_page_to_focus(window) if on else None)
    window.log_dock = _build_log_dock(window)
    # 日志"两边缩"（用户 2026-10-07）：两个底角归左右区 → 文件栏/参数栏
    # 各贯通到底拿到全高，日志只占底部中间那一段（"夹在他俩中间"）；
    # 只开日志、或只开一边时，角落归属自动失效，日志随之铺满/半铺。
    # 默认（不设）两个底角归底部区，日志横贯整宽——就是改之前的样子。
    window.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
    window.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)
    # 2026-12-19：文件/参数/日志换成统一轻风格标题栏（浮动/关闭小图标钮）
    install_dock_titlebars(window)
    _build_status(window)
    _build_menu(window)
    _build_toolbar(window)
    # 用户手动点顶部 [参数] 展开坞时，也对齐当前焦点图对应的页
    # （只认真点击 clicked，不挂 visibilityChanged——入口按钮自己会切页，
    # 免得 [入口] 与 [参数] 两个开关打架抢 _last_entrance）。
    if "参数" in getattr(window, "panel_toggles", {}):
        window.panel_toggles["参数"].clicked.connect(
            lambda checked=False: (_sync_param_page_to_focus(window)
                                   if checked else None))
    _set_app_icon(window)
    # 用户背景照片 / 内置渐变风格（2026-12-18）：全窗毛玻璃背景
    from xrd_toolkit.gui import backdrop as gui_backdrop
    window._photo_backdrop = gui_backdrop.attach_backdrop(window)
    cb = getattr(window, "_sync_bottom_strip_cb", None)
    if callable(cb):
        cb()
    # 2026-12-18：用户澄清重点是文件/参数/日志三栏外轮廓——侧栏用加重
    # 版双层玻璃边（emphasis=True）；日志坞只画上下边，左右由侧栏的
    # 右边/左边作为单条接缝线。
    # 2026-12-31：中央画图区不再单独挂圆角描边——有壁纸时它与整窗
    # 柔焦壁纸连续，框线会像把壁纸割开；图面板/工作台本身就是纸面卡片。
    install_card_rim(window._bottom_strip, radius=8.0,
                     emphasis=False)
    install_card_rim(window.file_dock, radii=(0.0, 8.0, 0.0, 0.0),
                     emphasis=True)
    install_card_rim(window.param_dock, radii=(8.0, 0.0, 0.0, 0.0),
                     emphasis=True)
    install_card_rim(window.log_dock, radii=(0.0, 0.0, 0.0, 0.0),
                     sides=("top", "bottom"), emphasis=True)
    # 欢迎页的 [打开数据…] / [查看上手说明] 复用现有入口（文件栏打开动作 /
    # [帮助 → 使用说明]），不另造文件选择流程。
    card = getattr(window, "welcome_card", None)
    if card is not None:
        open_btn = getattr(card, "open_button", None)
        if open_btn is not None and getattr(
                window, "open_files_action", None) is not None:
            open_btn.clicked.connect(
                lambda: window.open_files_action.trigger())
        guide_btn = getattr(card, "guide_button", None)
        if guide_btn is not None:
            guide_btn.clicked.connect(
                lambda: window.menu_actions["manual"].trigger())

    # 点选文件 → 只登记当前文件（此时各坞已就绪，可安全接信号）
    window.file_list.currentItemChanged.connect(
        lambda cur, prev: _on_file_selected(window, cur, prev))

    # 关窗口：有未保存的图先询问（保存 / 不保存 / 取消），再等后台
    # 任务收尾——直接销毁运行中的线程 Qt 会 abort
    def on_close(event):
        window._closing = True
        unsaved = [d for d in window.plot_docks.values()
                   if getattr(_content(d), "figure", None) is not None
                   and not getattr(d, "figure_saved", False)]
        if unsaved:
            choice = _confirm_close(window, len(unsaved))
            if choice == "cancel":
                window._closing = False
                event.ignore()   # 取消 → 留在程序里
                return
            if choice == "save" and not _save_figures(window):
                window._closing = False
                event.ignore()   # 保存流程被取消 → 留在程序里
                return
        if getattr(window, "_session_enabled", False):
            try:
                from xrd_toolkit.gui.session import save_session
                save_session(window)
            except Exception as err:             # noqa: BLE001
                _log(window, f"保存上次任务失败：{err}")
            try:
                from xrd_toolkit.gui import ui_defaults, ui_state
                ui_defaults.save_current_scene(window)
                ui_state.save_window_state(window)
            except Exception as err:             # noqa: BLE001
                _log(window, f"保存窗口状态失败：{err}")
        busy = _running_tasks(window)
        if busy:
            choice = _confirm_busy_close(window, len(busy))
            if choice == "cancel":
                window._closing = False
                event.ignore()
                return
            if choice == "abandon":
                # 计算线程无法安全强杀（Qt 不允许销毁运行中的 QThread）；
                # 清回调后直接结束进程，避免 Python/Qt 在退出阶段等线程。
                for task in list(window._tasks):
                    task.abandon()
                event.accept()
                os._exit(0)
        for task in window._tasks:
            task.discard()
        # 弹出的顶层窗口不随主窗口关，逐一关掉（close → 遗忘登记；
        # 遍历拷贝：close 会把面板从 plot_docks 里摘掉）
        for d in list(window.plot_docks.values()):
            if isinstance(d, _FloatedWindow):
                d.close()
        event.accept()

    window.closeEvent = on_close

    # 初始尺寸：文件列与参数列默认**同宽**（取两者最小宽度的较大者），
    # 左右对称、都刚好放下内容；需要时用户自己拖宽。日志高 140。
    dock_w = max(window.file_dock.minimumSizeHint().width(),
                 window.param_dock.minimumSizeHint().width())
    window.resizeDocks([window.file_dock, window.param_dock],
                       [dock_w, dock_w], Qt.Horizontal)
    window.resizeDocks([window.log_dock], [140], Qt.Vertical)
    # 有保存的坞尺寸（ui_state.json）时覆盖默认同宽；参数坞初始隐藏，
    # 宽度要等它第一次显示时再套（隐藏时 resizeDocks 不生效）
    ui_state.apply_saved_dock_sizes(window)
    window.param_dock.visibilityChanged.connect(
        lambda _visible: ui_state.apply_pending_dock_widths(window))

    # 启动即应用默认几何条目（STARTUP_GEOMETRY，默认实验室 1D Cu Kα）：
    # 参数坞初值来自注册表；set_geometry 会按几何类型套用默认参数。
    startup_key = (STARTUP_GEOMETRY if STARTUP_GEOMETRY in CONFIGS
                   else DEFAULT_CONFIG)
    set_geometry(window, startup_key)
    try:
        from xrd_toolkit.gui import ui_defaults
        from xrd_toolkit.presets import scene_of
        if getattr(window, "_ui_scene", None) is None:
            ui_defaults.apply_scene_defaults(window, scene_of(startup_key))
    except Exception as err:                     # noqa: BLE001
        _log(window, f"默认参数应用失败：{err}")
    # 出图按钮上的"勾选 N 个"与原图页那句构成说明：开局填一次（此时一条
    # 都没勾），之后每次勾选变化由 _sync_select_label 刷新。放在最后：
    # 按钮与那句说明都归参数坞，要等它建好
    _sync_select_label(window)

    # 卡死现场记录（用户 2026-10-01 报"出图按钮卡死"、本地复现不出来）：
    # 界面线程停摆超过阈值就把所有线程的栈写进 outputs/hang-*.txt。只记录、
    # 不干预——现场越干净越好（见 watchdog 模块说明）
    watchdog.start(window)

    window.log("程序已就绪")
    return window

def _install_chinese_translations(app: QApplication) -> None:
    """装入 Qt 内置中文翻译（docs/UI_COPY.zh-CN.md §4.5）。

    标准按钮（确定/取消/是/否）与标准对话框由 Qt 自己画，不装翻译就是
    英文。qtbase_zh_CN.qm 随 PySide6 发行；找不到就静默跳过（翻译文件
    缺了不该让程序起不来）。translator 必须挂在 app 上活到进程结束。
    """
    translator = QTranslator(app)
    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load("qtbase_zh_CN", path):
        app.installTranslator(translator)

def main() -> int:
    """程序入口：创建 QApplication → 建窗口 → 进入事件循环。

    事件循环（app.exec()）是 GUI 程序的"心跳"：程序停在这里，
    不断接收鼠标/键盘/重绘事件并分发出去，直到窗口被关闭。
    """
    app = QApplication(sys.argv)
    apply_app_theme(app)
    _install_chinese_translations(app)
    window = create_window()
    window._session_enabled = True
    window.show()
    try:
        from xrd_toolkit.gui.session import offer_resume
        offer_resume(window)
    except Exception as err:                       # noqa: BLE001
        _log(window, f"续接上次任务失败：{err}")
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())
