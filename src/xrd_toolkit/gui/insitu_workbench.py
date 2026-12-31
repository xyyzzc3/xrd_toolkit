"""序列批处理中央工作台（2026-10-30；2026-11-18 统一为通用页面）。

打开方式：工具栏 [序列批处理]。与 [掩膜]、[精修]、[物相] 同一套中央 MDI
子窗口：进入时收起参数坞和日志坞，退出只隐藏，选中的目录/参数/结果
都留着。

一个页面、一份通用流程（引擎：`simulation.insitu_generic`）：

    选帧目录与掩膜 → 相表（默认空；[加 CIF…] 或顶部「批处理设置」下拉）
    → [开始]：后台准备（读相表 + 定仪器，数秒）
    → 逐帧精修：读图 → 积分 → 全谱拟合 → 结果进表
    → 右侧五个视图：趋势 / 汇总 / 单帧拟合 / 峰窗跟踪 / 结构
    → 结束写 CSV 与 fit_summary.txt

「批处理设置」下拉只替换相表/策略/视图/仪器来源（通用（默认）/ LMFP 三相 /
载入的设置 .json），不再另开界面。批处理设置文件格式见
`simulation.phase_set`（v2 多记 instrument 与 table_columns）。

分数显示：f_<相> = A_相 / ΣA_样品相，是**相对散射强度分数**；表里
另有 `wt <相>%`（Rietveld 重量分数，只对晶态相；参考相单列、不进
样品分母）。单帧拟合双击表格行；[保存当前图…] 按脚本同尺寸重画。
"""
import csv
import math
import time
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMenu,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget)

from xrd_toolkit import paths
from xrd_toolkit.config import get_config
from xrd_toolkit.gui import dialog_style
from xrd_toolkit.gui.files.model import IMAGE_FILTER
from xrd_toolkit.gui.figure_appearance import (
    apply_figure_appearance, edit_figure_appearance)
from xrd_toolkit.gui.figure_zoom import (
    FigureZoomController, attach_canvas_nav)
from xrd_toolkit.gui.insitu_phase_table import (
    InsituPhaseTable, ROLE_REFERENCE, ROLE_SAMPLE)
from xrd_toolkit.gui.panel_state import _log
from xrd_toolkit.gui.panel_widgets import FlowLayout, _ElideLabel
from xrd_toolkit.gui.plot_export import save_figure_with_options
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.spin_widgets import DefaultIntSpinBox
from xrd_toolkit.gui.polish import GlassSplitter
from xrd_toolkit.gui.theme import section_header, set_role
from xrd_toolkit.gui.tasks import BackgroundTask, user_error_text

# 结果表列（2026-11-18 起跟随方案）：引擎列名 → 表头；方案里只记列名，
# 没登记的按规则展开（wt_x → "wt x%"，rich_a → "rich a" …）。
_COLUMN_LABELS = {
    "frame": "帧", "file": "文件", "status": "状态", "rwp": "Rwp %",
    "rp": "Rp %", "usable": "可用",
    "qc_flag": "体检", "qc_total": "总计数", "qc_max": "最大",
    "qc_sat_frac": "饱和比例", "qc_zero_frac": "零值比例",
    "qc_masked_frac": "掩膜比例",
    "f_rich": "f_rich", "wt_rich": "wt rich%", "wt_poor": "wt poor%",
    "rich_a": "rich a", "rich_c": "rich c",
    "poor_a": "poor a", "poor_c": "poor c",
    "t_fit_s": "拟合 s", "t_total_s": "总 s",
}


def _column_label(key):
    key = str(key)
    if key in _COLUMN_LABELS:
        return _COLUMN_LABELS[key]
    if key.startswith("f_") and key.endswith("_esd"):
        return f"{key[:-4]} esd"
    if key.startswith("wt_"):
        return f"wt {key[3:]}%"
    if "_" in key:
        return key.replace("_", " ")
    return key


_QC_FLAG_TEXT = {"ok": "正常", "saturated": "饱和",
                 "no_beam": "无束流", "mostly_zero": "多零值"}

# 表里给人看的状态（CSV/摘要仍写原始英文，脚本与旧数据照旧）
_STATUS_TEXT = {
    "ok": "正常",
    "ok_soft": "软收敛",
    "cell_jump": "晶胞跳变",
    "no_phase_signal": "无相信号",
}


def _status_text(status) -> str:
    s = str(status or "")
    if s in _STATUS_TEXT:
        return _STATUS_TEXT[s]
    if s.startswith("high_rwp"):
        inner = s[s.find("(") + 1:s.rfind(")")] if "(" in s else ""
        return f"Rwp 偏高（{inner}）" if inner else "Rwp 偏高"
    if s.startswith("error"):
        parts = s.split(":", 2)
        kind = parts[1].strip() if len(parts) > 1 and parts[1].strip() else ""
        return f"失败：{kind}" if kind else "失败"
    return s


def _usable_text(value) -> str:
    if isinstance(value, str):
        return "是" if value.strip().lower() in ("true", "1", "yes") else "否"
    try:
        return "是" if float(value) else "否"
    except (TypeError, ValueError):
        return "—"


def _cell_text(key, value):
    """结果表单元格格式（沿用原来按列的小数位）。"""
    if key == "status":
        return _status_text(value)
    if key == "usable":
        return _usable_text(value)
    if key == "qc_flag":
        return _QC_FLAG_TEXT.get(str(value), str(value))
    if isinstance(value, str):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number != number:
        return "—"
    if key == "frame":
        return str(int(number))
    if key in ("rwp", "rp"):
        return f"{number:.2f}"
    if key.startswith("f_") or key.endswith("_esd"):
        return f"{number:.3f}"
    if key.startswith("wt_"):
        return f"{number:.2f}"
    if key.startswith("t_"):
        return f"{number:.1f}"
    return f"{number:.4f}"


def _fmt(value, digits=3):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    return f"{value:.{digits}f}" if np.isfinite(value) else "—"


def _dual_start_note(row):
    """双起点溯源提示（2026-11-27）：悬停 Rwp 看两个起点各是多少。"""
    start = str(row.get("start_used") or "").strip()
    if not start:
        return ""
    try:
        dual = int(row.get("dual_start", 0) or 0)
    except (TypeError, ValueError):
        dual = 0
    if not dual:
        return ""
    seed = row.get("rwp_seed")
    cif = row.get("rwp_cif")
    try:
        seed_v = float(seed)
        cif_v = float(cif)
    except (TypeError, ValueError):
        return f"采用 {start} 起点"
    if not (math.isfinite(seed_v) and math.isfinite(cif_v)):
        return f"采用 {start} 起点"
    return (f"种子起点 Rwp {seed_v:.3f}% → CIF 起点 {cif_v:.3f}%；"
            f"采用 {start.upper()}")


def _start_suffix(row):
    """状态行尾巴：CIF 起点胜出时提醒一句（不占表格列）。"""
    return "  （CIF 起点）" if str(
        row.get("start_used") or "").strip() == "cif" else ""


def compact_table_columns(columns, phases):
    """通用方案的紧凑结果表列（2026-11-19 手测：41 列太挤）。

    基础四列 + 每条样品相的分数/重量分数/晶胞 a、c + 拟合耗时；
    参考相（Al 等）不占列。方案显式给了 `table_columns` 时不用这套
    （LMFP 预设是它自己那 13 列），右键「显示全部列」可看引擎全列。
    """
    available = set(str(k) for k in (columns or ()))
    keys = [k for k in ("frame", "file", "status", "qc_flag", "rwp")
            if k in available]
    for phase in phases or ():
        is_sample = getattr(phase, "is_sample", None)
        if callable(is_sample) and not is_sample():
            continue
        label = getattr(phase, "label", "")
        if not label:
            continue
        for key in (f"f_{label}", f"wt_{label}",
                    f"{label}_a", f"{label}_c"):
            if key in available:
                keys.append(key)
    if "t_fit_s" in available:
        keys.append("t_fit_s")
    return keys


def _prepare_worker(config_name, scheme, mask_path, saved_baseline,
                    max_rwp, first_nfev, frame_nfev, npt,
                    tth_min, tth_max):
    """后台准备：按方案字典读结构/定仪器/读 mask，返回 batch。

    scheme 是 `phase_set_to_dict()` 的形状；CIF 解析与 LaB₆ 定仪器都
    留在后台线程（2026-11-18 起界面只拼字典）。
    """
    try:
        from xrd_toolkit.simulation.insitu_generic import prepare_batch
    except ImportError as err:
        raise RuntimeError(str(err)) from err
    return prepare_batch(
        config_name, scheme, mask_path=mask_path,
        saved_baseline=saved_baseline, max_rwp=max_rwp,
        first_nfev=first_nfev, frame_nfev=frame_nfev, npt=npt,
        tth_min=tth_min, tth_max=tth_max)


class _DisplayDialog(QDialog):
    """「显示…」：图上元素、参与绘图的相、结构页面板（2026-12-12）。

    只改 ViewConfig 的显示字段，不动任何拟合参数；确定后由工作台
    写回方案并重画。默认「简洁」，需要诊断信息时点「完整」。
    """

    FLAGS = (
        ("show_presence", "相存在条带",
         "趋势/汇总底部：相分数 ≥ 存在阈值（左栏「存在阈值」可调）的帧涂色"),
        ("show_qc", "QC 异常行", "存在条带里的红色帧体检行"),
        ("show_reference", "参考相 wt% 面板",
         "汇总图右下：参考相单独一条轴，不计入样品分数"),
        ("show_rp", "Rp 曲线", "与 Rwp 同轴的灰色虚线"),
        ("show_status", "异常状态标记", "只标非 ok 帧；ok 帧不重复画点"),
        ("show_shade", "转折分段底色",
         "按指定相分数最低的帧把时间轴分成前后两段淡色"),
        ("show_cif_marks", "CIF 起点标记",
         "CIF 起点胜出的帧画紫色竖线"),
        ("show_legend", "图例", "图标题下方的相位图例"),
    )
    PANELS = (("a", "Δa"), ("c", "Δc"), ("vol", "ΔV/V₀"),
              ("vz", "V/Z"))
    SIMPLE = {
        "show_presence": True, "show_qc": True, "show_reference": True,
        "show_rp": False, "show_status": False, "show_shade": True,
        "show_cif_marks": True, "show_legend": False,
    }

    def __init__(self, parent, views, phases):
        super().__init__(parent)
        self.setWindowTitle("显示设置")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)

        flags_box = QGroupBox("图上元素")
        flags_lay = QGridLayout(flags_box)
        self.flag_boxes = {}
        for index, (key, text, tip) in enumerate(self.FLAGS):
            box = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(bool(getattr(views, key, True)))
            flags_lay.addWidget(box, index // 2, index % 2)
            self.flag_boxes[key] = box
        layout.addWidget(flags_box)

        self.phase_boxes = {}
        if phases:
            phase_box = QGroupBox("参与绘图的相")
            phase_lay = QGridLayout(phase_box)
            hidden = set(getattr(views, "hidden_phases", ()) or ())
            for index, phase in enumerate(phases):
                label, display, role = self._phase_info(phase)
                if not label:
                    continue
                suffix = ("（参考相）"
                          if role == ROLE_REFERENCE
                          and "参考相" not in display else "")
                box = QCheckBox(f"{display}{suffix}")
                box.setChecked(label not in hidden)
                phase_lay.addWidget(box, index // 2, index % 2)
                self.phase_boxes[label] = box
            layout.addWidget(phase_box)

        panel_box = QGroupBox("结构页面板")
        panel_lay = QGridLayout(panel_box)
        current = tuple(getattr(views, "structure_panels", ()) or ())
        self.panel_boxes = {}
        for index, (key, text) in enumerate(self.PANELS):
            box = QCheckBox(text)
            box.setChecked(not current or key in current)
            panel_lay.addWidget(box, index // 2, index % 2)
            self.panel_boxes[key] = box
        layout.addWidget(panel_box)

        preset_row = QHBoxLayout()
        simple_btn = QPushButton("简洁")
        simple_btn.setToolTip("只留最常用的图层，图上更干净")
        simple_btn.clicked.connect(lambda: self._apply_preset(False))
        full_btn = QPushButton("完整")
        full_btn.setToolTip("打开全部图层，用于诊断")
        full_btn.clicked.connect(lambda: self._apply_preset(True))
        preset_row.addWidget(simple_btn)
        preset_row.addWidget(full_btn)
        preset_row.addStretch(1)
        layout.addLayout(preset_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        dialog_style.style_button_box(buttons)

    @staticmethod
    def _phase_info(phase):
        if isinstance(phase, dict):
            label = str(phase.get("label") or "")
            display = str(phase.get("display_name") or label)
            role = str(phase.get("role") or "")
        else:
            label = str(getattr(phase, "label", "") or "")
            display_fn = getattr(phase, "display", None)
            display = (str(display_fn()) if callable(display_fn)
                       else str(display_fn or label))
            role = str(getattr(phase, "role", "") or "")
        return label, display or label, role

    def _apply_preset(self, full):
        for key, box in self.flag_boxes.items():
            box.setChecked(True if full else self.SIMPLE.get(key, True))
        for box in self.phase_boxes.values():
            box.setChecked(True)
        for box in self.panel_boxes.values():
            box.setChecked(True)

    def values(self):
        panels = [key for key, box in self.panel_boxes.items()
                  if box.isChecked()]
        if len(panels) == len(self.PANELS):
            panels = []                    # 空 = 全显示
        return {
            "flags": {key: box.isChecked()
                      for key, box in self.flag_boxes.items()},
            "hidden": [label for label, box in self.phase_boxes.items()
                       if not box.isChecked()],
            "panels": panels,
        }


class InSituWorkbench(QWidget):
    """序列批处理工作台（默认通用，方案就地替换）。"""

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("insitu_workbench")

        try:
            from xrd_toolkit.simulation.insitu import (
                LAB6_TIF, frame_order_key, frames_in_dir)
            self._frames_in_dir = frames_in_dir
            self._frame_order_key = frame_order_key
        except ImportError:
            LAB6_TIF = None
            self._frames_in_dir = lambda *a, **k: []
            self._frame_order_key = lambda p: Path(p).name

        # 帧目录与掩膜由本页自己选（不再从项目配置读取）
        self._data_dir_set = False
        self.data_dir = Path.home()
        # 仓库样例只在开发机有；打包后由用户选自己的 LaB₆ 标样帧
        self.lab6_path = (Path(LAB6_TIF)
                          if LAB6_TIF is not None and Path(LAB6_TIF).is_file()
                          else None)
        self.mask_path = None
        # 当前方案（2026-11-18）：相表在界面上，策略/视图/仪器跟方案走。
        from xrd_toolkit.simulation.phase_set import (
            BatchPolicy, InstrumentSpec, ViewConfig)
        self._scheme_name = "通用多相"
        self._scheme_policy = BatchPolicy.generic()
        self._scheme_views = ViewConfig()
        self._scheme_instrument = InstrumentSpec(mode="baseline")
        self._scheme_adapter = ""
        self._preview_phase_set = None   # 视图在没有批次时用（含相位颜色/窗口）
        self._preset_index = 0        # 下拉当前应用过的项（取消替换时还原）
        self._table_keys = ["frame", "file", "status", "qc_flag", "rwp",
                            "rp"]
        # 结果表列（2026-11-19）：通用方案默认紧凑列，右键可切诊断列。
        self._all_keys = []
        self._compact_keys = []
        self._auto_compact = False
        self._show_all_columns = False
        self.outdir = paths.default_outputs_dir() / "insitu"
        self.frames = []
        self._checked_frames = []       # 文件栏勾选的全部原始帧（未截断）
        self._use_checked = False       # 帧来源 = 文件栏勾选
        self.batch = None
        # 批次开始那一刻的输入快照：报告用（跑完再改下拉框也不会写错）
        self._batch_meta = None
        self._task = None
        self._stop = False
        self._index = 0
        # 单帧拟合视图（2026-11-02）：double-click 表格行时填；只在当前
        # 会话有效（FitResult 曲线没有持久化）
        self._fit_frame = None
        self._fit_res = None
        self._fit_status = ""
        self._fit_file = ""
        self._fit_frich = float("nan")
        self._fit_main_label = "phase"
        # 模型无关视图的按帧缓存：每次新帧/新批次清空
        self._mi_rows = None
        self._mi_len = -1
        self._appearances = [{}, {}, {}, {}, {}]   # 五视图各自的图外观

        self._build_ui()
        theme.normalize_workbench_buttons(self)
        # 场景默认（实验室 5–90° / 同步辐射 1–8°、点数、背景/分数记忆）
        try:
            from xrd_toolkit.gui import ui_defaults
            ui_defaults.apply_to_insitu(
                self, ui_defaults.scene_of_window(self.main))
        except Exception:                              # noqa: BLE001
            pass
        self._refresh_mask_label()
        self._refresh_data_label()
        self._refresh_instrument_label()
        self._draw_trends()
        legacy = getattr(main_window, "_legacy_insitu_defaults", None)
        if isinstance(legacy, dict):
            try:
                delattr(main_window, "_legacy_insitu_defaults")
            except AttributeError:
                pass
            self.apply_legacy_defaults(legacy)

    # ── 本页输入与批处理设置 ─────────────────────────────────
    def apply_legacy_defaults(self, defaults):
        """把旧版项目方案里的帧目录/掩膜导进本页（迁移用）。"""
        defaults = dict(defaults or {})
        raw = str(defaults.get("insitu_dir") or "").strip()
        self._data_dir_set = bool(raw)
        self._use_checked = False
        self.data_dir = Path(raw).expanduser() if raw else Path.home()
        self.mask_path = None
        raw_mask = str(defaults.get("mask") or "").strip()
        geom = str(defaults.get("geometry") or "")
        if raw_mask and geom == str(getattr(self.main, "config_name", "") or ""):
            from xrd_toolkit.presets import resolve_mask_ref
            path = resolve_mask_ref(raw_mask)
            if path is not None and path.is_file():
                self.mask_path = path
        self._refresh_data_label()
        self._refresh_mask_label()
        self._set_status(
            f"已导入旧方案：序列批处理（{len(self.frames)} 帧）")

    def _suggested_mask_path(self):
        """当前几何在 outputs/masks 里现成的掩膜（只提醒，不自动选）。"""
        name = str(getattr(self.main, "config_name", "") or "").strip()
        if not name:
            return None
        folder = paths.default_outputs_dir() / "masks"
        for filename in (f"{name}_mask.npy", f"{name}_mask.edf",
                         f"{name}.mask.npz", f"{name}_mask.mask.npz"):
            path = folder / filename
            if path.is_file():
                return path
        return None

    def _refresh_mask_label(self):
        if self.mask_path is not None:
            self.mask_label.setText(f"掩膜：{self.mask_path.name}")
            self.mask_label.setToolTip(str(self.mask_path))
        else:
            hint = self._suggested_mask_path()
            if hint is not None:
                # 2026-11-19 手测：忘选掩膜时 Rwp 从 ~3% 掉到 ~8%，
                # 这里只提醒，不替用户改输入。
                self.mask_label.setText(
                    f"掩膜：不遮（建议选 {hint.name}）")
                self.mask_label.setToolTip(
                    f"{hint}\n热像素不遮会明显抬高 Rwp；点 [选掩膜…] 选它")
            else:
                self.mask_label.setText("掩膜：不遮")
                self.mask_label.setToolTip("")

    # ── 侧栏收起/展开 ───────────────────────────────────────
    def _on_side_toggle(self, visible):
        self.set_side_visible(bool(visible))

    def set_side_visible(self, visible):
        scroll = getattr(self, "left_scroll", None)
        split = getattr(self, "main_split", None)
        if scroll is None:
            return
        visible = bool(visible)
        if self.side_toggle.isChecked() != visible:
            self.side_toggle.blockSignals(True)
            self.side_toggle.setChecked(visible)
            self.side_toggle.blockSignals(False)
        # 用 isHidden() 判断“是否被显式隐藏”：编辑器刚建、父窗口还没
        # show 时 isVisible() 恒为 False，会把“恢复折叠”误判成已经隐藏
        # 而早退（2026-12-16 重启恢复侧栏 bug）。
        currently_shown = not scroll.isHidden()
        if visible == currently_shown:
            self._side_collapsed = not visible
            return
        if visible:
            scroll.setVisible(True)
            w = min(max(int(getattr(self, "_side_w_before", 290)),
                        self._side_min), self._side_max)
            if split is not None and split.width() > w + 100:
                split.setSizes([split.width() - w, w])
        else:
            if scroll.isVisible():
                self._side_w_before = max(scroll.width(), self._side_min)
            scroll.setVisible(False)
        self._side_collapsed = not visible

    # ── 界面组装 ─────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        # 顶部工具区按组放进 FlowLayout：窗口缩窄或字体变大时整组换行。
        # 2026-12-30 用户："批处理的按钮太多太乱、还丑、不好找"——按
        # 数据 / 掩膜 / 批处理设置 三张小卡片分类，卡片有标题、底色
        # 和圆角；次级按钮统一用带边框的 secondary 样式，和精修/物相/掩膜一致。
        def _top_card(title: str):
            card = QFrame()
            card.setObjectName("insituTopCard")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            theme.style(
                card,
                lambda t: (
                    "QFrame#insituTopCard {"
                    f" background: {t['SURFACE_ALT']};"
                    f" border: 1px solid {t['BORDER']};"
                    " border-radius: 8px; }"))
            v = QVBoxLayout(card)
            v.setContentsMargins(5, 3, 5, 5)
            v.setSpacing(2)
            cap = QLabel(title)
            theme.style(
                cap,
                lambda t: f"color: {t['SECTION_TEXT']};"
                          " font-size: 11px; font-weight: 600;")
            v.addWidget(cap)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(4)
            v.addLayout(row)
            return card, row

        def _subtle(btn):
            # 名字沿用旧内部叫法；统一风格后次级按钮是带边框的标准样式
            theme.set_role(btn, "secondary")
            return btn

        top = QWidget()
        top.setObjectName("insitu_top_bar")
        # 三张卡片等宽均分（够宽三列并排；窄了自动降成两列/一列）
        top_lay = FlowLayout(top, hspacing=8, vspacing=6,
                             min_col_width=330)

        data_group, data_lay = _top_card("数据 · 帧序列")
        # 长路径用省略号标签，固定显示宽度；完整路径在悬停提示里。
        self.data_label = _ElideLabel("", Qt.ElideMiddle)
        theme.hint(self.data_label)
        self.data_label.setFixedWidth(170)
        self.data_label.setSizePolicy(QSizePolicy.Preferred,
                                      QSizePolicy.Preferred)
        data_lay.addWidget(self.data_label)
        self.data_btn = _subtle(QPushButton("选文件夹…"))
        self.data_btn.clicked.connect(self._choose_data)
        data_lay.addWidget(self.data_btn)
        self.checked_btn = _subtle(QPushButton("用勾选的帧"))
        self.checked_btn.setObjectName("insitu_use_checked_btn")
        self.checked_btn.setToolTip(
            "把文件栏中勾选的原始图像按帧号排序作为帧序列"
            "（无需先选择文件夹；仅支持原始图像，要求同几何/同形状）")
        self.checked_btn.clicked.connect(self._use_checked_frames)
        data_lay.addWidget(self.checked_btn)
        top_lay.addWidget(data_group)

        # 掩膜是数据输入的一部分，独立成一张卡，不再和视图/侧栏混在一起。
        mask_group, mask_lay = _top_card("掩膜")
        self.mask_label = _ElideLabel("掩膜：不遮", Qt.ElideMiddle)
        theme.hint(self.mask_label)
        self.mask_label.setFixedWidth(170)
        self.mask_label.setSizePolicy(QSizePolicy.Preferred,
                                      QSizePolicy.Preferred)
        mask_lay.addWidget(self.mask_label)
        self.mask_btn = _subtle(QPushButton("选掩膜…"))
        self.mask_btn.clicked.connect(self._choose_mask)
        mask_lay.addWidget(self.mask_btn)
        self.mask_clear_btn = _subtle(QPushButton("清除"))
        self.mask_clear_btn.clicked.connect(self._clear_mask)
        mask_lay.addWidget(self.mask_clear_btn)
        top_lay.addWidget(mask_group)

        # 一个入口、一份通用页面：方案只替换相表/策略/视图，不另开界面。
        scheme_group, scheme_lay = _top_card("批处理设置")
        self.preset_combo = QComboBox()
        self.preset_combo.setObjectName("insitu_preset_combo")
        self.preset_combo.addItem("通用（默认）", "generic")
        self.preset_combo.addItem("示例：三相", "lmfp")
        self.preset_combo.setToolTip(
            "通用 = 自己加相；示例三相 = 用内置三相当场替换相表、策略和"
            "视图（页面不变）。批处理设置只管相与拟合策略，数据目录与掩膜"
            "仍按本页选择。")
        self.preset_combo.activated.connect(self._on_preset_changed)
        scheme_lay.addWidget(self.preset_combo)
        self.save_scheme_btn = QPushButton("保存批处理设置…")
        theme.style_save_button(self.save_scheme_btn)
        self.save_scheme_btn.setToolTip(
            "把当前相表 + 策略 + 视图 + 仪器来源存成 .json 批处理设置文件")
        self.save_scheme_btn.clicked.connect(self._save_scheme)
        scheme_lay.addWidget(self.save_scheme_btn)
        self.load_scheme_btn = _subtle(QPushButton("载入批处理设置…"))
        self.load_scheme_btn.setToolTip(
            "载入批处理设置文件并当场替换相表；载入过的批处理设置会留在下拉里")
        self.load_scheme_btn.clicked.connect(self._load_scheme)
        scheme_lay.addWidget(self.load_scheme_btn)
        top_lay.addWidget(scheme_group)

        root.addWidget(top)

        # 相表（全宽）：通用页面默认空表，LMFP 预设一键填三行。
        # 2026-12-30：原先右侧竖着 7 颗按钮又高又乱——只保留常用
        # [加 CIF…]，其余操作收进「相操作 ▾」菜单，按 编辑 / 顺序 分组。
        phase_head = QHBoxLayout()
        phase_head.setSpacing(6)
        phase_cap = QLabel("相表（第一条样品相走完整结构精修）")
        theme.hint(phase_cap)
        phase_cap.setMinimumWidth(0)
        phase_cap.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        phase_head.addWidget(phase_cap, 1)
        add_cif_btn = _subtle(QPushButton("加 CIF…"))
        add_cif_btn.setToolTip("加相（默认样品相）")
        add_cif_btn.clicked.connect(self._add_phases)
        phase_head.addWidget(add_cif_btn)
        self.phase_ops_btn = _subtle(QPushButton("相操作 ▾"))
        self.phase_ops_btn.setToolTip(
            "选中相后可移除 / 切换角色 / 改名 / 细节 / 上移 / 下移")
        phase_menu = QMenu(self.phase_ops_btn)
        for text, slot, tip in (
                ("移除选中相", self._remove_phase, "移除选中的相"),
                ("切换角色（样品 ↔ 参考）", self._toggle_phase_role,
                 "样品相 ↔ 参考相（参考相默认固定晶胞 + Le Bail + 不计入分数）"),
                ("改名…", self._rename_phase,
                 "改界面显示名与图内名称（图例、布拉格刻度行）"),
                ("细节…", self._edit_phase_details,
                 "每相细节：B、尺寸、应变、晶胞范围、跳变容差、颜色")):
            act = phase_menu.addAction(text)
            act.setToolTip(tip)
            act.triggered.connect(lambda _checked=False, f=slot: f())
        phase_menu.addSeparator()
        for text, slot, tip in (
                ("上移", lambda: self.phase_table.move_selected(-1),
                 "上移一位（第一条样品相走完整结构精修）"),
                ("下移", lambda: self.phase_table.move_selected(1),
                 "下移一位")):
            act = phase_menu.addAction(text)
            act.setToolTip(tip)
            act.triggered.connect(lambda _checked=False, f=slot: f())
        self.phase_ops_btn.setMenu(phase_menu)
        phase_head.addWidget(self.phase_ops_btn)
        root.addLayout(phase_head)

        phase_row = QHBoxLayout()
        phase_row.setSpacing(6)
        self.phase_table = InsituPhaseTable()
        self.phase_table.setMaximumHeight(180)
        self.phase_table.cellDoubleClicked.connect(
            self._on_phase_double_clicked)
        phase_row.addWidget(self.phase_table, 1)
        root.addLayout(phase_row)

        split = GlassSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setMinimumWidth(250)
        left_scroll.setMaximumWidth(420)
        self.left_scroll = left_scroll
        self._side_min = 250
        self._side_max = 420
        self._side_default = 290
        self._side_w_before = 290
        self._side_collapsed = False
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 2, 2, 2)
        left_lay.setSpacing(6)

        # 2026-12-30：左栏按「运行 → 仪器 → 背景 → 参数 → 视图 → 导出」
        # 重排，运行按钮固定在最上面一眼可见；次级按钮统一带边框样式。
        left_lay.addWidget(section_header("运行", first=True))
        self.out_label = QLabel(str(self.outdir))
        theme.hint(self.out_label)
        self.out_label.setWordWrap(True)
        self.out_label.setMinimumWidth(0)
        self.out_label.setSizePolicy(QSizePolicy.Ignored,
                                     QSizePolicy.Preferred)
        out_row = QHBoxLayout()
        out_row.setContentsMargins(0, 0, 0, 0)
        out_row.setSpacing(6)
        out_row.addWidget(self.out_label, 1)
        self.out_btn = _subtle(QPushButton("选目录…"))
        self.out_btn.setToolTip("选择批次结果 CSV 与汇总输出目录")
        self.out_btn.clicked.connect(self._choose_outdir)
        out_row.addWidget(self.out_btn)
        left_lay.addLayout(out_row)

        run_row = QHBoxLayout()
        run_row.setContentsMargins(0, 0, 0, 0)
        run_row.setSpacing(6)
        self.start_btn = QPushButton("开始")
        set_role(self.start_btn, "primary")
        self.start_btn.clicked.connect(self._start)
        run_row.addWidget(self.start_btn, 2)
        self.stop_btn = _subtle(QPushButton("停止"))
        self.stop_btn.setEnabled(False)
        self.stop_btn.setToolTip("当前帧算完后停，已完成的帧保留")
        self.stop_btn.clicked.connect(self._stop_run)
        run_row.addWidget(self.stop_btn, 1)
        left_lay.addLayout(run_row)

        left_lay.addWidget(section_header("仪器"))
        # 仪器来源三选一（2026-11-19 手测：通用页原先只能跟着方案走，
        # 没有已保存基线时也切不到标样帧路径）。
        self.instrument_mode = QComboBox()
        self.instrument_mode.addItem("用已保存基线", "baseline")
        self.instrument_mode.addItem("标样帧现拟合", "lab6")
        self.instrument_mode.addItem("不固定（只精修零位）", "none")
        self.instrument_mode.setToolTip(
            "仪器峰形来源：已保存基线 = 之前存下的标样参数；"
            "标样帧现拟合 = 每次跑批先从标样图定仪器；"
            "不固定 = 只精修零位，峰宽全交给样品。")
        self.instrument_mode.currentIndexChanged.connect(
            self._on_instrument_mode_changed)
        left_lay.addLayout(_labeled_row("来源", self.instrument_mode))
        self.instrument_label = QLabel("—")
        theme.hint(self.instrument_label)
        self.instrument_label.setWordWrap(True)
        self.instrument_label.setMinimumWidth(0)
        self.instrument_label.setSizePolicy(QSizePolicy.Ignored,
                                            QSizePolicy.Preferred)
        left_lay.addWidget(self.instrument_label)
        self.lab6_btn = _subtle(QPushButton("换标样帧…"))
        self.lab6_btn.setToolTip("用标样帧现拟合仪器峰形（zero/U/V/W/X/Y）")
        self.lab6_btn.clicked.connect(self._choose_lab6)
        left_lay.addWidget(self.lab6_btn)
        self.instrument_params_label = QLabel("")
        theme.hint(self.instrument_params_label)
        self.instrument_params_label.setWordWrap(True)
        self.instrument_params_label.setMinimumWidth(0)
        self.instrument_params_label.setSizePolicy(QSizePolicy.Ignored,
                                                   QSizePolicy.Preferred)
        left_lay.addWidget(self.instrument_params_label)

        # 背景（2026-11-19 B4）：原来写死"自动基线 0.2° + 0.25° 分段修正"，
        # 方案里虽然记着 background_model 却没有界面、引擎也没读。现在
        # 三个模型可选，默认仍是原来的自动基线（LMFP 金标准口径不变）。
        left_lay.addWidget(section_header("背景"))
        self.bg_model = QComboBox()
        self.bg_model.addItem("自动基线", "estimated")
        self.bg_model.addItem("Chebyshev 联解", "chebyshev")
        self.bg_model.addItem("不扣背景", "none")
        self.bg_model.setToolTip(
            "自动基线：先估计一条背景再拟合（默认，最稳）；"
            "Chebyshev 联解：背景和峰一起解，适合背景起伏大的数据；"
            "不扣背景只适合背景已经扣干净的数据。")
        self.bg_model.currentIndexChanged.connect(self._sync_bg_controls)
        left_lay.addLayout(_labeled_row("模型", self.bg_model))
        self.bg_window = QDoubleSpinBox()
        self.bg_window.setRange(0.05, 2.0)
        self.bg_window.setSingleStep(0.05)
        self.bg_window.setDecimals(2)
        self.bg_window.setValue(0.2)
        self.bg_window.setSuffix(" °")
        self.bg_window.setToolTip(
            "自动基线的滑动窗口宽度：越小越贴峰底，越大越平缓")
        left_lay.addLayout(_labeled_row("窗口", self.bg_window))
        self.bg_order = QSpinBox()
        self.bg_order.setRange(2, 30)
        self.bg_order.setValue(10)
        self.bg_order.setToolTip(
            "Chebyshev 阶数：越高越灵活，也越容易和峰抢强度")
        left_lay.addLayout(_labeled_row("阶数", self.bg_order))
        self._sync_bg_controls()

        left_lay.addWidget(section_header("参数"))
        self.max_rwp = QDoubleSpinBox()
        self.max_rwp.setRange(2.0, 50.0)
        self.max_rwp.setDecimals(1)
        self.max_rwp.setSingleStep(1.0)
        self.max_rwp.setValue(20.0)
        self.max_rwp.setSuffix(" %")
        left_lay.addLayout(_labeled_row("最大 Rwp", self.max_rwp))
        from xrd_toolkit.simulation.insitu import FIRST_NFEV, FRAME_NFEV
        self.first_nfev = QSpinBox()
        self.first_nfev.setRange(20, 2000)
        self.first_nfev.setValue(FIRST_NFEV)
        left_lay.addLayout(_labeled_row("首帧迭代", self.first_nfev))
        self.frame_nfev = QSpinBox()
        self.frame_nfev.setRange(10, 1000)
        self.frame_nfev.setValue(FRAME_NFEV)
        left_lay.addLayout(_labeled_row("后续帧迭代", self.frame_nfev))
        self.tth_min = QDoubleSpinBox()
        self.tth_min.setRange(0.0, 150.0)
        self.tth_min.setDecimals(2)
        self.tth_min.setSingleStep(0.1)
        self.tth_min.setValue(1.0)
        left_lay.addLayout(_labeled_row("2θ 下限", self.tth_min))
        self.tth_max = QDoubleSpinBox()
        self.tth_max.setRange(1.0, 180.0)
        self.tth_max.setDecimals(2)
        self.tth_max.setSingleStep(0.1)
        self.tth_max.setValue(8.0)
        left_lay.addLayout(_labeled_row("2θ 上限", self.tth_max))
        self.npt = QSpinBox()
        self.npt.setRange(200, 20000)
        self.npt.setSingleStep(100)
        self.npt.setValue(3000)
        left_lay.addLayout(_labeled_row("输出点数", self.npt))
        self.limit = DefaultIntSpinBox()
        self.limit.setRange(0, 9999)
        self.limit.setValue(0)
        self.limit.setToolTip("只跑前 N 帧；0 = 全部（先跑 3 帧看流程）")
        self.limit.valueChanged.connect(
            lambda _v: self._refresh_data_label())
        left_lay.addLayout(_labeled_row("帧数上限", self.limit))

        # 视图口径（2026-12-12）：f 是相对散射强度，wt% 是 Rietveld
        # 重量分数。show_wt 本来就存在方案里，这里只是接上界面。
        left_lay.addWidget(section_header("视图"))
        self.fraction_mode = QComboBox()
        self.fraction_mode.addItem("相分数 f（相对散射强度）", "f")
        self.fraction_mode.addItem("重量分数 wt%", "wt")
        self.fraction_mode.setToolTip(
            "图里的相分数显示：f 是相对散射强度分数（0–1）；"
            "wt% 是晶态样品相的 Rietveld 重量分数（0–100，参考相"
            "不计入分母）。旧批次没有 wt 列时自动退回 f。")
        self.fraction_mode.currentIndexChanged.connect(
            self._on_fraction_mode_changed)
        left_lay.addLayout(_labeled_row("分数显示", self.fraction_mode))
        self.presence_threshold = QDoubleSpinBox()
        self.presence_threshold.setObjectName("insitu_presence_threshold")
        self.presence_threshold.setRange(0.1, 100.0)
        self.presence_threshold.setDecimals(1)
        self.presence_threshold.setSingleStep(0.5)
        self.presence_threshold.setSuffix(" %")
        self.presence_threshold.setValue(20.0)
        self.presence_threshold.setToolTip(
            "相存在条带 / 报告瞬态相提示的阈值：相分数（f 或 wt%）"
            "≥ 此值算存在。默认 20%（LMFP 数据 5% 时两相全程都在）；"
            "可随时调高/调低，随批处理设置保存。")
        self.presence_threshold.valueChanged.connect(
            self._on_presence_threshold_changed)
        left_lay.addLayout(_labeled_row(
            "存在阈值", self.presence_threshold))
        view_btns = QHBoxLayout()
        view_btns.setContentsMargins(0, 0, 0, 0)
        view_btns.setSpacing(6)
        self.display_btn = _subtle(QPushButton("显示…"))
        self.display_btn.setToolTip(
            "选择图上要显示的图层、参与绘图的相、结构页的四个面板；"
            "设置随批处理设置保存")
        self.display_btn.clicked.connect(self._open_display_dialog)
        view_btns.addWidget(self.display_btn)
        self.maximize_btn = _subtle(QPushButton("放大图"))
        self.maximize_btn.setCheckable(True)
        self.maximize_btn.setToolTip(
            "把下方结果表收起来，让趋势/汇总/结构图占满高度（再点恢复结果表）")
        self.maximize_btn.toggled.connect(self._toggle_result_table)
        view_btns.addWidget(self.maximize_btn)
        left_lay.addLayout(view_btns)

        left_lay.addWidget(section_header("导出与图片"))
        self.appearance_btn = _subtle(QPushButton("画图工作台…"))
        self.appearance_btn.setIcon(theme.nav_icon("draw"))
        self.appearance_btn.setIconSize(QSize(theme.NAV_ICON_PX,
                                              theme.NAV_ICON_PX))
        self.appearance_btn.setToolTip(
            "跳到画图工作台改当前标签页的标题/轴标签/Y 轴对数/网格/范围，"
            "并从那里导出（也可点图上角的铅笔图标）")
        self.appearance_btn.clicked.connect(self._edit_appearance)
        left_lay.addWidget(self.appearance_btn)
        self.save_btn = QPushButton("保存当前图…")
        theme.style_save_button(self.save_btn)
        self.save_btn.setToolTip(
            "保存当前标签页的图（趋势 / 汇总 / 单帧拟合 / 峰窗跟踪 / 结构）")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_view)
        left_lay.addWidget(self.save_btn)
        self.copy_report_btn = _subtle(QPushButton("复制这一帧报告"))
        self.copy_report_btn.setToolTip(
            "复制单帧拟合的完整参数报告（先在表格里双击一帧）")
        self.copy_report_btn.setEnabled(False)
        self.copy_report_btn.clicked.connect(self._copy_fit_report)
        left_lay.addWidget(self.copy_report_btn)
        hint = QLabel("双击表格行查看单帧拟合；f_相 为相对散射强度分数，"
                      "用于观察趋势；wt 相% 为晶态相的 Rietveld 重量分数"
                      "（不计入分数的相单列）。多数帧仅运行一次（种子收敛"
                      "后采用），通常数秒/帧，两相区较慢；晶胞仅在相占"
                      "多数时可信。")
        hint.setWordWrap(True)
        theme.hint(hint)
        hint.setMinimumWidth(0)
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        left_lay.addWidget(hint)
        left_lay.addStretch(1)
        left_scroll.setWidget(left)

        right = GlassSplitter(Qt.Vertical)
        self.view_tabs = QTabWidget()
        self.view_tabs.setObjectName("insitu_view_tabs")
        # 「侧栏」按钮放到视图标签栏右上角：它控制右侧参数栏显隐，
        # 属于视图区域，不再挤在顶部数据/掩膜卡片里。
        self.side_toggle = _subtle(QPushButton("侧栏"))
        self.side_toggle.setObjectName("insitu_side_toggle")
        self.side_toggle.setCheckable(True)
        self.side_toggle.setChecked(True)
        self.side_toggle.setToolTip("显示/收起右侧参数栏（窄窗口给图让地方）")
        self.side_toggle.toggled.connect(self._on_side_toggle)
        self.view_tabs.setCornerWidget(self.side_toggle,
                                       Qt.Corner.TopRightCorner)
        # figsize 与脚本产物一致：画布缩小显示，[保存当前图…] 仍按
        # 同一套尺寸/字体出报告图（2026-11-02）。
        self.fig = Figure(figsize=(11.0, 7.0))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.summary_fig = Figure(figsize=(12.5, 8.0))
        self.summary_canvas = FigureCanvasQTAgg(self.summary_fig)
        self.fit_fig = Figure(figsize=(11.5, 7.6))
        self.fit_canvas = FigureCanvasQTAgg(self.fit_fig)
        self.mi_fig = Figure(figsize=(15.0, 4.6))
        self.mi_canvas = FigureCanvasQTAgg(self.mi_fig)
        self.structure_fig = Figure(figsize=(12.5, 5.6))
        self.structure_canvas = FigureCanvasQTAgg(self.structure_fig)
        self.view_scrolls = []
        for name, canvas, min_w, min_h in (
                ("趋势", self.canvas, 620, 360),
                ("汇总", self.summary_canvas, 620, 360),
                ("单帧拟合", self.fit_canvas, 700, 450),
                ("峰窗跟踪", self.mi_canvas, 700, 330),
                ("结构", self.structure_canvas, 620, 360)):
            area = _scrollable_canvas(canvas, min_w, min_h)
            self.view_scrolls.append(area)
            self.view_tabs.addTab(area, name)
        self.view_tabs.setCurrentIndex(0)
        self.view_tabs.currentChanged.connect(self._on_view_changed)
        right.addWidget(self.view_tabs)
        canvases = (self.canvas, self.summary_canvas, self.fit_canvas,
                    self.mi_canvas, self.structure_canvas)
        self._zooms = [FigureZoomController(canvas, pan_when_off=True)
                       for canvas in canvases]
        # 每张图右上角各贴一个悬浮 [放大镜][复原]（跟着图走、不占行高；
        # 状态按标签页分别保留）
        self._navs = [
            attach_canvas_nav(
                canvas, ctrl,
                on_reset=lambda c=ctrl: self._reset_zoom_for(c),
                on_draw=self._edit_appearance)
            for canvas, ctrl in zip(canvases, self._zooms)]
        self.zoom_btns = [nav.zoom_btn for nav in self._navs]
        self.home_btns = [nav.home_btn for nav in self._navs]
        self.draw_btns = [nav.draw_btn for nav in self._navs]
        for i, nav in enumerate(self._navs):
            nav.zoom_btn.setObjectName(f"insitu_zoom_btn_{i}")
            nav.home_btn.setObjectName(f"insitu_home_btn_{i}")
            nav.draw_btn.setObjectName(f"insitu_draw_btn_{i}")

        self.table = QTableWidget(0, len(self._table_keys))
        self.table.setHorizontalHeaderLabels(
            [_column_label(k) for k in self._table_keys])
        for col, key in enumerate(self._table_keys):
            self.table.horizontalHeader().setSectionResizeMode(
                col, (QHeaderView.ResizeToContents
                      if key == "frame"
                      else QHeaderView.Stretch))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.setToolTip("双击一行看这一帧的多相拟合")
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        # 表头短名的图例（2026-11-19 手测：13 列时机器标签太长太挤）。
        self.table_legend = QLabel("")
        theme.hint(self.table_legend)
        self.table_legend.setWordWrap(True)
        self.table_legend.setMinimumWidth(0)
        self.table_legend.setSizePolicy(QSizePolicy.Ignored,
                                        QSizePolicy.Preferred)
        self.table_legend.setVisible(False)
        table_box = QWidget()
        table_lay = QVBoxLayout(table_box)
        table_lay.setContentsMargins(0, 0, 0, 0)
        table_lay.setSpacing(2)
        table_lay.addWidget(self.table_legend)
        table_lay.addWidget(self.table, 1)
        self.table_box = table_box
        right.addWidget(table_box)
        right.setStretchFactor(0, 4)
        right.setStretchFactor(1, 1)
        right.setSizes([500, 190])
        split.addWidget(right)
        split.addWidget(left_scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([760, 290])
        split.setChildrenCollapsible(False)
        self.main_split = split

        # 底栏：状态文字 + 帧进度条（2026-11-17 用户："原位十几分钟只有
        # 一行字"）。总帧数一开始就知道，直接给 k/n 确定进度。
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)
        self.status = QLabel("选帧目录，点 [开始]")
        theme.hint(self.status)
        self.status.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Preferred)
        status_row.addWidget(self.status, 1)
        self.frame_progress = QProgressBar()
        self.frame_progress.setObjectName("insitu_progress")
        self.frame_progress.setFixedWidth(170)
        self.frame_progress.setMaximumHeight(14)
        self.frame_progress.setTextVisible(True)
        self.frame_progress.setFormat("%v/%m")
        self.frame_progress.setVisible(False)
        status_row.addWidget(self.frame_progress)
        root.addLayout(status_row)

    # ── 目录与文件 ──────────────────────────────────────────
    def _refresh_data_label(self):
        if self._use_checked:
            # 和目录模式一样，帧数上限改了要当场重算（2026-12-21）。
            limit = int(self.limit.value()) if hasattr(self, "limit") else 0
            picked = list(getattr(self, "_checked_frames", ()) or ())
            self.frames = picked[:limit] if limit > 0 else picked
            if self.frames:
                self.data_label.setText(f"文件栏勾选（{len(self.frames)} 帧）")
                self.data_label.setToolTip(
                    "\n".join(str(p) for p in self.frames))
            else:
                self.data_label.setText("（文件栏没有勾选原始数据）")
                self.data_label.setToolTip("")
            return
        if not self._data_dir_set:
            self.frames = []
            self.data_label.setText("（未选择帧目录）")
            self.data_label.setToolTip("")
            return
        limit = int(self.limit.value()) if hasattr(self, "limit") else 0
        try:
            self.frames = list(
                self._frames_in_dir(self.data_dir, limit, 1))
        except OSError:
            self.frames = []
        self.data_label.setText(
            f"{self.data_dir}（{len(self.frames)} 帧）")
        self.data_label.setToolTip(str(self.data_dir))

    # ── 方案（相表 + 策略 + 视图 + 仪器） ─────────────────────
    def _on_preset_changed(self, _index):
        """下拉选中 = 当场替换页面内容（不再另开界面）。"""
        if self.phase_table.dirty and not self.phase_table.is_empty():
            from PySide6.QtWidgets import QMessageBox
            answer = QMessageBox.question(
                self, "替换批处理设置",
                "当前相表有未保存的修改，替换将丢失这些改动。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                self._sync_preset_combo()
                return
        # 正在跑批就先暂停（2026-11-18 用户："切就暂停"）：换方案会让
        # 在途帧回调落到新相表上，旧代码会在这里把界面卡死。
        self._pause_run("已暂停")
        data = self.preset_combo.currentData()
        if data == "generic":
            self._apply_generic_scheme()
        elif data == "lmfp":
            from xrd_toolkit.simulation.phase_set import lmfp_phase_set
            self._apply_phase_set(lmfp_phase_set())
        elif isinstance(data, tuple) and data[0] == "scheme":
            self._load_scheme_path(Path(data[1]))
        self._preset_index = self.preset_combo.currentIndex()

    def _sync_preset_combo(self):
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(self._preset_index)
        self.preset_combo.blockSignals(False)

    def _apply_generic_scheme(self):
        from xrd_toolkit.simulation.phase_set import (
            BatchPolicy, InstrumentSpec, ViewConfig)
        self._scheme_name = "通用多相"
        self._scheme_policy = BatchPolicy.generic()
        self._scheme_views = ViewConfig()
        self._scheme_instrument = InstrumentSpec(mode="baseline")
        self._scheme_adapter = ""
        self._preview_phase_set = None
        self.phase_table.load([])
        self._reset_run()
        self._set_table_columns([])
        self._apply_policy_to_controls()
        self._sync_fraction_mode_combo()
        self._refresh_instrument_label()
        self._set_status("批处理设置：通用（相表为空，先 [加 CIF…]）")

    def _apply_phase_set(self, pset):
        from xrd_toolkit.simulation.phase_set import spec_to_dict
        self._scheme_name = pset.name
        self._scheme_policy = pset.policy
        self._scheme_views = pset.views
        self._scheme_instrument = pset.instrument
        self._scheme_adapter = pset.adapter
        self._preview_phase_set = pset
        self._sync_fraction_mode_combo()
        self.phase_table.load([spec_to_dict(p) for p in pset.phases])
        lab6 = str(pset.instrument.lab6_tif or "")
        self.lab6_path = (
            Path(lab6) if lab6 and Path(lab6).is_file() else None)
        self._reset_run()
        self._set_table_columns(list(pset.views.table_columns))
        self._apply_policy_to_controls()
        self._refresh_instrument_label()
        self._set_status(f"批处理设置：{pset.name}（{len(pset.phases)} 相）")

    def _sync_bg_controls(self, *_args):
        """背景模型切换：窗口只对自动基线有意义，阶数只对 Chebyshev 有意义。"""
        model = self.bg_model.currentData() or "estimated"
        self.bg_window.setEnabled(model == "estimated")
        self.bg_order.setEnabled(model == "chebyshev")

    def _apply_policy_to_controls(self):
        self.max_rwp.setValue(float(self._scheme_policy.max_rwp))
        self.first_nfev.setValue(int(self._scheme_policy.first_nfev))
        self.frame_nfev.setValue(int(self._scheme_policy.frame_nfev))
        index = self.bg_model.findData(
            str(self._scheme_policy.background_model or "estimated"))
        self.bg_model.setCurrentIndex(max(0, index))
        self.bg_order.setValue(int(self._scheme_policy.background_order))
        self.bg_window.setValue(float(self._scheme_policy.background_window))
        self._sync_bg_controls()

    def _current_policy(self):
        from dataclasses import replace
        return replace(
            self._scheme_policy,
            max_rwp=float(self.max_rwp.value()),
            first_nfev=int(self.first_nfev.value()),
            frame_nfev=int(self.frame_nfev.value()),
            background_model=str(self.bg_model.currentData() or "estimated"),
            background_order=int(self.bg_order.value()),
            background_window=float(self.bg_window.value()))

    def _instrument_for_run(self):
        from dataclasses import replace
        if self._scheme_instrument.mode == "lab6":
            return replace(
                self._scheme_instrument,
                lab6_tif=str(self.lab6_path) if self.lab6_path else "")
        return self._scheme_instrument

    @staticmethod
    def _instrument_params_text(params):
        """zero/U/V/W/X/Y → 一行灰字（2026-11-18：和精修页一样能看见）。"""
        bits = []
        for name in ("zero", "u", "v", "w", "x", "y"):
            try:
                value = float((params or {}).get(name))
            except (TypeError, ValueError):
                continue
            if np.isfinite(value):
                bits.append(f"{name} {value:.4g}")
        return ("参数：" + "，".join(bits)) if bits else ""

    def _on_instrument_mode_changed(self, *_args):
        """左栏「来源」下拉：换仪器峰形来源（baseline/lab6/none）。"""
        from dataclasses import replace
        mode = str(self.instrument_mode.currentData() or "baseline")
        self._scheme_instrument = replace(self._scheme_instrument, mode=mode)
        self._refresh_instrument_label()
        if mode == "lab6" and self.lab6_path is None:
            self._set_status("标样帧现拟合：先点 [换标样帧…] 选一张标样图")

    def _refresh_instrument_label(self):
        mode = self._scheme_instrument.mode
        index = self.instrument_mode.findData(mode)
        if index >= 0 and index != self.instrument_mode.currentIndex():
            self.instrument_mode.blockSignals(True)
            self.instrument_mode.setCurrentIndex(index)
            self.instrument_mode.blockSignals(False)
        # 跑过的批次带着实际用上的参数；没跑时看方案来源。
        batch_instrument = getattr(self.batch, "instrument", None)
        if isinstance(batch_instrument, dict) and batch_instrument:
            self.instrument_params_label.setText(
                self._instrument_params_text(batch_instrument))
        elif mode == "lab6":
            self.instrument_params_label.setText("参数：运行准备后显示")
        else:
            self.instrument_params_label.setText("")
        if mode == "lab6":
            name = self.lab6_path.name if self.lab6_path else "未选"
            self.instrument_label.setText(f"标样帧现拟合：{name}")
            self.instrument_label.setToolTip(
                str(self.lab6_path) if self.lab6_path else
                "标样帧现拟合需要一张标样帧来定仪器峰形")
            self.lab6_btn.setVisible(True)
            return
        self.lab6_btn.setVisible(False)
        self.instrument_label.setToolTip("")
        if mode == "none":
            self.instrument_label.setText("不固定（只精修零位）")
            return
        record = getattr(self.main, "instrument_baseline", None) or {}
        try:
            wavelength = float(record.get("wavelength"))
        except (TypeError, ValueError):
            wavelength = float("nan")
        try:
            current = float(
                get_config(self.main.config_name)["geometry"]["wavelength_m"]
            ) * 1e10
        except (KeyError, TypeError, ValueError):
            current = float("nan")
        if wavelength == wavelength and abs(wavelength - current) <= 0.01:
            self.instrument_label.setText(
                f"已保存基线（λ {wavelength:.4f} Å）")
            self.instrument_params_label.setText(
                self._instrument_params_text(record.get("params") or {}))
        else:
            self.instrument_label.setText("无可用基线（只精修零位）")

    def _sample_phase_list(self):
        pset = self._phase_set()
        phases = getattr(pset, "phases", ()) if pset is not None else ()
        out = []
        for phase in phases:
            is_sample = getattr(phase, "is_sample", None)
            if callable(is_sample) and not is_sample():
                continue
            out.append(phase)
        return out

    def _header_label(self, key, compact=False):
        """紧凑列用短表头（f1/wt1/a1/c1），完整名进 tooltip/图例。"""
        if compact:
            for index, phase in enumerate(self._sample_phase_list(), start=1):
                label = str(getattr(phase, "label", ""))
                if not label:
                    continue
                if key == f"f_{label}":
                    return f"f{index}"
                if key == f"wt_{label}":
                    return f"wt{index}%"
                if key == f"{label}_a":
                    return f"a{index}"
                if key == f"{label}_c":
                    return f"c{index}"
        return _column_label(key)

    def _update_table_legend(self, compact):
        """紧凑列表头短名的图例：P1/P2 分别是哪条样品相。"""
        legend = getattr(self, "table_legend", None)
        if legend is None:
            return
        phases = self._sample_phase_list() if compact else []
        if not phases:
            legend.setText("")
            legend.setVisible(False)
            return
        bits = []
        for index, phase in enumerate(phases, start=1):
            display = getattr(phase, "display", None)
            name = (display() if callable(display)
                    else (getattr(phase, "display_name", "")
                          or getattr(phase, "label", "")))
            bits.append(f"P{index} = {name}")
        legend.setText("；".join(bits))
        legend.setToolTip(
            "f = 相对散射强度分数，wt = Rietveld 重量分数，"
            "a / c = 晶胞轴长（Å）；表头悬停可看完整列名")
        legend.setVisible(True)

    def _set_table_columns(self, keys, *, compact=False):
        """结果表列：方案给了就按方案（LMFP 紧凑 13 列），空 = 基础列。"""
        keys = [str(k) for k in (keys or ())]
        # 旧方案/自定义方案没写 qc_flag 时也补上（引擎有这一列才补）：
        # 「体检」是 2026-12-02 新增的通用能力，不该因为方案旧就看不到。
        if ("qc_flag" in getattr(self, "_all_keys", ())
                and "qc_flag" not in keys):
            pos = keys.index("status") + 1 if "status" in keys else len(keys)
            keys.insert(pos, "qc_flag")
        self._table_keys = keys or ["frame", "file", "status", "qc_flag",
                                    "rwp", "rp"]
        self.table.setColumnCount(len(self._table_keys))
        self.table.setHorizontalHeaderLabels(
            [self._header_label(k, compact) for k in self._table_keys])
        header = self.table.horizontalHeader()
        for col, key in enumerate(self._table_keys):
            item = self.table.horizontalHeaderItem(col)
            if item is not None:
                item.setToolTip(f"{_column_label(key)}（{key}）")
            # 帧号很短：按内容收窄；状态/体检都走 Stretch，两列等宽
            header.setSectionResizeMode(
                col, (QHeaderView.ResizeToContents
                      if key == "frame"
                      else QHeaderView.Stretch))
        self._update_table_legend(compact)

    def _rebuild_table_columns(self):
        """右键「诊断列」/取消：换列并重填已有行（2026-11-19）。"""
        keys = (self._all_keys if self._show_all_columns
                else (self._compact_keys or self._all_keys))
        compact = bool(self._auto_compact and not self._show_all_columns)
        self._set_table_columns(keys, compact=compact)
        rows = list(getattr(self.batch, "rows", []) or [])
        self.table.setRowCount(0)
        for row in rows:
            self._append_row(row)
        self._set_status(
            f"结果表：{'诊断列' if self._show_all_columns else '紧凑列'}"
            f"（{len(self._table_keys)} 列）")

    def _reset_run(self):
        self.batch = None
        self._batch_meta = None
        self._all_keys = []
        self._compact_keys = []
        self._auto_compact = False
        self._show_all_columns = False
        self.table.setRowCount(0)
        if hasattr(self, "table_legend"):
            self.table_legend.setVisible(False)
        self._clear_fit_view()
        self._mi_rows = None
        self._mi_len = -1
        self._appearances = [{}, {}, {}, {}, {}]
        if hasattr(self, "_zooms"):
            for ctrl in self._zooms:
                ctrl.clear_view()
        self._draw_trends()
        self._draw_summary()
        self._draw_model_independent()
        self._draw_structure()

    # ── 相表按钮 / 方案文件 ───────────────────────────────────
    def _add_phases(self):
        start = (paths.phase_library_dir()
                 if paths.phase_library_dir().is_dir()
                 else paths.structures_dir())
        files, _ = QFileDialog.getOpenFileNames(
            self, "加 CIF（默认样品相，可再切换角色）",
            str(dialog_style.last_dir("phase_cif", start)),
            "CIF (*.cif);;所有文件 (*)")
        if files:
            dialog_style.remember_dir("phase_cif", files[0])
        added = self.phase_table.add_paths(files)
        if added:
            self._set_status(f"加了 {added} 相")

    def _remove_phase(self):
        if self.phase_table.remove_selected():
            self._set_status("移除了一相")

    def _toggle_phase_role(self):
        if self.phase_table.toggle_role():
            self._set_status("已切换角色（参考相默认固定晶胞 + Le Bail + 不进分母）")
        else:
            self._set_status("请先在相表中选中一行，再点击 [切换角色]")

    def _rename_phase(self):
        if not self.phase_table.rename_selected(self):
            return
        self._sync_phase_names()
        self._set_status("已改名：图例与布拉格刻度行跟着换")

    def _on_phase_double_clicked(self, row, col):
        if col == 1 and row >= 0:
            self._edit_phase_details()

    def _edit_phase_details(self):
        if not self.phase_table.edit_selected_details(self):
            return
        self._sync_phase_details()
        self._set_status("相细节已更新（数值下一次开始生效；颜色立即生效）")

    def _sync_phase_details(self):
        """颜色立即生效（重画视图）；其余数值等下一次 [开始] 才进批次。"""
        specs = {p["label"]: p for p in self.phase_table.phases()}
        for pset in (getattr(self.batch, "phase_set", None),
                     self._preview_phase_set):
            if pset is None:
                continue
            for phase in pset.phases:
                spec = specs.get(phase.label)
                if spec is not None:
                    phase.color = spec.get("color") or None
        self._draw_trends()
        self._draw_summary()
        self._draw_model_independent()
        self._draw_structure()

    def _sync_phase_names(self):
        """相表里的显示名/图内名 → 批次/预览方案，然后重画视图。"""
        names = {}
        for phase in self.phase_table.phases():
            label = str(phase.get("label") or "")
            if label:
                names[label] = (str(phase.get("display_name") or ""),
                                str(phase.get("plot_name") or ""))
        for pset in (getattr(self.batch, "phase_set", None),
                     self._preview_phase_set):
            if pset is None:
                continue
            for phase in pset.phases:
                pair = names.get(phase.label)
                if pair is not None:
                    phase.display_name, phase.plot_name = pair
        self._draw_trends()
        self._draw_summary()
        self._draw_model_independent()
        self._draw_structure()
        self._draw_fit()

    def _save_scheme(self):
        phases = self.phase_table.phases()
        if not phases:
            self._set_status("相表为空，没有可保存的批处理设置")
            return
        start = str(dialog_style.last_dir(
            "insitu_scheme", Path.home() / "Data" / "XRD")
            / "insitu_scheme.json")
        name, _ = QFileDialog.getSaveFileName(
            self, "保存批处理设置", start, "批处理设置 (*.json);;所有文件 (*)")
        if not name:
            return
        dialog_style.remember_dir("insitu_scheme", name)
        path = Path(name)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        try:
            from xrd_toolkit.simulation.phase_set import (
                PhaseSet, save_phase_set, spec_from_path)
            specs = []
            for phase in phases:
                fields = {k: v for k, v in phase.items() if k != "path"}
                specs.append(spec_from_path(phase["path"], **fields))
            pset = PhaseSet(
                name=path.stem, phases=specs,
                policy=self._current_policy(), views=self._scheme_views,
                instrument=self._instrument_for_run(),
                adapter=self._scheme_adapter)
            save_phase_set(pset, path)
        except Exception as err:                    # noqa: BLE001
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "保存批处理设置失败", user_error_text(err))
            return
        self.phase_table.dirty = False
        self._add_scheme_item(path, name=path.stem, select=True)
        self._set_status(f"批处理设置已保存：{path}")
        _log(self.main, f"批处理设置已保存：{path}")

    def _load_scheme(self):
        start = str(dialog_style.last_dir(
            "insitu_scheme", Path.home() / "Data" / "XRD"))
        name, _ = QFileDialog.getOpenFileName(
            self, "载入批处理设置", start, "批处理设置 (*.json);;所有文件 (*)")
        if not name:
            return
        dialog_style.remember_dir("insitu_scheme", name)
        self._load_scheme_path(Path(name))

    def _load_scheme_path(self, path):
        self._pause_run("已暂停")
        try:
            from xrd_toolkit.simulation.phase_set import load_phase_set
            pset = load_phase_set(path)
        except Exception as err:                    # noqa: BLE001
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "载入批处理设置失败", user_error_text(err))
            return
        self._apply_phase_set(pset)
        self._add_scheme_item(Path(path), name=Path(path).stem, select=True)
        self.phase_table.dirty = False
        self._set_status(
            f"已载入批处理设置：{Path(path).name}（{len(pset.phases)} 相）")
        _log(self.main, f"批处理设置已载入：{path}")

    def _add_scheme_item(self, path, name=None, select=False):
        key = ("scheme", str(path))
        idx = self.preset_combo.findData(key)
        if idx < 0:
            self.preset_combo.addItem(str(name or Path(path).stem), key)
            idx = self.preset_combo.count() - 1
        if select:
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(idx)
            self.preset_combo.blockSignals(False)
            self._preset_index = idx

    def _choose_data(self):
        start = (self.data_dir if self._data_dir_set
                 else dialog_style.last_dir("insitu_data", Path.home()))
        chosen = QFileDialog.getExistingDirectory(
            self, "选择帧序列目录", str(start))
        if not chosen:
            return
        dialog_style.remember_dir("insitu_data", chosen)
        self.data_dir = Path(chosen)
        self._data_dir_set = True
        self._use_checked = False
        self._refresh_data_label()
        self._set_status(f"已选目录：{len(self.frames)} 帧")

    def _use_checked_frames(self):
        """帧来源改成文件栏里勾选的原始数据（按帧号排序）。

        2026-11-11 用户："原位用的文件夹，是不是也可以用文件栏的数据"——
        可以：只认原始图，同几何/同形状由引擎逐帧积分时自己把关；
        1D/处理产物不进这条批量（三相引擎要的是原始帧）。

        排序键与目录模式共用 frame_order_key（2026-12-21）：帧顺序
        决定种子链，两种入口必须得到同一份帧列表。
        """
        from xrd_toolkit.gui import sources as gui_sources
        picked = sorted(
            (Path(src.path) for src in gui_sources.checked_sources(self.main)
             if src.kind == gui_sources.RAW),
            key=self._frame_order_key)
        self._checked_frames = picked
        self._use_checked = True
        self._refresh_data_label()
        count = len(self.frames)
        if picked:
            self._set_status(f"用文件栏勾选的原始数据：{count} 帧")
            _log(self.main, f"序列批处理数据源：文件栏勾选 {count} 帧")
        else:
            self._set_status("文件栏里没有勾选原始数据（.tif）")

    def _choose_mask(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择掩膜文件",
            str(dialog_style.last_dir("insitu_mask", self.data_dir)),
            "掩膜 (*.mask.npz *.npy *.edf);;所有文件 (*)")
        if not path:
            return
        dialog_style.remember_dir("insitu_mask", path)
        self.mask_path = Path(path)
        self._refresh_mask_label()

    def _clear_mask(self):
        self.mask_path = None
        self._refresh_mask_label()

    def _choose_lab6(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择标样帧",
            str(dialog_style.last_dir("insitu_lab6", self.data_dir)),
            IMAGE_FILTER)
        if not path:
            return
        dialog_style.remember_dir("insitu_lab6", path)
        self.lab6_path = Path(path)
        self._refresh_instrument_label()

    def _choose_outdir(self):
        chosen = QFileDialog.getExistingDirectory(
            self, "选择输出目录",
            str(dialog_style.last_dir("insitu_outdir", self.outdir)))
        if not chosen:
            return
        dialog_style.remember_dir("insitu_outdir", chosen)
        self.outdir = Path(chosen)
        self.out_label.setText(str(self.outdir))

    # ── 运行 ────────────────────────────────────────────────
    def _start(self):
        if self._task is not None:
            self._set_status("上一轮还在跑，请稍候")
            return
        self._refresh_data_label()
        if not self.frames:
            self._set_status("先选一个包含原始图像的文件夹，或点 [用勾选的帧]")
            return
        phases = self.phase_table.phases()
        if not phases:
            self._set_status("相表是空的：先 [加 CIF…] 至少加一张相")
            return
        if not any(p.get("role") == ROLE_SAMPLE for p in phases):
            self._set_status("至少要有一相是「样品相」（不能全是参考相）")
            return
        if (self._scheme_instrument.mode == "lab6"
                and self.lab6_path is None):
            self._set_status("先选一张标样帧（用来定仪器峰形）")
            return
        self._stop = False
        self._index = 0
        self.batch = None
        self._batch_meta = {
            "data_dir": (str(self.data_dir)
                         if self._data_dir_set and not self._use_checked
                         else ""),
            "source": "checked" if self._use_checked else "folder",
            "mask": str(self.mask_path) if self.mask_path else "",
            "scheme": self._scheme_name,
            "phases": [str(p.get("path") or "") for p in phases],
            "lab6": str(self.lab6_path) if self.lab6_path else "",
        }
        self.table.setRowCount(0)
        self._set_table_columns(
            list(getattr(self._scheme_views, "table_columns", ()) or ()))
        self._clear_fit_view()
        self._mi_rows = None
        self._mi_len = -1
        self._appearances = [{}, {}, {}, {}, {}]   # 五视图各自的图外观
        if hasattr(self, "_zooms"):
            for ctrl in self._zooms:
                ctrl.clear_view()
        self.copy_report_btn.setEnabled(False)
        self.view_tabs.setCurrentIndex(0)
        self._draw_trends()
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.save_btn.setEnabled(False)
        self._show_progress(len(self.frames), 0)
        if self._scheme_instrument.mode == "lab6":
            self._set_status("准备中（读结构 + 标样定仪器）…")
        else:
            self._set_status("准备中（读结构 + 仪器基线）…")
        where = ("文件栏勾选" if self._use_checked else str(self.data_dir))
        _log(self.main, f"序列批处理：{where}（{len(self.frames)} 帧，"
                        f"批处理设置「{self._scheme_name}」）")
        if self.mask_path is None:
            hint = self._suggested_mask_path()
            if hint is not None:
                _log(self.main,
                     f"序列批处理：未选掩膜；{hint.name} 可用，建议选上"
                     "（热像素会明显抬高 Rwp）")

        task = None

        def done(batch):
            self.main._tasks.remove(task)
            self._task = None
            self.batch = batch
            self._on_prepared()

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            self._hide_progress()
            self._set_status(f"准备失败：{message}")
            _log(self.main, f"序列批处理准备失败：{message}")

        from dataclasses import asdict
        policy = self._current_policy()
        scheme = {
            "version": 2,
            "name": self._scheme_name,
            "adapter": self._scheme_adapter,
            "policy": asdict(policy),
            "views": asdict(self._scheme_views),
            "instrument": asdict(self._instrument_for_run()),
            "phases": phases,
        }
        task = BackgroundTask(
            _prepare_worker, self.main.config_name, scheme,
            (str(self.mask_path) if self.mask_path else None),
            getattr(self.main, "instrument_baseline", None),
            float(policy.max_rwp), int(policy.first_nfev),
            int(policy.frame_nfev), int(self.npt.value()),
            float(self.tth_min.value()), float(self.tth_max.value()),
            on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()

    def _on_prepared(self):
        self.outdir.mkdir(parents=True, exist_ok=True)
        # 列：方案指定了就用方案的顺序；没指定用通用紧凑列（2026-11-19：
        # 引擎 41 列全塞进表里太挤）；右键可以切回全部列。
        try:
            all_keys = list(self.batch.columns())
        except AttributeError:                 # 测试里的假 batch
            all_keys = []
        wanted = list(getattr(
            getattr(getattr(self.batch, "phase_set", None), "views", None),
            "table_columns", ()) or ())
        scheme_keys = ([k for k in wanted if k in all_keys] if all_keys
                       else wanted)
        phases = getattr(
            getattr(self.batch, "phase_set", None), "phases", ())
        auto = ([] if scheme_keys
                else compact_table_columns(all_keys, phases))
        self._all_keys = list(all_keys)
        self._compact_keys = scheme_keys or auto
        self._auto_compact = bool(auto)
        self._show_all_columns = False
        self._set_table_columns(self._compact_keys or all_keys,
                                compact=self._auto_compact)
        self._refresh_instrument_label()
        self._set_status("已就绪，开始逐帧精修…")
        self._start_next()

    def _start_next(self):
        if self._stop:
            self._finish("已停止")
            return
        if self._index >= len(self.frames):
            self._finish("完成")
            return
        path = self.frames[self._index]
        self._set_progress(self._index)   # 已完成帧数（本帧正在算）
        self._set_status(
            f"第 {self._index + 1}/{len(self.frames)} 帧：{path.name}")
        task = None

        def done(row):
            self.main._tasks.remove(task)
            self._task = None
            self._on_frame(row)

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self._set_status(f"第 {self._index + 1} 帧失败：{message}")
            _log(self.main, f"序列批处理第 {self._index + 1} 帧失败：{message}")
            self._finish("出错停止")

        task = BackgroundTask(
            self.batch.fit_frame, path, on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()

    def _on_frame(self, row):
        self._index += 1
        self._set_progress(self._index)
        self._append_row(row)
        # 任意新帧都会让模型无关缓存失效；趋势图始终跟着更新
        self._mi_rows = None
        self._mi_len = -1
        self._appearances = [{}, {}, {}, {}, {}]   # 五视图各自的图外观
        self._draw_trends()
        if self.view_tabs.currentIndex() != 0:
            self._refresh_active_view()
        self._write_csv()
        label = self._main_label()
        fraction = row.get(f"f_{label}", row.get("f_rich", float("nan")))
        weight = row.get(f"wt_{label}", row.get("wt_rich", float("nan")))
        self._set_status(
            f"第 {row['frame']}/{len(self.frames)} 帧：{row['status']}  "
            f"Rwp {_fmt(row['rwp'])}%  f_{label} {_fmt(fraction)}  "
            f"wt {_fmt(weight, 1)}%" + _start_suffix(row))
        self._start_next()

    def _stop_run(self):
        self._stop = True
        self.stop_btn.setEnabled(False)
        self._set_status("正在停止（当前帧算完后停）…")

    def _pause_run(self, reason="已暂停"):
        """暂停跑批（2026-11-18）：丢弃在途回调，界面立刻恢复可操作。

        换方案/载入方案时调用。已完成的帧先写一次 CSV——换方案会清表，
        但产物目录里留着这一轮的进度。正在跑的那一帧照常算完，结果丢弃
        （回调已清空），不会再往新相表里塞旧方案的行，也不会把界面卡在
        "停止按钮亮着但点不动"的状态。
        """
        task = self._task
        if task is None:
            return False
        self._task = None
        self._stop = False
        task.abandon()
        try:
            self.main._tasks.remove(task)   # 收尾回调已被丢弃，这里自己摘账
        except ValueError:
            pass
        wrote = bool(self.batch is not None and self.batch.rows)
        if wrote:
            self._write_csv()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._hide_progress()
        detail = "已完成的帧先写入 CSV" if wrote else "在途计算的结果丢弃"
        self._set_status(f"{reason}：{detail}")
        _log(self.main, f"序列批处理{reason}（换批处理设置）：{detail}")
        return True

    def _finish(self, reason):
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._task = None
        self._hide_progress()
        if self.batch is not None and self.batch.rows:
            self._write_csv()
            try:
                from xrd_toolkit.simulation.insitu import write_summary
                write_summary(self.outdir, self.batch.rows,
                              self.batch.mask is not None,
                              phase_set=self._phase_set())
            except OSError as err:                 # noqa: BLE001
                _log(self.main, f"摘要写入失败：{user_error_text(err)}")
        usable = (sum(1 for r in (self.batch.rows if self.batch else [])
                      if r.get("usable")))
        total = len(self.batch.rows) if self.batch else 0
        qc_bad = [r for r in (self.batch.rows if self.batch else [])
                  if r.get("qc_flag") and r.get("qc_flag") != "ok"]
        self.save_btn.setEnabled(total > 0)
        self._set_status(f"{reason}：{total} 帧，可用 {usable}/{total}")
        _log(self.main,
             f"序列批处理{reason}：{total} 帧，可用 {usable}/{total}")
        if qc_bad:
            counts = {}
            for row in qc_bad:
                flag = str(row.get("qc_flag"))
                counts[flag] = counts.get(flag, 0) + 1
            detail = ", ".join(f"{k} {v} 帧" for k, v in sorted(counts.items()))
            _log(self.main, f"帧体检：{len(qc_bad)} 帧异常（{detail}）"
                            "——已在 CSV / fit_summary.txt 里标记，"
                            "不会自动跳过")

    # ── 结果表与趋势图 ──────────────────────────────────────
    def _append_row(self, row):
        table = self.table
        i = table.rowCount()
        table.insertRow(i)
        status = str(row.get("status", ""))
        note = _dual_start_note(row)
        for col, key in enumerate(self._table_keys):
            item = QTableWidgetItem(_cell_text(key, row.get(key, "")))
            if key not in ("file", "status"):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if key == "status" and (status.startswith("error")
                                    or status.startswith("high_rwp")):
                theme.tone_item(item, "danger")
            elif key == "status" and status != "ok":
                theme.tone_item(item, "warn")
            if key == "status":
                tip = f"原始状态：{status}"
                if note:
                    tip += "\n" + note
                item.setToolTip(tip)
            elif key == "file":
                # 2026-12-03 用户："批处理的文件名也会显示不全"——「文件」
                # 列是 Stretch，列多/窗口窄时会被省略号截断；悬停看全名
                item.setToolTip(str(row.get("file", "") or ""))
            elif note and key == "rwp":
                item.setToolTip(note)
            table.setItem(i, col, item)
        table.scrollToBottom()

    # ── 五个视图：趋势 / 汇总 / 单帧拟合 / 峰窗 / 结构 ───────
    def _reset_zoom_for(self, ctrl):
        if ctrl.reset_view():
            self._set_status("已复原默认视野")

    def _on_view_changed(self, _index):
        self._refresh_active_view()

    def _active_fig(self):
        index = self.view_tabs.currentIndex()
        return [self.fig, self.summary_fig, self.fit_fig, self.mi_fig,
                self.structure_fig][max(0, min(4, index))]

    def _edit_appearance(self):
        """[画图工作台…]：跳到画图工作台编辑当前视图的图外观。"""
        from xrd_toolkit.gui.plot_workbench import open_external_figure
        index = max(0, min(4, self.view_tabs.currentIndex()))
        tab = self.view_tabs.tabText(index) or f"视图 {index + 1}"

        def _fig(i=index):
            return [self.fig, self.summary_fig, self.fit_fig,
                    self.mi_fig, self.structure_fig][i]

        def _apply(opts, i=index):
            self._appearances[i] = dict(opts or {})
            self._refresh_active_view()
            self._set_status("图外观已应用（导出当前图也用这套外观）")

        open_external_figure(
            self.main, f"external:insitu:{index}",
            f"序列批处理 · {tab}", _fig,
            lambda i=index: dict(self._appearances[i]), _apply,
            view_label="序列批处理工作台图")

    def _refresh_active_view(self):
        index = self.view_tabs.currentIndex()
        if index == 0:
            self._draw_trends()
        elif index == 1:
            self._draw_summary()
        elif index == 2:
            self._draw_fit()
        elif index == 3:
            self._draw_model_independent()
        else:
            self._draw_structure()

    def _phase_set(self):
        """视图用的方案：真实批次自带；没有就用手上这份预览。"""
        return (getattr(self.batch, "phase_set", None)
                or getattr(self, "_preview_phase_set", None))

    def _bragg_labels(self):
        """机器标签 → 图内显示名（布拉格刻度行用，2026-11-18）。"""
        labels = {}
        pset = self._phase_set()
        if pset is not None:
            for phase in pset.phases:
                labels[str(phase.label)] = phase.plot_label()
            return labels
        for phase in self.phase_table.phases():
            label = str(phase.get("label") or "")
            if not label:
                continue
            labels[label] = str(
                phase.get("plot_name") or phase.get("display_name")
                or label)
        return labels

    def _main_label(self):
        """结构精修相（第一条样品相）的标签：状态行/单帧标题用它。"""
        pset = self._phase_set()
        if pset is not None and pset.sample_phases():
            return pset.sample_phases()[0].label
        for phase in self.phase_table.phases():
            if phase.get("role") == ROLE_SAMPLE:
                return phase.get("label") or "phase"
        return "phase"

    def _draw_trends(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_trends)
        rows = (self.batch.rows if self.batch is not None else [])
        draw_multi_trends(self.fig, rows, self._phase_set())
        apply_figure_appearance(self.fig, self._appearances[0])
        self._zooms[0].after_redraw()
        self.canvas.draw_idle()

    def _draw_summary(self):
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_summary)
        rows = (self.batch.rows if self.batch is not None else [])
        draw_multi_summary(self.summary_fig, rows, self._phase_set())
        apply_figure_appearance(self.summary_fig, self._appearances[1])
        self._zooms[1].after_redraw()
        self.summary_canvas.draw_idle()

    def _sync_fraction_mode_combo(self):
        """方案里的 show_wt / 存在阈值 → 左栏控件（换方案/载方案/恢复时同步）。"""
        combo = getattr(self, "fraction_mode", None)
        if combo is None:
            return
        want = "wt" if getattr(self._scheme_views, "show_wt", False) else "f"
        index = combo.findData(want)
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, index))
        combo.blockSignals(False)
        spin = getattr(self, "presence_threshold", None)
        if spin is not None:
            from xrd_toolkit.simulation.insitu_multi_plots import (
                safe_presence_threshold)
            threshold = safe_presence_threshold(getattr(
                self._scheme_views, "presence_threshold", 0.20))
            pct = round(threshold * 100.0, 1)
            spin.blockSignals(True)
            spin.setValue(
                max(spin.minimum(), min(spin.maximum(), pct)))
            spin.blockSignals(False)

    def _on_presence_threshold_changed(self, value):
        """存在阈值（百分数）写回方案并立即重画；只改显示口径。"""
        threshold = max(0.0, min(1.0, float(value) / 100.0))
        self._scheme_views.presence_threshold = threshold
        for pset in (self._preview_phase_set,
                     getattr(self.batch, "phase_set", None)):
            views = getattr(pset, "views", None)
            if views is not None and hasattr(views, "presence_threshold"):
                views.presence_threshold = threshold
        self._draw_trends()
        self._draw_summary()
        self._set_status(
            f"相存在阈值：{float(value):g}%（随批处理设置保存）")

    def _on_fraction_mode_changed(self, _index):
        """切换 f / wt%：只改视图口径，不动任何拟合数值。"""
        use_wt = self.fraction_mode.currentData() == "wt"
        self._scheme_views.show_wt = use_wt
        for pset in (self._preview_phase_set,
                     getattr(self.batch, "phase_set", None)):
            views = getattr(pset, "views", None)
            if views is not None and hasattr(views, "show_wt"):
                views.show_wt = use_wt
        self._draw_trends()
        self._draw_summary()
        rows = (self.batch.rows if self.batch is not None else [])
        if use_wt and rows:
            from xrd_toolkit.simulation.insitu_multi_plots import (
                use_weight_fraction)
            if not use_weight_fraction(rows, self._phase_set()):
                self._set_status(
                    "分数显示：wt%（本批次没有可用 wt 列，图暂按 f 画）")
                return
        self._set_status(
            "分数显示已切换为 " + ("wt%" if use_wt else "相分数 f"))

    def _open_display_dialog(self):
        """选择显示图层 / 相 / 结构面板；只改 ViewConfig，不碰拟合。"""
        pset = self._phase_set()
        phases = list(getattr(pset, "phases", ()) or ())
        if not phases:
            phases = list(self.phase_table.phases())
        dialog = _DisplayDialog(self, self._scheme_views, phases)
        if dialog.exec() != QDialog.Accepted:
            return
        self._apply_display_values(dialog.values())
        self._set_status("显示设置已应用（随批处理设置保存）")

    def _apply_display_values(self, values):
        flags = values.get("flags") or {}
        hidden = tuple(values.get("hidden") or ())
        panels = tuple(values.get("panels") or ())
        targets = [self._scheme_views]
        for pset in (self._preview_phase_set,
                     getattr(self.batch, "phase_set", None)):
            views = getattr(pset, "views", None)
            if views is not None and all(views is not item
                                         for item in targets):
                targets.append(views)
        for views in targets:
            for key, value in flags.items():
                setattr(views, key, bool(value))
            views.hidden_phases = hidden
            views.structure_panels = panels
        self._draw_trends()
        self._draw_summary()
        self._draw_structure()

    def _toggle_result_table(self, hidden):
        box = getattr(self, "table_box", None)
        if box is None:
            return
        box.setVisible(not hidden)
        self.maximize_btn.setText("恢复结果表" if hidden else "放大图")

    def _fit_title(self):
        total = len(self.frames) or self._fit_frame
        label = getattr(self, "_fit_main_label", "phase")
        return (f"{self._fit_file} — frame {self._fit_frame}/{total}, "
                f"f_{label}={_fmt(self._fit_frich)}, "
                f"Rwp={self._fit_res.rwp:.2f}% ({self._fit_status})")

    def _draw_fit(self):
        from xrd_toolkit.simulation.plots import draw_fit
        self.fit_fig.clear()
        if self._fit_res is None:
            ax = self.fit_fig.add_subplot(111)
            ax.set_axis_off()
            ax.text(0.5, 0.55, "Single-frame fit", ha="center", va="center",
                    fontsize=15, color="#666666", transform=ax.transAxes)
            ax.text(0.5, 0.44, "Double-click a table row to see that frame",
                    ha="center", va="center", fontsize=10,
                    color="#888888", transform=ax.transAxes)
        else:
            draw_fit(self.fit_fig, self._fit_res, self._fit_title(),
                     bragg="auto", bragg_labels=self._bragg_labels())
        apply_figure_appearance(self.fit_fig, self._appearances[2])
        self._zooms[2].after_redraw()
        self.fit_canvas.draw_idle()

    def _draw_model_independent(self):
        """峰窗跟踪（原模型无关 (200) 检查的通用版）。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_window_tracker)
        rows = (self.batch.rows if self.batch is not None else [])
        draw_window_tracker(self.mi_fig, rows, self._phase_set())
        apply_figure_appearance(self.mi_fig, self._appearances[3])
        self._zooms[3].after_redraw()
        self.mi_canvas.draw_idle()

    def _draw_structure(self):
        """结构演化：Δa/Δc/ΔV + 每化学式单位体积 V/Z。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure)
        rows = (self.batch.rows if self.batch is not None else [])
        draw_multi_structure(self.structure_fig, rows, self._phase_set())
        apply_figure_appearance(self.structure_fig, self._appearances[4])
        self._zooms[4].after_redraw()
        self.structure_canvas.draw_idle()

    def _clear_fit_view(self):
        if hasattr(self, "_zooms"):
            self._zooms[2].clear_view()
        self._fit_frame = None
        self._fit_res = None
        self._fit_status = ""
        self._fit_file = ""
        self._fit_frich = float("nan")
        self.copy_report_btn.setEnabled(False)
        self._draw_fit()

    def _frame_entry(self, frame):
        if self.batch is None:
            return None
        # 快照：后台线程可能正往 fitted 追加当前帧
        for entry in list(self.batch.fitted):
            if entry[0] == frame:
                return entry
        return None

    def _show_frame_fit(self, frame):
        entry = self._frame_entry(frame)
        if entry is None:
            self._set_status(f"第 {frame} 帧没有拟合结果（看状态列）")
            return
        i, path, res, fraction, status = entry
        self._fit_frame = i
        self._fit_res = res
        self._fit_status = status
        self._fit_file = Path(path).name
        self._fit_frich = float(fraction)
        self._fit_main_label = self._main_label()
        if hasattr(self, "_zooms"):
            self._zooms[2].clear_view()
        self.copy_report_btn.setEnabled(True)
        self.view_tabs.setCurrentIndex(2)
        self._draw_fit()
        record = next((r for r in (self.batch.rows if self.batch else [])
                       if int(r.get("frame", -1)) == int(i)), {})
        self._set_status(
            f"第 {i} 帧：{status}  Rwp {res.rwp:.2f}%  "
            f"f_{self._fit_main_label} {_fmt(fraction)}"
            + _start_suffix(record))

    def _on_cell_double_clicked(self, row, _col):
        if self.batch is None or row < 0 or row >= len(self.batch.rows):
            return
        self._show_frame_fit(self.batch.rows[row]["frame"])

    def _copy_fit_report(self):
        if self._fit_res is None:
            self._set_status("先在表格里双击一帧")
            return
        QApplication.clipboard().setText(self._fit_res.report())
        self._set_status("已复制单帧拟合报告")
        _log(self.main, f"已复制第 {self._fit_frame} 帧拟合报告")

    # ── 导出与复制 ──────────────────────────────────────────
    @property
    def csv_path(self):
        return Path(self.outdir) / "insitu_fit.csv"

    def _write_csv(self):
        rows = (self.batch.rows if self.batch is not None else [])
        if not rows:
            return
        try:
            Path(self.outdir).mkdir(parents=True, exist_ok=True)
            with open(self.csv_path, "w", newline="",
                      encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
        except OSError as err:                     # noqa: BLE001
            _log(self.main, f"CSV 写入失败：{user_error_text(err)}")

    def _save_view(self):
        """按脚本同尺寸/同布局重画一张再存——画布会被 Qt 拉成窗口大小，
        直接存画布会得到低分辨率、挤在一起的图（2026-11-02 实测）。"""
        from xrd_toolkit.simulation.insitu_multi_plots import (
            draw_multi_structure, draw_multi_summary, draw_multi_trends,
            draw_window_tracker)
        from xrd_toolkit.simulation.plots import draw_fit

        index = self.view_tabs.currentIndex()
        if index == 0:
            if self.batch is None or not self.batch.rows:
                self._set_status("还没有趋势图")
                return
            fig = Figure(figsize=(11.0, 7.0))
            draw_multi_trends(fig, self.batch.rows, self._phase_set())
            apply_figure_appearance(fig, self._appearances[0])
            self._zooms[0].apply_to_figure(fig)
            name = "insitu_trends"
        elif index == 1:
            if self.batch is None or not self.batch.rows:
                self._set_status("还没有汇总图")
                return
            fig = Figure(figsize=(12.5, 8.0))
            draw_multi_summary(fig, self.batch.rows, self._phase_set())
            apply_figure_appearance(fig, self._appearances[1])
            self._zooms[1].apply_to_figure(fig)
            name = "insitu_summary"
        elif index == 2:
            if self._fit_res is None:
                self._set_status("先在表格里双击一帧")
                return
            fig = Figure(figsize=(11.5, 7.6))
            draw_fit(fig, self._fit_res, self._fit_title(), bragg="auto",
                     bragg_labels=self._bragg_labels())
            apply_figure_appearance(fig, self._appearances[2])
            self._zooms[2].apply_to_figure(fig)
            name = f"insitu_fit_frame_{self._fit_frame:03d}"
        elif index == 3:
            if self.batch is None or not self.batch.rows:
                self._set_status("还没有峰窗数据")
                return
            fig = Figure(figsize=(12.0, 8.0))
            draw_window_tracker(fig, self.batch.rows, self._phase_set())
            apply_figure_appearance(fig, self._appearances[3])
            self._zooms[3].apply_to_figure(fig)
            name = "insitu_peak_windows"
        else:
            if self.batch is None or not self.batch.rows:
                self._set_status("还没有结构数据")
                return
            fig = Figure(figsize=(12.5, 5.6))
            draw_multi_structure(fig, self.batch.rows, self._phase_set())
            apply_figure_appearance(fig, self._appearances[4])
            self._zooms[4].apply_to_figure(fig)
            name = "insitu_structure"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        saved = save_figure_with_options(
            self.main, fig, f"{name}_{stamp}", title="保存当前图",
            default_dir=self.outdir, on_edit=self._edit_appearance)
        if saved is not None:
            self._set_status(f"已保存 {saved.name}")

    def _table_tsv(self, selected_only=False):
        model = self.table.selectionModel()
        rows = (sorted({i.row() for i in model.selectedRows()})
                if selected_only and model is not None
                else list(range(self.table.rowCount())))
        lines = ["\t".join(
            (self.table.horizontalHeaderItem(col).text()
             if self.table.horizontalHeaderItem(col) is not None
             else str(col))
            for col in range(self.table.columnCount()))]
        for row in rows:
            values = []
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col)
                values.append(item.text() if item is not None else "")
            lines.append("\t".join(values))
        return "\n".join(lines)

    def _copy_table(self, selected_only=False):
        text = self._table_tsv(selected_only)
        n = max(0, len(text.splitlines()) - 1)
        if n == 0:
            self._set_status("结果表没有可复制的行")
            return 0
        QApplication.clipboard().setText(text)
        _log(self.main, f"已复制序列批处理结果 {n} 行")
        return n

    def _table_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            row = self.table.currentRow()
        frame = None
        if (self.batch is not None and 0 <= row < len(self.batch.rows)):
            frame = self.batch.rows[row]["frame"]
        has_fit = frame is not None and self._frame_entry(frame) is not None

        menu = QMenu(self.table)
        act_view = menu.addAction("查看这一帧拟合")
        act_save = menu.addAction("保存这一帧拟合图…")
        act_report = menu.addAction("复制这一帧报告")
        act_view.setEnabled(has_fit)
        act_save.setEnabled(has_fit)
        act_report.setEnabled(has_fit)
        menu.addSeparator()
        act_sel = menu.addAction("复制选中行")
        act_all = menu.addAction("复制全部")
        menu.addSeparator()
        act_cols = menu.addAction("诊断列（esd / 计时 / 起点）")
        act_cols.setCheckable(True)
        act_cols.setChecked(bool(self._show_all_columns))
        act_cols.setEnabled(bool(self._all_keys))
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is act_view:
            self._show_frame_fit(frame)
        elif chosen is act_save:
            self._show_frame_fit(frame)
            if self._fit_res is not None:
                self._save_view()
        elif chosen is act_report:
            self._show_frame_fit(frame)
            self._copy_fit_report()
        elif chosen is act_sel:
            self._copy_table(True)
        elif chosen is act_all:
            self._copy_table(False)
        elif chosen is act_cols:
            self._show_all_columns = bool(act_cols.isChecked())
            self._rebuild_table_columns()

    def _set_status(self, text):
        self.status.setText(text)

    # ── 帧进度条（2026-11-17）───────────────────────────────
    def _show_progress(self, total: int, value: int = 0) -> None:
        bar = getattr(self, "frame_progress", None)
        if bar is None:
            return
        bar.setRange(0, max(1, int(total)))
        bar.setValue(int(value))
        bar.setVisible(True)

    def _set_progress(self, value: int) -> None:
        bar = getattr(self, "frame_progress", None)
        if bar is not None and bar.isVisible():
            bar.setValue(int(value))

    def _hide_progress(self) -> None:
        bar = getattr(self, "frame_progress", None)
        if bar is not None:
            bar.setVisible(False)


def _scrollable_canvas(canvas, min_w, min_h):
    """画布放进滚动区并给最小尺寸：窗口小/分栏窄时滚动，不挤压文字。"""
    canvas.setMinimumSize(int(min_w), int(min_h))
    canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    area = QScrollArea()
    area.setObjectName("insitu_canvas_scroll")
    area.setFrameShape(QFrame.NoFrame)
    area.setWidgetResizable(True)
    area.setWidget(canvas)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    return area


def _labeled_row(text, widget):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(QLabel(text))
    row.addWidget(widget, 1)
    return row
