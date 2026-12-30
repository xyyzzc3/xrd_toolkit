"""物相筛选中央工作台（2026-10-30）。

打开方式：工具栏 [物相]。与 [掩膜]、[精修] 同一套中央 MDI 子窗口：
进入时收起参数坞和日志坞，退出只隐藏，曲线/相库/结果都留着。

流程：

    选一条 1D 曲线 → 选相库目录（默认内置精选相库）
    → [开始筛相]（后台线程：寻峰 → 对目录里每张 CIF 粗扫晶胞缩放打分）
    → 候选表按 score 排序；点一行看该相的理论峰位叠在观测曲线上
    → [送去精修] 把曲线和这张 CIF 带进精修工作台

打分与命令行 `scripts/analyze_pattern.py` 同源
（`simulation.phase_search`）：coverage × √purity，1 分制；
coverage 是观测峰被覆盖的比例，purity 是理论峰被匹配的比例；
晶胞缩放 0.96–1.05。

数据来源：选中 1D 面板的积分曲线（`last_tth` / `last_intensity`）。
寻峰参数在左栏：显著度（σ 倍数）与最小峰距；匹配容差是峰位允许偏差。
"""
import csv
import html
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget)

from xrd_toolkit import config, paths
from xrd_toolkit.gui import dialog_style
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.figure_appearance import (
    apply_figure_appearance, edit_figure_appearance)
from xrd_toolkit.gui.figure_zoom import (
    FigureZoomController, attach_canvas_nav)
from xrd_toolkit.gui.files.model import CURVE_FILTER
from xrd_toolkit.gui.files.open_figures import set_workbench_open
from xrd_toolkit.gui.panel_state import (
    _collect_geometry, _log, set_geometry)
from xrd_toolkit.gui.panel_widgets import _BelowCombo, _ElideLabel
from xrd_toolkit.gui.periodic_table import PeriodicTableDialog, sort_elements
from xrd_toolkit.gui.tasks import BackgroundTask, user_error_text
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.polish import GlassSplitter
from xrd_toolkit.gui.theme import section_header, set_role
from xrd_toolkit.services.curve_loader import (
    load_curve_file as _load_text_curve)
from xrd_toolkit.services.phase_info import describe_cif, format_cif_info
from xrd_toolkit.services.phase_verify import auto_peaks_for_candidate
from xrd_toolkit.simulation.plot_style import (
    INK, MUTED, polish_axes, polish_legend)

_OBS_COLOR = "#1f2933"
# 多相叠加时按选中顺序轮换；与精修图的布拉格刻度同一套色系
_PHASE_COLORS = ("#1f5fa8", "#e08a1e", "#2a9d8f", "#8e5aa8",
                 "#c0392b", "#16a085", "#7f8c8d", "#d35400")


@dataclass
class PhaseRow:
    """候选相的一行结果（只带画图需要的数组，不把结构对象带过线程）。"""
    path: Path
    score: float                 # 界面用：本张图第一名归一化为 1
    scale: float
    coverage: float
    purity: float
    tth: np.ndarray
    intensity: np.ndarray
    zero_deg: float | None = None  # None = 还没按此相单独估零位
    raw_score: float = 0.0       # 纯峰位分（coverage × √purity）
    chemistry_factor: float = 1.0
    required_hit: float = 1.0
    required_total: int = 0
    missing: tuple = ()
    # 2026-11-14：峰位精修晶胞之后，用精修晶胞+零位重算的理论峰位（只改
    # 叠图显示，不改 score/scale/CIF）。None = 还没精修，画筛相那份。
    refined_tth: np.ndarray = None
    refined_intensity: np.ndarray = None
    refined_note: str = ""
    # 2026-11-17：按"一定有 / 可能有"两态元素的标注（"含 Al" /
    # "可能为衬底/杂质"）；空 = 不标。只影响解读，不影响排序。
    note: str = ""


@dataclass(frozen=True)
class NearMissRow:
    """被"样品元素"表误删的相近相（不画理论峰，只提示）。

    2026-11-16 用户反馈：元素表漏了 Mn 时 LMFP 相被静默删掉，顶上来的
    Fe 系相看起来"永远是 LiFePO4"。这里带上的 score 是照样打分的结果，
    用来判断"它其实比当前最佳还高"。
    """
    name: str
    score: float                 # 相对分（本张图第一名=1）
    coverage: float
    purity: float
    extra: tuple
    raw_score: float = 0.0


def _format_hkl_short(hkl) -> str:
    try:
        vals = [int(round(float(v))) for v in list(hkl)[:3]]
    except Exception:                              # noqa: BLE001
        return ""
    if len(vals) < 3:
        return ""
    if any(v < 0 for v in vals) or any(abs(v) > 9 for v in vals):
        return "(" + " ".join(str(v) for v in vals) + ")"
    return "(" + "".join(str(v) for v in vals) + ")"


def _parse_peak_text(text):
    """把“1.2, 2.3 3.4”这类手输峰位解析成 float 数组；坏项忽略。"""
    values = []
    for chunk in str(text or "").replace("，", ",").replace(
            "；", ",").replace(";", ",").split():
        for part in chunk.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                values.append(float(part))
            except ValueError:
                continue
    return np.asarray(sorted(set(values)), dtype=float)


LOW_ABS_SCORE_WARN = 0.20     # 绝对分偏低：橙/黄色提醒
LOW_ABS_SCORE_DANGER = 0.08   # 绝对分很低：红色强提醒
LOW_COVERAGE_WARN = 0.15
LOW_PURITY_WARN = 0.10


def _abs_score_tone(raw) -> str:
    """绝对分（coverage × √purity）的提示级别：'' / 'warn' / 'danger'。"""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return ""
    if value < LOW_ABS_SCORE_DANGER:
        return "danger"
    if value < LOW_ABS_SCORE_WARN:
        return "warn"
    return ""


def _confidence_alert(best) -> tuple[str, str]:
    """最佳候选的可靠性提示与颜色级别（('', '') 表示无警告）。

    保留原有的低覆盖 / 低纯度警告；另按绝对分（纯峰位分）分两档：
    < 0.20 黄色提醒（疑似），< 0.08 红色强提醒（结果很不可靠）。
    回调对象可以是 PhaseRow（raw_score）或 PhaseMatch（peak_score）。
    """
    if best is None:
        return "", ""
    reasons = []
    danger = False
    raw = getattr(best, "raw_score", None)
    if raw is None:
        raw = getattr(best, "peak_score", None)
    if raw is not None:
        try:
            raw_f = float(raw)
        except (TypeError, ValueError):
            raw_f = None
        if raw_f is not None:
            if raw_f < LOW_ABS_SCORE_DANGER:
                danger = True
                reasons.append(
                    f"⚠ 绝对分很低：coverage×√purity 仅 {raw_f:.3f}，"
                    "结果很不可靠，只能当线索；建议重新选峰、校准 2θ "
                    "或换相库后再确认。")
            elif raw_f < LOW_ABS_SCORE_WARN:
                reasons.append(
                    f"⚠ 绝对分偏低：coverage×√purity 仅 {raw_f:.3f}，"
                    "匹配置信度低，只能算疑似；建议核对峰位、化学元素"
                    "与 2θ 校准。")
    cov = float(best.coverage)
    pur = float(best.purity)
    if cov < LOW_COVERAGE_WARN:
        reasons.append(
            f"⚠ 低覆盖：只有 {cov * 100:.0f}% 的观测峰被解释；"
            "相对分 1.000 不代表识别成功，候选只能算疑似。"
            "峰高不参与打分，某根峰异常强时还可能是择优取向/粗颗粒。")
    if pur < LOW_PURITY_WARN:
        reasons.append(
            f"⚠ 低纯度：{pur * 100:.0f}% 的理论峰未被观测到；"
            "晶胞/相可能不完全匹配，建议换相库或先做 2θ 校准。")
    note = "  ".join(reasons)
    tone = "danger" if danger else ("warn" if note else "")
    return note, tone


def _confidence_note(best) -> str:
    """相对分 1.000 不代表识别成功：给一句可靠性警告（无则空串）。"""
    return _confidence_alert(best)[0]


def _chem_text(row) -> str:
    """候选表的化学列文字：满足数/必需数 + 缺失元素。"""
    if not getattr(row, "required_total", 0):
        return "—"
    chem = (f"{int(round(row.required_hit * row.required_total))}"
            f"/{row.required_total}")
    if row.missing:
        chem += " 缺 " + " ".join(row.missing)
    return chem


def _element_note(have, required, possible) -> str:
    """按两态元素给候选相写一句标注（空 = 不标）。

    资格由并集决定（见 `screen_phases_report`）；这里只做解读：
      * 相里一个"一定有"元素都不含 → 可能是衬底/杂质（如纯 Al）；
      * 用到了"可能有"里的元素 → 标出"含 X"（如衬底元素出现在相里）。
    只影响显示，不改分数/排序。
    """
    required = set(required)
    possible = set(possible)
    if required and not (set(have) & required):
        return "可能为衬底/杂质"
    used = set(have) & possible
    if used:
        return "含 " + " ".join(sort_elements(used))
    return ""


def _screen_worker(tth, y, lib, elements, wavelength, tol,
                   prominence, min_distance, skip_names=None,
                   required="", possible="", progress=None,
                   strict_required=False, tmin=0.0, manual_peaks=None):
    """后台线程：寻峰 → 对相库打分 → 返回每相的理论峰位。

    不碰界面控件。pymatgen 是可选依赖，缺了要保留它自己的安装提示，
    所以 ImportError 转成 RuntimeError（否则会被当成内部 bug 包装掉）。
    skip_names 是"不参与主相候选"的第二相文件名（预设给的）。
    elements = 一定有 + 可能有的并集（筛选资格）；required/possible
    只用于给每个候选写 `note`（见 `_element_note`）。
    progress(done, total, label)：引擎每读完/打完一张 CIF 调一次
    （2026-11-17 进度条）；它只是写一个共享 dict，不碰 Qt。

    寻峰交给 `phase_search.observed_peaks`：按裁剪区间（NaN）分段、
    显著度按界面给的 kσ、只留最强 20 根。见那里的注释——用全局最大残差
    当阈值下限会让"挖没挖坏点峰"改变整个峰表（2026-11-16 用户反馈）。

    返回值第 4 项是"被样品元素表排除的相近相"（`NearMissRow` 列表）：
    元素表是白名单，漏写一个 Mn 就会把真相相静默删掉；这些"只多出几个
    元素"的相照样打分带回来，让界面能提示"元素表可能漏了元素"。
    """
    try:
        from xrd_toolkit.simulation import phase_search as ps
    except ImportError as err:
        raise RuntimeError(str(err)) from err

    tth = np.asarray(tth, dtype=float)
    y = np.asarray(y, dtype=float)
    good = np.isfinite(tth) & np.isfinite(y)
    if int(good.sum()) < 20:
        raise RuntimeError("这条曲线的有效点太少，无法筛相")
    if manual_peaks is not None and len(manual_peaks):
        obs_t = np.asarray(sorted(set(float(v) for v in manual_peaks)),
                           dtype=float)
        obs_t = obs_t[np.isfinite(obs_t)]
    else:
        obs_t = ps.observed_peaks(
            tth, y, prominence=float(prominence),
            min_distance=float(min_distance))
    if float(tmin) > 0:
        obs_t = obs_t[obs_t >= float(tmin)]
    if obs_t.size < 3:
        raise RuntimeError(
            "自动寻峰只识别到少于 3 根观测峰，无法筛相"
            "（降低显著度/低角截止，或在「手动峰位」里填峰位）")

    lam = float(wavelength)
    tmin, tmax = float(tth[good].min()), float(tth[good].max())
    matches, near = ps.screen_phases_report(
        obs_t, lib, lam, tmin, tmax, 0.0, elements=elements,
        tol=float(tol), skip_names=skip_names, on_progress=progress,
        required=required, strict_required=bool(strict_required))
    # 拿最佳候选估一个全局 2θ 零位，只用于叠图/后续输出——不重新跑一遍
    # 全库打分：零位主要影响"看起来贴不贴"，排序仍是零位 0 下的结果；
    # 重打分会让大库筛相变慢一倍（2026-11-11 实测小库都跑超 30 s）。
    zero = 0.0
    if matches:
        zero = ps.estimate_zero(
            obs_t, matches[0].structure, lam, tmin, tmax,
            scale=matches[0].scale)
    required_set = ps._element_set(required)
    possible_set = ps._element_set(possible)
    # 界面显示相对分：本张图最高候选 = 1.000。真实主相的绝对
    # coverage×√purity 往往只有 0.4–0.6，直接显示会让人误以为
    # “识别得很差”；绝对分保留在 raw_score / CSV / 报告里。
    top_raw = float(matches[0].score) if matches else 0.0
    scale_display = (1.0 / top_raw) if top_raw > 0 else 1.0
    rows = []
    for _index, match in enumerate(matches):
        d0, inten = ps.reflection_data(match.structure, lam, tmin, tmax)
        sticks_t, sticks_i = ps.scaled_positions(
            d0, inten, lam, match.scale, zero)
        have = {el.symbol for el in match.structure.composition.elements}
        rows.append(PhaseRow(
            match.path, match.score * scale_display, match.scale,
            match.coverage, match.purity,
            np.asarray(sticks_t, dtype=float),
            np.asarray(sticks_i, dtype=float),
            zero_deg=None,
            raw_score=match.peak_score,
            chemistry_factor=match.chemistry_factor,
            required_hit=match.required_hit,
            required_total=len(required_set),
            missing=match.missing,
            note=_element_note(have, required_set, possible_set)))
    near_rows = [NearMissRow(m.path.stem, m.score * scale_display,
                             m.coverage, m.purity, tuple(m.extra),
                             raw_score=m.score) for m in near]
    return obs_t, rows, zero, near_rows


def _batch_screen_worker(payloads, lib, elements, wavelength, tol,
                         prominence, min_distance, tmin,
                         required="", possible="",
                         strict_required=False):
    """后台线程：对多条 1D 曲线逐条筛相，返回每条一行。"""
    try:
        from xrd_toolkit.simulation import phase_search as ps
    except ImportError as err:
        raise RuntimeError(str(err)) from err
    lam = float(wavelength)
    out = []
    for label, tth, y in payloads:
        tth = np.asarray(tth, dtype=float)
        y = np.asarray(y, dtype=float)
        good = np.isfinite(tth) & np.isfinite(y)
        row = {"curve": str(label), "phase": "", "score": "",
               "coverage": "", "purity": "", "warning": "",
               "top3": "", "error": ""}
        try:
            if int(good.sum()) < 20:
                raise RuntimeError("有效点太少")
            obs_t = ps.observed_peaks(
                tth, y, prominence=float(prominence),
                min_distance=float(min_distance))
            if float(tmin) > 0:
                obs_t = obs_t[obs_t >= float(tmin)]
            if obs_t.size < 3:
                raise RuntimeError("观测峰少于 3 根")
            lo, hi = float(tth[good].min()), float(tth[good].max())
            matches, _near = ps.screen_phases_report(
                obs_t, lib, lam, lo, hi, 0.0, elements=elements,
                tol=float(tol), required=required,
                strict_required=bool(strict_required))
            if not matches:
                raise RuntimeError("没有候选相能匹配观测峰")
            best = matches[0]
            row.update({
                "phase": best.path.stem,
                "score": f"{best.score:.4f}",
                "coverage": f"{best.coverage:.3f}",
                "purity": f"{best.purity:.3f}",
                "warning": _confidence_note(best),
                "top3": "; ".join(
                    f"{m.path.stem} ({m.coverage:.2f}/{m.purity:.2f})"
                    for m in matches[:3]),
            })
        except Exception as err:                  # noqa: BLE001
            row["error"] = str(err)
        out.append(row)
    return out


def _residual_worker(tth, y, lib, main_path, zero, tol, sigma_n,
                     min_distance, tmin=0.0, wavelength=1.5406,
                     kalpha2_lam=None):
    """后台线程：扣主相后对剩余峰再筛（纯逻辑在 services 里）。"""
    from xrd_toolkit.services.residual_phase_id import run_residual_screen
    return run_residual_screen(
        tth, y, lib, main_path, wavelength=float(wavelength),
        zero=zero, tol=float(tol), sigma_n=float(sigma_n),
        min_distance=float(min_distance), tmin=float(tmin),
        main_scale=1.0, top=8, kalpha2_lam=kalpha2_lam)


def _cif_identity(path) -> str:
    """CIF 路径归一（用于去重/排除主相；相对路径与软链接同一份）。"""
    text = str(path or "").strip()
    if not text:
        return ""
    try:
        resolved = Path(text).expanduser().resolve()
    except OSError:
        resolved = Path(text).expanduser().absolute()
    return os.path.normcase(str(resolved))


def _same_cif_path(a, b) -> bool:
    return _cif_identity(a) == _cif_identity(b)


def _row_cif_path(row) -> Path:
    """候选行（或直接路径）→ 展开用户目录后的 CIF 路径。"""
    return Path(str(getattr(row, "path", row))).expanduser()


class _MultiSendDialog(QDialog):
    """物相多选送入精修的确认框：主相下拉 + 其他相勾选列表。"""

    def __init__(self, rows, current_row=None, parent=None,
                 default_lebail=True):
        super().__init__(parent)
        self.resize(660, 400)
        dialog_style.prepare_dialog(self, title="多相送去精修", modal=True)
        self._rows = list(rows or [])
        self._extra_indexes = []
        self._updating = False
        self._default_mode = "Le Bail" if default_lebail else "结构因子"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.hint_label = QLabel(
            "主相作为精修工作台的主结构；勾选的其他相会追加到「其他相"
            f"（多相）」列表（默认强度来源：{self._default_mode}，进入后"
            "可在精修工作台 [其他相（多相）…] 逐相改选项）。精修工作台"
            "已有的其他相会保留，重复的会跳过。")
        self.hint_label.setWordWrap(True)
        theme.hint(self.hint_label)
        lay.addWidget(self.hint_label)
        main_row = QHBoxLayout()
        main_row.addWidget(QLabel("主相"))
        self.main_combo = QComboBox()
        for idx, row in enumerate(self._rows):
            path = _row_cif_path(row)
            score = float(getattr(row, "score", 0.0) or 0.0)
            raw_score = float(getattr(row, "raw_score", 0.0) or 0.0)
            self.main_combo.addItem(
                f"{path.stem}  相对 {score:.3f} · "
                f"绝对 {raw_score:.3f}", idx)
            self.main_combo.setItemData(idx, str(path), Qt.ToolTipRole)
        self.main_combo.currentIndexChanged.connect(
            self._rebuild_extra_table)
        main_row.addWidget(self.main_combo, 1)
        lay.addLayout(main_row)
        lay.addWidget(QLabel("勾选要作为其他相带入的候选"))
        self.extra_table = QTableWidget(0, 4)
        self.extra_table.setHorizontalHeaderLabels(
            ["其他相", "相对分", "绝对分", "备注"])
        self.extra_table.verticalHeader().setVisible(False)
        self.extra_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.extra_table.setSelectionBehavior(
            QAbstractItemView.SelectRows)
        self.extra_table.setSelectionMode(
            QAbstractItemView.SingleSelection)
        self.extra_table.setAlternatingRowColors(True)
        self.extra_table.setShowGrid(False)
        self.extra_table.setFrameShape(QFrame.NoFrame)
        header = self.extra_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.extra_table.itemChanged.connect(self._update_ok_state)
        lay.addWidget(self.extra_table, 1)
        self.note_label = QLabel("")
        self.note_label.setWordWrap(True)
        theme.hint(self.note_label)
        lay.addWidget(self.note_label)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok_button = self.button_box.button(QDialogButtonBox.Ok)
        self.cancel_button = self.button_box.button(QDialogButtonBox.Cancel)
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        lay.addWidget(self.button_box)
        dialog_style.style_button_box(
            self.button_box, accept_text="送入精修", cancel_text="取消")

        default_index = 0
        if current_row is not None:
            for idx, row in enumerate(self._rows):
                if row is current_row:
                    default_index = idx
                    break
            else:
                for idx, row in enumerate(self._rows):
                    if _same_cif_path(_row_cif_path(row),
                                      _row_cif_path(current_row)):
                        default_index = idx
                        break
        self.main_combo.blockSignals(True)
        self.main_combo.setCurrentIndex(default_index)
        self.main_combo.blockSignals(False)
        self._rebuild_extra_table()

    def _rebuild_extra_table(self, *_args):
        """主相变了就刷新其他相列表（其余已选行默认全勾）。"""
        if self._updating:
            return
        self._updating = True
        self.extra_table.blockSignals(True)
        self.extra_table.setRowCount(0)
        main_idx = self.main_combo.currentIndex()
        self._extra_indexes = []
        for idx, row in enumerate(self._rows):
            if idx == main_idx:
                continue
            table_row = self.extra_table.rowCount()
            self.extra_table.insertRow(table_row)
            path = _row_cif_path(row)
            item = QTableWidgetItem(path.stem)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            item.setData(Qt.UserRole, idx)
            item.setToolTip(str(path))
            self.extra_table.setItem(table_row, 0, item)
            score = float(getattr(row, "score", 0.0) or 0.0)
            raw_score = float(getattr(row, "raw_score", 0.0) or 0.0)
            for col, text in (
                    (1, f"{score:.3f}"),
                    (2, f"{raw_score:.3f}"),
                    (3, str(getattr(row, "note", "") or ""))):
                cell = QTableWidgetItem(text)
                if col in (1, 2):
                    cell.setTextAlignment(
                        Qt.AlignRight | Qt.AlignVCenter)
                elif text:
                    cell.setToolTip(text)
                self.extra_table.setItem(table_row, col, cell)
            self._extra_indexes.append(idx)
        self.extra_table.blockSignals(False)
        self._updating = False
        self._update_ok_state()

    def main_row(self):
        idx = self.main_combo.currentData()
        if idx is None:
            return None
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            return None
        if 0 <= idx < len(self._rows):
            return self._rows[idx]
        return None

    def extra_rows(self) -> list:
        rows = []
        for table_row, idx in enumerate(self._extra_indexes):
            item = self.extra_table.item(table_row, 0)
            if (item is not None and item.checkState() == Qt.Checked
                    and 0 <= idx < len(self._rows)):
                rows.append(self._rows[idx])
        return rows

    def _update_ok_state(self, *_args):
        if self._updating:
            return
        main = self.main_row()
        extras = self.extra_rows()
        self.ok_button.setEnabled(main is not None and bool(extras))
        main_name = (_row_cif_path(main).stem
                     if main is not None else "—")
        if not self._extra_indexes:
            text = ("没有其他候选可选；请取消后在候选表多选至少两个相。")
        elif not extras:
            text = "至少勾选一个其他相；只送主相请用 [送去精修]。"
        else:
            names = "、".join(_row_cif_path(row).stem for row in extras)
            text = (f"将送入精修：主相 {main_name} + 其他相 {names}"
                    f"（默认 {self._default_mode}）。")
        self.note_label.setText(text)


class PhaseWorkbench(QWidget):
    """物相筛选工作台的界面与流程。"""

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("phase_workbench")

        # 物相页自己的相库默认内置精选库（不再从项目配置读取）
        self.lib_dir = paths.phase_library_dir()
        self._pending_second = ""
        self.rows = []
        self.near = []
        self.curve = None
        self.obs_t = None
        self._zero_used = None
        self._task = None
        self._loaded_curves = {}       # {"file:路径": {"tth", "intensity", "label"}}
        self._product_sources = {}     # {"product:ID": Source}（文件栏 1D 产物）
        self._last_wavelength = None
        self._auto_peak_zero = None
        self._auto_peak_row = None
        self._appearance = {}          # 工作台图外观（图外观…）
        self._refine_k_user = False
        self._refine_k_setting = False
        self._tolerance_user = False
        self._tolerance_setting = False

        self._build_ui()
        theme.normalize_workbench_buttons(self)
        # 筛相进度：worker 只写这个 dict，GUI 用定时器读（后台线程不碰 Qt）
        self._screen_progress_state = {}
        self._screen_timer = QTimer(self)
        self._screen_timer.setInterval(100)
        self._screen_timer.timeout.connect(self._poll_screen_progress)
        self.refresh_curves()
        self._refresh_lib_label()
        self._refresh_wavelength_note()
        legacy = getattr(main_window, "_legacy_phase_defaults", None)
        if isinstance(legacy, dict):
            try:
                delattr(main_window, "_legacy_phase_defaults")
            except AttributeError:
                pass
            self.apply_legacy_defaults(legacy)

    # ── 页面自己的筛选设置 ───────────────────────────────────
    def _second_phase_cif(self):
        combo = getattr(self, "second_combo", None)
        return str(combo.currentData() or "").strip() if combo else ""

    def _refresh_second_combo(self, cifs=None):
        combo = getattr(self, "second_combo", None)
        if combo is None:
            return
        keep = str(self._pending_second
                   or combo.currentData() or "").strip()
        self._pending_second = ""
        if cifs is None:
            try:
                cifs = sorted(p.name for p in self.lib_dir.glob("*.cif"))
            except OSError:
                cifs = []
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("（无）", "")
        for name in cifs:
            combo.addItem(name, name)
        idx = combo.findData(keep) if keep else 0
        if keep and idx < 0:
            combo.addItem(keep, keep)
            idx = combo.count() - 1
        combo.setCurrentIndex(max(0, idx))
        combo.blockSignals(False)

    def _on_second_phase_changed(self, *_args):
        second = self._second_phase_cif()
        self._refresh_lib_label()
        self._set_status(
            f"第二相：{second}（不参与主相候选）" if second
            else "未指定第二相（相库里全部 CIF 都参与主相候选）")

    def _element_texts(self) -> tuple:
        """界面上两组元素的文本（一定有, 可能有）。"""
        return (self.elements_edit.text().strip(),
                self.elements_possible_edit.text().strip())

    def _elements_union_text(self) -> str:
        """两组的并集（给筛相引擎用）。"""
        required, possible = self._element_texts()
        seen = []
        for chunk in (required, possible):
            for symbol in re.split(r"[,\s]+", chunk):
                symbol = symbol.strip()
                if symbol and symbol not in seen:
                    seen.append(symbol)
        return " ".join(seen)

    def _on_tolerance_changed(self, _value):
        if not self._tolerance_setting:
            self._tolerance_user = True

    def reset_scene_overrides(self):
        """切场景 / 恢复默认设置：清掉用户手改旗标，容差与位移 k 回到
        当前场景/几何的默认值（2026-12-16）。"""
        self._tolerance_user = False
        self._refine_k_user = False
        self._refresh_wavelength_note()

    def _sync_tolerance_default(self):
        """实验室靶材默认 0.10°，同步辐射保留 0.04°；用户改过就不动。"""
        if self._tolerance_user:
            return
        try:
            lam = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError, ValueError):
            lam = 1.5406
        target = 0.10 if np.isfinite(lam) and lam >= 1.0 else 0.04
        if abs(float(self.tolerance.value()) - target) < 1e-9:
            return
        self._tolerance_setting = True
        self.tolerance.setValue(target)
        self._tolerance_setting = False

    def _on_manual_peaks_changed(self, _text):
        """手动峰位一变，自动找峰估的初始零位就不能再沿用。"""
        self._auto_peak_zero = None
        self._auto_peak_row = None

    def _on_refine_k_toggled(self, _on):
        if not self._refine_k_setting:
            self._refine_k_user = True

    def _sync_refine_k(self):
        """实验室靶材默认勾上样品位移；同步辐射/未知几何禁用。"""
        try:
            lam = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError, ValueError):
            lam = 0.0
        lab = np.isfinite(lam) and lam >= 1.0
        chk = getattr(self, "refine_k_chk", None)
        if chk is None:
            return
        self._refine_k_setting = True
        self.refine_k_chk.setEnabled(bool(lab))
        if not lab:
            self.refine_k_chk.setChecked(False)
        elif not self._refine_k_user:
            self.refine_k_chk.setChecked(True)
        self._refine_k_setting = False

    def _target_kalpha2(self):
        """当前几何靶材的 Kα1/Kα2（Å）；同步辐射/自定义返回 None。"""
        entry = config.CONFIGS.get(
            str(getattr(self.main, "config_name", "") or ""))
        k1, k2, _kb = config.anode_wavelengths(entry)
        if k1 is None or k2 is None:
            return None
        return (float(k1), float(k2))

    def elements_summary(self) -> str:
        """报告/日志用的一句话：一定有 …；可能有 …（都空 = 不限）。"""
        required, possible = self._element_texts()
        if not required and not possible:
            return "不限"
        return (f"一定有 {required or '—'}；可能有 {possible or '—'}")

    def apply_legacy_defaults(self, defaults):
        """把旧版项目方案里的物相设置导进本页（迁移用；不做一键切换）。"""
        defaults = dict(defaults or {})
        raw_lib = str(defaults.get("phase_library") or "").strip()
        lib = Path(raw_lib).expanduser() if raw_lib else None
        if lib is not None and lib.is_dir():
            self.lib_dir = lib
        else:
            self.lib_dir = paths.phase_library_dir()
        self.elements_edit.setText(str(defaults.get("required") or ""))
        self.elements_possible_edit.setText(
            str(defaults.get("possible") or ""))
        self._pending_second = str(defaults.get("second_phase_cif") or "")
        self._clear_screen_results()
        self._refresh_lib_label()
        self._refresh_wavelength_note()
        status = f"已导入旧方案：物相设置（相库 {self.lib_dir.name}）"
        if raw_lib and not (lib is not None and lib.is_dir()):
            status += f"（原相库 {raw_lib} 不存在，先用默认）"
        self._set_status(status)

    def _refresh_lib_label(self):
        try:
            cifs = sorted(self.lib_dir.glob("*.cif"))
        except OSError:
            cifs = []
        self._refresh_second_combo([p.name for p in cifs])
        if cifs:
            second = self._second_phase_cif()
            tail = (f"，第二相 {second} 排除"
                    if second and any(p.name == second for p in cifs) else "")
            text = f"{self.lib_dir.name}（{len(cifs)} 张 CIF{tail}）"
        else:
            text = f"{self.lib_dir}（没有 CIF）"
        self.lib_label.setText(text)
        self.lib_label.setToolTip(f"{text}\n{self.lib_dir}")
        try:
            builtin = (Path(self.lib_dir).resolve()
                       == paths.phase_library_dir().resolve())
        except OSError:
            builtin = False
        hint = getattr(self, "lib_hint", None)
        if hint is not None:
            hint.setVisible(bool(builtin))

    def _refresh_geometry_combo(self):
        """物相页里的几何下拉跟随 window.config_name。"""
        combo = getattr(self, "geometry_combo", None)
        if combo is None:
            return
        key = str(getattr(self.main, "config_name", "") or "")
        combo.blockSignals(True)
        idx = combo.findData(key) if key else -1
        if idx >= 0 and combo.currentIndex() != idx:
            combo.setCurrentIndex(idx)
        combo.blockSignals(False)
        if idx >= 0:
            combo.setToolTip(
                f"当前几何：{combo.itemText(idx)}\n"
                "普通 Cu 靶选 cu_lab_1d（1.5406 Å）；同步辐射 1D 选对应几何")

    def _clear_screen_results(self) -> None:
        """几何/波长变了：旧候选按旧 λ 算的，必须清掉重筛。"""
        self.rows = []
        self.near = []
        self.obs_t = None
        self.table.setRowCount(0)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self.export_btn.setEnabled(True)
        self._clear_residual_note()
        self._clear_quality_hint()
        self._clear_phase_info()
        self.best_label.setText("还没有筛相")
        self.best_label.setToolTip("")
        theme.hint(self.best_label)
        self.near_label.clear()
        self.near_label.setVisible(False)
        if self.curve is not None:
            self._draw(self.curve, [])
        else:
            self._draw_placeholder()

    def _on_phase_geometry_changed(self, _index):
        key = str(self.geometry_combo.currentData() or "")
        if not key or key == str(getattr(self.main, "config_name", "")):
            self._refresh_wavelength_note()
            return
        set_geometry(self.main, key)
        self._refresh_wavelength_note()
        self._clear_screen_results()
        self._set_status(f"几何切换为 {key}；请重新筛相")
        _log(self.main, f"物相工作台切换几何：{key}（旧候选已清空）")

    def _refresh_wavelength_note(self):
        """常显当前几何的波长；普通 1D 不校准，但 λ 必须选对。"""
        self._refresh_geometry_combo()
        self._sync_tolerance_default()
        self._sync_refine_k()
        try:
            geom = _collect_geometry(self.main)
            lam = float(geom["wavelength_m"]) * 1e10
            if not np.isfinite(lam) or lam <= 0:
                raise KeyError("wavelength_m")
        except (KeyError, TypeError, ValueError):
            self.wavelength_label.setText(
                "⚠ 当前几何没有波长：在参数栏顶部「几何」里选一条"
                "（普通 Cu 靶选 cu_lab_1d）")
            theme.tone(self.wavelength_label, "danger")
            self.wavelength_label.setToolTip(
                "外部 1D 曲线自带 2θ，但没有波长元数据；物相/精修必须"
                "选对几何配置的 λ")
            return
        name = str(getattr(self.main, "config_name", "") or "—")
        text = f"波长 λ = {lam:.4f} Å（几何 {name}）"
        warn_style = False
        # 普通 1D 最常踩的坑：默认几何还是同步辐射 λ=0.1223 Å，却拿
        # 5–90° 的 Cu 靶数据来筛相。短 λ + 高角范围不一定是错（高能
        # 同步辐射也能到高角），所以只提示"确认"，不拦。
        curve = self._selected_curve()
        if curve is None:
            curve = getattr(self, "curve", None)
        tmax = None
        if curve is not None:
            try:
                tmax = float(np.nanmax(np.asarray(curve[0], dtype=float)))
            except (TypeError, ValueError):
                tmax = None
        if lam < 0.5 and tmax is not None and tmax > 30.0:
            text = (f"⚠ λ = {lam:.4f} Å 很短，但曲线到 {tmax:.1f}°："
                    "确认顶部「几何」是否选错（普通 Cu 靶选 cu_lab_1d）")
            warn_style = True
        self.wavelength_label.setText(text)
        if warn_style:
            theme.tone(self.wavelength_label, "warn")
        else:
            theme.hint(self.wavelength_label)
        self.wavelength_label.setToolTip(
            "物相/精修用的波长来自顶部「几何」当前条目。普通 Cu 靶选 "
            "cu_lab_1d（1.5406 Å）；同步辐射 1D 选对应几何。")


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
            w = min(max(int(getattr(self, "_side_w_before", 280)),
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

        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(QLabel("曲线"))
        self.curve_combo = QComboBox()
        self.curve_combo.setMinimumWidth(160)
        self.curve_combo.currentIndexChanged.connect(
            lambda _i: self._on_curve_changed(clear=True))
        top.addWidget(self.curve_combo, 1)
        self.use_focus_btn = QPushButton("用当前图")
        self.use_focus_btn.clicked.connect(self._use_focus_curve)
        top.addWidget(self.use_focus_btn)
        self.open_curve_btn = QPushButton("打开 1D…")
        self.open_curve_btn.setToolTip(
            "读取两列文本（2θ, 强度），无需先在 1D 页出图")
        self.open_curve_btn.clicked.connect(self._choose_curve_file)
        top.addWidget(self.open_curve_btn)
        top.addSpacing(10)
        # 相库名称和三个按钮放进一个紧凑组：名称不再用 stretch 顶到
        # 行首，避免名字在左、按钮在右、中间空一大截（2026-12-07）。
        lib_row = QHBoxLayout()
        lib_row.setSpacing(4)
        lib_row.addWidget(QLabel("相库"))
        self.lib_label = _ElideLabel("", Qt.ElideMiddle, min_cap=200)
        theme.hint(self.lib_label)
        self.lib_label.setMinimumWidth(80)
        self.lib_label.setMaximumWidth(240)
        self.lib_label.setSizePolicy(
            QSizePolicy.Preferred, QSizePolicy.Preferred)
        lib_row.addWidget(self.lib_label)
        self.lib_btn = QPushButton("选目录…")
        self.lib_btn.clicked.connect(self._choose_lib)
        lib_row.addWidget(self.lib_btn)
        self.bundled_lib_btn = QPushButton("内置相库")
        self.bundled_lib_btn.setToolTip(
            "软件自带的精选相库（常见无机物/电池材料，约 41 张 CIF）；"
            "自己的相库用 [选目录…]")
        self.bundled_lib_btn.clicked.connect(self._use_bundled_library)
        lib_row.addWidget(self.bundled_lib_btn)
        self.library_mgr_btn = QPushButton("相库…")
        self.library_mgr_btn.setToolTip(
            "管理相库：内置精选库、已安装的扩展库、在线下载与 zip 导入")
        self.library_mgr_btn.clicked.connect(self._open_library_manager)
        lib_row.addWidget(self.library_mgr_btn)
        top.addLayout(lib_row)
        root.addLayout(top)
        self.lib_hint = QLabel(
            "内置库是通用精选；专业方向相（如 MXene/MAX、盐类）"
            "可在 [相库…] 安装对应方向库后切换。")
        self.lib_hint.setWordWrap(True)
        theme.hint(self.lib_hint, size="11px")
        self.lib_hint.setVisible(False)
        root.addWidget(self.lib_hint)
        # 物相模式里参数坞是收起的，坞顶那行「几何」看不见；这里给一个
        # 同样的几何下拉，普通 1D 用户不必退出工作台就能把 λ 切到
        # cu_lab_1d。旁边常显 λ，缺波长/短 λ 高角时标色提醒。
        geo_row = QHBoxLayout()
        geo_row.setSpacing(6)
        geo_row.addWidget(QLabel("几何"))
        self.geometry_combo = _BelowCombo()
        self.geometry_combo.setObjectName("phase_geometry_combo")
        self.geometry_combo.setMinimumWidth(140)
        self.geometry_combo.setSizePolicy(QSizePolicy.Ignored,
                                          QSizePolicy.Preferred)
        for name, entry in config.CONFIGS.items():
            self.geometry_combo.addItem(
                config.entry_display(name, entry), name)
        self.geometry_combo.currentIndexChanged.connect(
            self._on_phase_geometry_changed)
        geo_row.addWidget(self.geometry_combo, 1)
        self.wavelength_label = QLabel("")
        self.wavelength_label.setWordWrap(True)
        theme.hint(self.wavelength_label)
        geo_row.addWidget(self.wavelength_label, 2)
        self.side_toggle = QPushButton("侧栏")
        self.side_toggle.setCheckable(True)
        self.side_toggle.setChecked(True)
        self.side_toggle.setToolTip("显示/收起左侧候选栏（窄窗口给图让地方）")
        self.side_toggle.toggled.connect(self._on_side_toggle)
        geo_row.addWidget(self.side_toggle)
        root.addLayout(geo_row)

        second_row = QHBoxLayout()
        second_row.setSpacing(6)
        second_row.addWidget(QLabel("第二相"))
        self.second_combo = QComboBox()
        self.second_combo.setObjectName("phase_second_combo")
        self.second_combo.setMinimumWidth(160)
        self.second_combo.setSizePolicy(QSizePolicy.Expanding,
                                        QSizePolicy.Fixed)
        self.second_combo.setToolTip(
            "可选：不参与主相候选的第二相 CIF（例如集流体/衬底）；"
            "默认（无）表示相库里所有 CIF 都参与主相候选")
        self.second_combo.currentIndexChanged.connect(
            self._on_second_phase_changed)
        second_row.addWidget(self.second_combo, 1)
        second_hint = QLabel("可选：不参与主相候选（如集流体/衬底）")
        theme.hint(second_hint)
        second_row.addWidget(second_hint)
        root.addLayout(second_row)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(QLabel("样品元素"))
        # 两态元素（2026-11-17 用户："周期表选中包含两种，一定有和可能有"）：
        # 两组都手输/由周期表写回；筛相资格取并集，"一定有"用于结果标注。
        self.elements_edit = QLineEdit()
        self.elements_edit.setPlaceholderText("一定有（样品元素）")
        self.elements_edit.setToolTip(
            "样品里确定的元素。筛相时与右边「可能有」取并集，相里的元素"
            "必须全在并集内；一个「一定有」元素都不含的相会标"
            "「可能为衬底/杂质」。留空 = 不筛")
        row2.addWidget(QLabel("一定有"))
        row2.addWidget(self.elements_edit, 1)
        self.elements_possible_edit = QLineEdit()
        self.elements_possible_edit.setPlaceholderText("可能有（杂质/衬底）")
        self.elements_possible_edit.setToolTip(
            "可能出现在样品、杂质或衬底里的元素（如 Al 集流体）。"
            "筛相资格会算上它们；用到它们的相会在备注里标「含 X」")
        row2.addWidget(QLabel("可能有"))
        row2.addWidget(self.elements_possible_edit, 1)
        # 新建工作台默认**不预填**样品元素（2026-12-02 用户："默认不勾"）：
        # 否则一打开物相/周期表就带着方案里的 Li Mn Fe P O + Al，像是替你
        # 筛过了。方案元素仍在主动切换方案时由 apply_preset 填入；新工作台
        # 从空白开始，元素筛选完全由用户当次选择。
        self.elements_edit.clear()
        self.elements_possible_edit.clear()
        self.strict_required_chk = QCheckBox("严格")
        self.strict_required_chk.setToolTip(
            "严格要求「一定有」元素（缺一个就排除这个相）。"
            "默认关闭 = 软约束：缺元素只降权、保留候选。"
            "没有填「一定有」元素时自动关闭。详细说明在 [周期表…] 里。")
        self.strict_required_chk.setEnabled(False)
        row2.addWidget(self.strict_required_chk)
        self.periodic_btn = QPushButton("周期表…")
        self.periodic_btn.setToolTip(
            "打开元素周期表：单击 = 一定有，再次单击 = 可能有，第三次单击 = 取消；"
            "确定后写回左右两个元素表")
        self.periodic_btn.clicked.connect(self._open_periodic_table)
        row2.addWidget(self.periodic_btn)
        self.screen_btn = QPushButton("开始筛相")
        set_role(self.screen_btn, "primary")
        self.screen_btn.setToolTip("对相库目录里的每张 CIF 打峰位匹配分")
        self.screen_btn.clicked.connect(self._start_screen)
        row2.addWidget(self.screen_btn)
        self.batch_screen_btn = QPushButton("批量筛相")
        self.batch_screen_btn.setToolTip(
            "对当前曲线下拉里的每一条 1D 曲线逐条筛相，输出一行一条的"
            " CSV/报告（曲线、最佳相、coverage、purity、警告）。")
        self.batch_screen_btn.clicked.connect(self._batch_screen)
        row2.addWidget(self.batch_screen_btn)
        root.addLayout(row2)
        self.elements_edit.textChanged.connect(
            self._sync_strict_availability)
        self.chem_hint = QLabel("")
        self.chem_hint.setWordWrap(True)
        theme.hint(self.chem_hint)
        root.addWidget(self.chem_hint)

        split = GlassSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 侧栏默认 280 px，但允许拖宽（230–420）或收起；文字变化时
        # 仍需保持当前宽度（用 min/max + splitter 控，不自动变胖）
        left_scroll.setMinimumWidth(230)
        left_scroll.setMaximumWidth(420)
        left_scroll.setSizePolicy(QSizePolicy.Preferred,
                                  QSizePolicy.Expanding)
        self.left_scroll = left_scroll
        self._side_min = 230
        self._side_max = 420
        self._side_default = 280
        self._side_w_before = 280
        self._side_collapsed = False
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 2, 2, 2)
        left_lay.setSpacing(6)

        left_lay.addWidget(section_header("寻峰", first=True))
        self.prominence = QDoubleSpinBox()
        self.prominence.setRange(1.0, 50.0)
        self.prominence.setDecimals(1)
        self.prominence.setSingleStep(0.5)
        self.prominence.setValue(5.0)
        self.prominence.setSuffix(" σ")
        self.prominence.setToolTip("噪声的倍数：越高越只留明显的峰")
        left_lay.addLayout(_labeled_row("显著度", self.prominence))
        self.min_distance = QDoubleSpinBox()
        self.min_distance.setRange(0.001, 1.0)
        self.min_distance.setDecimals(4)
        self.min_distance.setSingleStep(0.001)
        self.min_distance.setValue(0.008)
        self.min_distance.setSuffix(" °")
        self.min_distance.setToolTip("两根峰之间至少隔多少度")
        left_lay.addLayout(_labeled_row("最小峰距", self.min_distance))
        self.tmin_spin = QDoubleSpinBox()
        self.tmin_spin.setRange(0.0, 90.0)
        self.tmin_spin.setDecimals(2)
        self.tmin_spin.setSingleStep(0.5)
        self.tmin_spin.setValue(0.0)
        self.tmin_spin.setSuffix(" °")
        self.tmin_spin.setToolTip(
            "低于此 2θ 的峰不参与筛相/扣主相；实验室数据可用来去掉"
            "低角空气散射/束流尾（默认 0 = 全用）")
        left_lay.addLayout(_labeled_row("低角截止", self.tmin_spin))
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0.02, 0.30)
        self.tolerance.setDecimals(3)
        self.tolerance.setSingleStep(0.01)
        self.tolerance.setValue(0.04)
        self.tolerance.setSuffix(" °")
        self.tolerance.setToolTip(
            "理论峰与观测峰允许的最大偏差；实验室 Cu 靶建议 0.10–0.15°，"
            "同步辐射高分辨数据 0.04°。手动改过后不再随几何自动切换。")
        self.tolerance.valueChanged.connect(self._on_tolerance_changed)
        left_lay.addLayout(_labeled_row("匹配容差", self.tolerance))
        # 弱峰/宽峰/噪声多时自动寻峰会挑到噪声；允许用户直接给峰位。
        self.manual_peaks_edit = QLineEdit()
        self.manual_peaks_edit.setPlaceholderText(
            "如 14.5, 20.5, 23.2（逗号分隔；留空=自动）")
        self.manual_peaks_edit.setToolTip(
            "手输观测峰位（2θ，度）：非空时完全替代自动寻峰，"
            "适合弱峰/宽峰/杂峰多的普通 XRD 数据。")
        left_lay.addLayout(_labeled_row("手动峰位", self.manual_peaks_edit))
        self.manual_peaks_edit.textChanged.connect(
            self._on_manual_peaks_changed)

        left_lay.addWidget(section_header("结果"))
        self.best_label = QLabel("还没有筛相")
        self.best_label.setWordWrap(True)
        theme.hint(self.best_label)
        left_lay.addWidget(self.best_label)
        # 相对分把第一名归一成 1.000；低覆盖时必须明确说"别当识别成功"
        self.quality_hint = QLabel("")
        self.quality_hint.setSizePolicy(QSizePolicy.Ignored,
                                             QSizePolicy.Preferred)
        self.quality_hint.setWordWrap(True)
        theme.tone(self.quality_hint, "warn")
        self.quality_hint.setVisible(False)
        left_lay.addWidget(self.quality_hint)
        self.phase_info = QLabel("")
        self.phase_info.setSizePolicy(QSizePolicy.Ignored,
                                             QSizePolicy.Preferred)
        self.phase_info.setWordWrap(True)
        theme.hint(self.phase_info, size="11px")
        self.phase_info.setVisible(False)
        left_lay.addWidget(self.phase_info)
        self.near_label = QLabel("")
        self.near_label.setSizePolicy(QSizePolicy.Ignored,
                                             QSizePolicy.Preferred)
        self.near_label.setWordWrap(True)
        theme.hint(self.near_label)
        self.near_label.setVisible(False)
        left_lay.addWidget(self.near_label)
        # [扣主相再筛] 的结论常驻在这里（对话框关掉后还能一眼看到）
        self.residual_label = QLabel("")
        self.residual_label.setSizePolicy(QSizePolicy.Ignored,
                                             QSizePolicy.Preferred)
        self.residual_label.setWordWrap(True)
        theme.tone(self.residual_label, "info")
        self.residual_label.setVisible(False)
        left_lay.addWidget(self.residual_label)
        # 2026-12-04：候选动作按“验证当前相 → 精修晶胞 → 扣主相再筛”
        # 排序；送去精修是另一条全谱路线，放到最后单独一组，避免和
        # 峰位精修晶胞混在一起。
        left_lay.addWidget(section_header("当前相验证"))
        self.auto_peak_btn = QPushButton("按选中相自动找峰")
        self.auto_peak_btn.setToolTip(
            "候选相验证：不重新排名，只在选中的 CIF 强线附近自动找局部峰，"
            "填入手动峰位并报告匹配/缺失/精修所需峰数；填完直接点下面的"
            " [峰位精修晶胞]，不需要重新筛相。")
        self.auto_peak_btn.clicked.connect(self._auto_peaks_selected)
        left_lay.addWidget(self.auto_peak_btn)
        self.cell_btn = QPushButton("峰位精修晶胞")
        self.cell_btn.setEnabled(False)
        self.cell_btn.setToolTip(
            "用当前手动/自动峰位对选中的 CIF 做峰位级晶胞精修（七个晶系"
            "都可，同时修 2θ 零位）；结果含 a/b/c/α/β/γ 与匹配率，"
            "只出报告、不写回 CIF 或候选")
        self.cell_btn.clicked.connect(self._refine_selected_cell)
        left_lay.addWidget(self.cell_btn)
        self.refine_k_chk = QCheckBox("同时修样品位移 k")
        self.refine_k_chk.setToolTip(
            "实验室平板样品用：把 2θ 模型从 calc+zero 扩展为 "
            "calc+zero+k·cosθ，不先做 1D 校准也能吸收样品高度/偏心。"
            "需要多一根匹配峰；同步辐射几何不可用。")
        self.refine_k_chk.setChecked(True)
        self.refine_k_chk.toggled.connect(self._on_refine_k_toggled)
        left_lay.addWidget(self.refine_k_chk)
        # 2026-12-03：通用的混合相工具——先扣掉选中主相的峰，再对剩余
        # 峰筛第二相。GUI 原先只能整张谱筛一次，主相很强、第二相很弱时
        # 第二相会被主相淹没。
        self.residual_btn = QPushButton("扣主相再筛")
        self.residual_btn.setObjectName("residual_screen_btn")
        self.residual_btn.setEnabled(False)
        self.residual_btn.setToolTip(
            "先按选中候选的 CIF 扣掉它匹配的观测峰，再对剩余峰筛第二相；"
            "适用于主相很强、第二相很弱的混合样品。只出报告，不写回 "
            "CIF 或候选")
        self.residual_btn.clicked.connect(self._start_residual_screen)
        left_lay.addWidget(self.residual_btn)
        left_lay.addWidget(section_header("后续"))
        self.send_btn = QPushButton("送去精修")
        self._set_send_enabled(False)
        self.send_btn.setToolTip(
            "把当前曲线和选中的 CIF 带进精修工作台，做全谱 Le Bail/"
            "Rietveld；不是上面的峰位级晶胞精修。")
        self.send_btn.clicked.connect(self._send_to_refine)
        left_lay.addWidget(self.send_btn)
        self.multi_send_btn = QPushButton("多相送去精修…")
        self.multi_send_btn.setEnabled(False)
        self.multi_send_btn.setToolTip(
            "在候选表里多选主相和其他相（按住 Ctrl/Cmd），确认后把主相和"
            "其他相 CIF 一起送进精修工作台：主相用所选 CIF，其他相追加到"
            "「其他相（多相）」（默认 Le Bail，之后可在精修工作台逐相改"
            "选项；已有其他相保留、重复的跳过）。")
        self.multi_send_btn.clicked.connect(self._multi_send_to_refine)
        left_lay.addWidget(self.multi_send_btn)
        left_lay.addWidget(section_header("输出"))
        self.export_btn = QPushButton("导出候选 CSV…")
        theme.style_save_button(self.export_btn)
        self.export_btn.setToolTip(
            "把候选表写成 CSV；弹出保存对话框（默认在 outputs 目录），"
            "可自选保存位置；先 [开始筛相] 出候选")
        self.export_btn.clicked.connect(self._export_csv_dialog)
        left_lay.addWidget(self.export_btn)
        self.save_fig_btn = QPushButton("保存图片…")
        theme.style_save_button(self.save_fig_btn)
        self.save_fig_btn.setToolTip(
            "把当前候选叠加图存成 PNG/TIF/PDF/SVG；矢量格式可再编辑")
        self.save_fig_btn.clicked.connect(self._save_figure)
        left_lay.addWidget(self.save_fig_btn)
        self.appearance_btn = QPushButton("画图工作台…")
        self.appearance_btn.setIcon(theme.nav_icon("draw"))
        self.appearance_btn.setIconSize(QSize(theme.NAV_ICON_PX,
                                              theme.NAV_ICON_PX))
        self.appearance_btn.setToolTip(
            "跳到画图工作台改标题/轴标签/物相外观，并从那里导出"
            "（也可点图右上角的铅笔图标）")
        self.appearance_btn.setEnabled(False)
        self.appearance_btn.clicked.connect(self._edit_appearance)
        left_lay.addWidget(self.appearance_btn)
        left_lay.addStretch(1)
        left_scroll.setWidget(left)

        right = GlassSplitter(Qt.Vertical)
        self.fig = Figure(figsize=(6.8, 4.2))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        right.addWidget(self.canvas)
        self._zoom = FigureZoomController(self.canvas, pan_when_off=True)
        # 贴着图右上角悬浮（不另占一行，也不放到远处表头/标签栏）
        self._nav = attach_canvas_nav(
            self.canvas, self._zoom, on_reset=self._reset_zoom,
            on_draw=self._edit_appearance)
        self.zoom_btn = self._nav.zoom_btn
        self.home_btn = self._nav.home_btn
        self.draw_btn = self._nav.draw_btn
        self.zoom_btn.setObjectName("phase_zoom_btn")
        self.home_btn.setObjectName("phase_home_btn")
        self.draw_btn.setObjectName("phase_draw_btn")
        self.draw_btn.setEnabled(False)      # 同左栏 [画图工作台…]：有曲线才亮

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["相", "相对分 score", "绝对分", "coverage", "purity",
             "化学", "scale", "备注"])
        self.table.horizontalHeaderItem(1).setToolTip(
            "本张图第一名 = 1.000；不能跨数据直接比较。")
        self.table.horizontalHeaderItem(2).setToolTip(
            "绝对分 = coverage × √purity（纯峰位分，不含化学因子）；"
            f"< {LOW_ABS_SCORE_WARN:.2f} 橙字提醒，"
            f"< {LOW_ABS_SCORE_DANGER:.2f} 红字强提醒。")
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFrameShape(QFrame.NoFrame)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._draw_selected)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        # 主题切换时重刷快捷键提示里的 HTML 颜色（tone_item 会自己刷前景色）
        self.table._on_theme_changed = self._refresh_candidate_tooltips
        right.addWidget(self.table)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 1)
        right.setSizes([420, 200])
        split.addWidget(right)
        split.addWidget(left_scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([780, 280])
        split.setChildrenCollapsible(False)
        self.main_split = split

        # 工作台底部状态行（日志坞收起时它是唯一的口信）：常驻、不自动
        # 消失，下一条状态才覆盖它。可选中/复制 + 允许换行，长句不至于
        # 被窗口边缘截掉（2026-11-17 用户："存在时间太短，看不清"）。
        # 右侧是筛相进度条（读取 CIF → 打分候选 → 打分相近相）。
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)
        self.status = QLabel("选一条 1D 曲线，点 [开始筛相]")
        theme.hint(self.status)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.setSizePolicy(QSizePolicy.Ignored,
                                  QSizePolicy.Preferred)
        status_row.addWidget(self.status, 1)
        self.screen_bar = QProgressBar()
        self.screen_bar.setObjectName("phase_screen_progress")
        self.screen_bar.setFixedWidth(190)
        self.screen_bar.setMaximumHeight(14)
        self.screen_bar.setFormat("%v/%m")
        self.screen_bar.setVisible(False)
        status_row.addWidget(self.screen_bar)
        root.addLayout(status_row)

    # ── 曲线与相库 ──────────────────────────────────────────
    def refresh_curves(self):
        """列出可用的 1D 曲线：打开的面板 + 文件栏里的 1D 产物。

        2026-11-02 用户："物相为什么选不了 1D……必须这样吗，很不顺手"——
        以前只列打开的面板；现在文件栏里的「1D 产物」也直接可读（选中时
        读缓存，不重新积分），不需要先双击打开面板。
        """
        keep = self.curve_combo.currentData()
        self.curve_combo.blockSignals(True)
        self.curve_combo.clear()
        self._product_sources = {}
        docks = getattr(self.main, "plot_docks", {}) or {}
        modified = set(getattr(
            self.main, "_workbench_modified_panel_keys", ()) or ())
        for key, dock in docks.items():
            if not str(key).startswith("1D|"):
                continue
            if key in modified:
                continue                      # 已进入画图修改的图不再进分析
            if getattr(dock, "last_tth", None) is None:
                continue
            title = dock.windowTitle() or str(key).split("|", 1)[-1]
            self.curve_combo.addItem(title, key)
        for source in gui_sources.all_sources(self.main):
            if source.kind not in (gui_sources.ONED, gui_sources.BG,
                                   gui_sources.CURVE):
                continue
            panel_key = f"1D|{gui_sources.source_id(source)}"
            if source.kind in (gui_sources.ONED, gui_sources.CURVE) \
                    and panel_key in docks:
                continue                      # 已有面板，上面列过了
            key = f"product:{gui_sources.source_id(source)}"
            self._product_sources[key] = source
            kind_text = {gui_sources.ONED: "1D 产物",
                         gui_sources.BG: "处理产物",
                         gui_sources.CURVE: "外部 1D"}[source.kind]
            self.curve_combo.addItem(
                f"{gui_sources.panel_display(source)}（{kind_text}）", key)
        for key, entry in self._loaded_curves.items():
            self.curve_combo.addItem(entry["label"], key)
        self.curve_combo.blockSignals(False)
        idx = self.curve_combo.findData(keep) if keep else -1
        if idx < 0 and self.curve_combo.count():
            idx = 0
        if idx >= 0:
            self.curve_combo.setCurrentIndex(idx)
        self._on_curve_changed(clear=False)
        self._refresh_wavelength_note()

    def select_source(self, source):
        """文件栏双击：把这一条 1D/处理产物设为当前曲线。"""
        self.refresh_curves()
        sid = gui_sources.source_id(source)
        for key in (f"1D|{sid}", f"product:{sid}"):
            idx = self.curve_combo.findData(key)
            if idx >= 0:
                self.curve_combo.setCurrentIndex(idx)
                return True
        self._set_status("这条数据还没有可用的 1D 曲线；先在 1D 页出图")
        return False

    def _on_curve_changed(self, clear=False):
        # 文件栏蓝点 = 当前曲线这张图开着（2026-11-12；工作台中央图与
        # 独立面板共用同一个记号）
        set_workbench_open(
            self.main,
            gui_sources.file_bar_id_from_curve_key(
                self.curve_combo.currentData()))
        curve = self._selected_curve()
        tth = curve[0] if curve is not None else None
        if tth is not None:
            tth = np.asarray(tth, dtype=float)
            self.status.setText(
                f"曲线 {tth.size} 点，2θ {tth.min():.3f}–{tth.max():.3f}°")
        elif str(self.curve_combo.currentData() or "").startswith("product:"):
            self.status.setText("无法读取该曲线（产物可能已删除，或文本文件已移动）")
        if clear:
            self._zoom.clear_view()
            # 换曲线后旧候选不再对应这条曲线（[送去精修] 会送错配对），
            # 清空结果等用户重新筛；进入工作台时的 refresh 不清（状态保留）
            self.rows = []
            self.near = []
            self.obs_t = None
            # 换曲线后峰位属于上一条谱；手动峰位/自动找峰的初始零位
            # 都要清掉，否则会拿上一张的峰去精修新曲线。
            self.manual_peaks_edit.clear()
            self._auto_peak_zero = None
            self._auto_peak_row = None
            self.table.setRowCount(0)
            self._set_send_enabled(False)
            self.cell_btn.setEnabled(False)
            self.residual_btn.setEnabled(False)
            self.export_btn.setEnabled(True)
            self._clear_residual_note()
            self._clear_phase_info()
            self.best_label.setText("还没有筛相")
            self.best_label.setToolTip("")
            theme.hint(self.best_label)
            self.near_label.clear()
            self.near_label.setVisible(False)
            if curve is not None:
                self.curve = (np.asarray(curve[0], dtype=float),
                              np.asarray(curve[1], dtype=float))
                self._draw(self.curve, [])
            else:
                self.curve = None
                self._draw_placeholder()
        else:
            # 进入工作台/刷新下拉：不清结果，但要把当前曲线画出来
            if curve is not None:
                self.curve = (np.asarray(curve[0], dtype=float),
                              np.asarray(curve[1], dtype=float))
                self._draw_selected()
            else:
                self.curve = None
                self._draw_placeholder()
        self.appearance_btn.setEnabled(self.curve is not None)
        if getattr(self, "draw_btn", None) is not None:
            self.draw_btn.setEnabled(self.curve is not None)

    def showEvent(self, event):
        """重新显示时补一次绘制（MDI 隐藏期间 draw_idle 可能被吞）。"""
        super().showEvent(event)
        if getattr(self, "curve", None) is None:
            self._draw_placeholder()
        else:
            self._draw_selected()

    def _selected_dock(self):
        key = self.curve_combo.currentData()
        if not key:
            return None
        return getattr(self.main, "plot_docks", {}).get(key)

    def _curve_for_key(self, key):
        """按 combo 的 data key 取 (2θ, 强度)。"""
        if not key:
            return None
        if str(key).startswith("file:"):
            entry = self._loaded_curves.get(key)
            if entry is None:
                return None
            return entry["tth"], entry["intensity"]
        if str(key).startswith("product:"):
            source = self._product_sources.get(key)
            if source is None:
                return None
            return gui_sources.load_product(source)
        dock = getattr(self.main, "plot_docks", {}).get(key)
        if dock is None or getattr(dock, "last_tth", None) is None:
            return None
        return (np.asarray(dock.last_tth, dtype=float),
                np.asarray(dock.last_intensity, dtype=float))

    def _selected_curve(self):
        """当前曲线的 (2θ, 强度)：面板里的或从文本文件载入的。"""
        return self._curve_for_key(self.curve_combo.currentData())

    def _choose_curve_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 1D 曲线",
            str(dialog_style.last_dir("curve_file",
                                      paths.default_outputs_dir())),
            CURVE_FILTER)
        if path:
            dialog_style.remember_dir("curve_file", path)
            self.load_curve_file(path)

    def load_curve_file(self, path):
        """载入两列文本曲线（公开给测试/脚本调用）。"""
        path = Path(path)
        try:
            tth, intensity = _load_text_curve(path)
        except Exception as err:                   # noqa: BLE001
            self._set_status(f"读取曲线失败：{user_error_text(err)}")
            return False
        key = f"file:{path}"
        self._loaded_curves[key] = {
            "tth": tth, "intensity": intensity, "label": path.name}
        self.refresh_curves()
        idx = self.curve_combo.findData(key)
        if idx >= 0:
            self.curve_combo.setCurrentIndex(idx)
        self._set_status(f"已载入 {path.name}（{tth.size} 点）")
        return True

    def _use_focus_curve(self):
        key = getattr(self.main, "focus_panel", None)
        idx = self.curve_combo.findData(key)
        if idx < 0 and self.curve_combo.count() == 1:
            idx = 0
            self._set_status("当前焦点不是 1D 图；已选下拉里唯一的曲线")
        if idx < 0:
            self._set_status("当前焦点不是 1D 图；请在下拉里选一条 1D 曲线")
            return
        self.curve_combo.setCurrentIndex(idx)

    def _use_bundled_library(self):
        """[内置相库]：切到随包的精选相库（2026-11-11 用户第 10 条）。"""
        self.lib_dir = paths.phase_library_dir()
        self._refresh_lib_label()
        self.rows = []
        self.near = []
        self.table.setRowCount(0)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self._clear_residual_note()
        self._clear_phase_info()
        self.best_label.setText("还没有筛相")
        self.best_label.setToolTip("")
        theme.hint(self.best_label)
        self.near_label.clear()
        self.near_label.setVisible(False)
        self._set_status("已切换到内置精选相库，点 [开始筛相]")

    def _open_library_manager(self):
        from xrd_toolkit.gui.phase_library import PhaseLibraryDialog
        dlg = PhaseLibraryDialog(self, current=self.lib_dir)
        if dlg.exec() != QDialog.Accepted or dlg.chosen_path is None:
            return
        self.lib_dir = Path(dlg.chosen_path)
        self._refresh_lib_label()
        self.rows = []
        self.near = []
        self.table.setRowCount(0)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self._clear_residual_note()
        self._clear_phase_info()
        self.best_label.setText("还没有筛相")
        self.best_label.setToolTip("")
        theme.hint(self.best_label)
        self.near_label.clear()
        self.near_label.setVisible(False)
        self._set_status(
            f"已切换到「{dlg.chosen_name}」，点 [开始筛相]")

    def _choose_lib(self):
        chosen = QFileDialog.getExistingDirectory(
            self, "选择相库目录",
            str(dialog_style.last_dir("phase_library_dir", self.lib_dir)))
        if not chosen:
            return
        dialog_style.remember_dir("phase_library_dir", chosen)
        self.lib_dir = Path(chosen)
        self._refresh_lib_label()
        # 换库后旧候选不再对应当前库，清空结果，等用户重新筛
        self.rows = []
        self.near = []
        self.table.setRowCount(0)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self._clear_residual_note()
        self._clear_phase_info()
        self.best_label.setText("还没有筛相")
        self.best_label.setToolTip("")
        theme.hint(self.best_label)
        self.near_label.clear()
        self.near_label.setVisible(False)
        self._set_status("相库已切换，点 [开始筛相]")

    def _open_periodic_table(self):
        """[周期表…]：点选两态元素；[确定并筛相] 顺手开始筛相。

        输入框仍是可手输的（脚本/批量不改）；周期表只是它的图形入口。
        """
        from xrd_toolkit.simulation import phase_search as ps
        required = ps._element_set(self.elements_edit.text())
        possible = ps._element_set(self.elements_possible_edit.text())
        dlg = PeriodicTableDialog(
            required, possible, self, allow_screen=True,
            strict_required=self.strict_required_chk.isChecked())
        if dlg.exec() != QDialog.Accepted:
            return
        self._apply_elements(dlg.required_elements(), dlg.possible_elements())
        strict = getattr(dlg, "strict_required", None)
        if callable(strict):
            self.strict_required_chk.setChecked(bool(strict()))
        if dlg.screen_requested:
            self._start_screen()

    def _apply_elements(self, required, possible=()):
        """把两组元素按原子序数写回输入框（周期表与测试共用）。"""
        self.elements_edit.setText(" ".join(sort_elements(required)))
        self.elements_possible_edit.setText(" ".join(sort_elements(possible)))
        self._sync_strict_availability()

    def _sync_strict_availability(self, _text=None):
        """没有「一定有」元素时，严格过滤没有意义，自动关掉。"""
        has_required = bool(self.elements_edit.text().strip())
        if not has_required:
            self.strict_required_chk.setChecked(False)
        self.strict_required_chk.setEnabled(has_required)

    # ── 筛相 ────────────────────────────────────────────────
    def _start_screen(self):
        if self._task is not None:
            self._set_status("上一轮筛相还在跑，请稍候")
            return
        curve = self._selected_curve()
        if curve is None:
            self._set_status("先选一条已经算完的 1D 曲线")
            return
        tth = np.asarray(curve[0], dtype=float).copy()
        y = np.asarray(curve[1], dtype=float).copy()
        if tth.size != y.size or tth.size < 20:
            self._set_status("这条曲线点太少或长度不一致，无法筛相")
            return
        try:
            wavelength = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError):
            self._set_status("当前几何没有波长：在参数栏顶部「几何」里选一条（普通 Cu 靶选 cu_lab_1d）")
            return
        self._last_wavelength = wavelength
        self._curve_tmax = float(np.nanmax(tth))
        self.curve = (tth, y)
        self.screen_btn.setEnabled(False)
        self.batch_screen_btn.setEnabled(False)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self._clear_residual_note()
        self._set_status("筛相中，请稍候…")
        self._show_screen_progress(1)
        _log(self.main, f"物相筛选：{self.lib_dir} → "
                        f"{self.curve_combo.currentText()}"
                        f"（{self.elements_summary()}）")

        task = None

        def report(done, total, label):
            """worker 线程里调用：只写 dict，GUI 由定时器读。"""
            self._screen_progress_state.update(
                done=int(done), total=int(total), label=str(label))

        def done(payload):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self.batch_screen_btn.setEnabled(True)
            # 进度条留到表/图都落地再收：之前先 hide 再填表，用户会看到
            # "100% 了但结果过一会才出来"（2026-11-17 反馈）。
            bar = getattr(self, "screen_bar", None)
            if bar is not None:
                bar.setFormat("整理结果…")
            obs_t, rows, zero, near = payload
            try:
                self._on_screen_done(obs_t, rows, zero, near)
            finally:
                self._hide_screen_progress()

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self.batch_screen_btn.setEnabled(True)
            self._hide_screen_progress()
            self._set_status(f"筛相失败：{message}")
            _log(self.main, f"物相筛选失败：{message}")

        second = self._second_phase_cif()
        required, possible = self._element_texts()
        if not required.strip():
            theme.tone(self.chem_hint, "warn")
            self.chem_hint.setText(
                "化学约束未启用：未填「一定有」元素；填上样品中确定的"
                "元素后，缺元素的相才会降权（或严格模式删除）。")
        else:
            self.chem_hint.clear()
            theme.hint(self.chem_hint)
        task = BackgroundTask(
            _screen_worker, tth, y, str(self.lib_dir),
            self._elements_union_text(), wavelength,
            float(self.tolerance.value()), float(self.prominence.value()),
            float(self.min_distance.value()),
            (second,) if second else (),
            required, possible, report,
            self.strict_required_chk.isChecked(),
            float(self.tmin_spin.value()),
            _parse_peak_text(self.manual_peaks_edit.text()),
            on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()

    def _batch_screen(self):
        """对下拉里的全部 1D 曲线逐条筛相，输出总 CSV/报告。"""
        if self._task is not None:
            self._set_status("上一轮筛相还在跑，请稍候")
            return
        payloads = []
        for i in range(self.curve_combo.count()):
            key = self.curve_combo.itemData(i)
            curve = self._curve_for_key(key)
            if curve is None:
                continue
            tth = np.asarray(curve[0], dtype=float)
            y = np.asarray(curve[1], dtype=float)
            if tth.size != y.size or tth.size < 20:
                continue
            payloads.append((self.curve_combo.itemText(i), tth.copy(),
                             y.copy()))
        if not payloads:
            self._set_status("没有可批量筛相的 1D 曲线")
            return
        try:
            wavelength = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError):
            self._set_status("当前几何没有波长：先选一条几何/波长")
            return
        required, possible = self._element_texts()
        self.screen_btn.setEnabled(False)
        self.batch_screen_btn.setEnabled(False)
        self._set_status(f"批量筛相中：{len(payloads)} 条曲线…")
        _log(self.main, f"批量筛相：{len(payloads)} 条 → {self.lib_dir}"
                        f"（{self.elements_summary()}）")
        task = None

        def done(rows):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self.batch_screen_btn.setEnabled(True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            out = paths.default_outputs_dir() / f"phase_batch_{stamp}.csv"
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "w", newline="", encoding="utf-8") as fh:
                    w = csv.writer(fh)
                    w.writerow(["curve", "best_phase", "score", "coverage",
                                "purity", "warning", "top3", "error"])
                    for row in rows:
                        w.writerow([row["curve"], row["phase"],
                                    row["score"], row["coverage"],
                                    row["purity"], row["warning"],
                                    row["top3"], row["error"]])
            except OSError as err:                # noqa: BLE001
                _log(self.main, f"批量筛相 CSV 保存失败：{err}")
                out = None
            self._last_batch_rows = rows
            self._set_status(
                f"批量筛相完成：{len(rows)} 条"
                + (f"；总表 {out.name}" if out else ""))
            _log(self.main, f"批量筛相完成：{len(rows)} 条"
                            + (f" → {out}" if out else ""))
            self._show_batch_report(rows, out)

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self.batch_screen_btn.setEnabled(True)
            self._set_status(f"批量筛相失败：{message}")
            _log(self.main, f"批量筛相失败：{message}")

        task = BackgroundTask(
            _batch_screen_worker, payloads, str(self.lib_dir),
            self._elements_union_text(), wavelength,
            float(self.tolerance.value()), float(self.prominence.value()),
            float(self.min_distance.value()), float(self.tmin_spin.value()),
            required, possible, self.strict_required_chk.isChecked(),
            on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()

    def _show_batch_report(self, rows, csv_path=None):
        """批量筛相总表：非模态文本报告，可复制/另存。"""
        lines = ["=== Batch phase identification ===",
                 f"library: {self.lib_dir}",
                 f"curves: {len(rows)}",
                 "curve\tbest_phase\tscore\tcoverage\tpurity\tnote"]
        for row in rows:
            note = row["error"] or row["warning"] or ""
            lines.append(
                f"{row['curve']}\t{row['phase'] or '-'}\t"
                f"{row['score'] or '-'}\t{row['coverage'] or '-'}\t"
                f"{row['purity'] or '-'}\t{note}")
            if row["top3"]:
                lines.append(f"  top3: {row['top3']}")
        if csv_path is not None:
            lines.append(f"\nCSV: {csv_path}")
        text = "\n".join(lines)
        old = getattr(self, "_batch_dialog", None)
        if old is not None:
            try:
                old.close()
            except Exception:                     # noqa: BLE001
                pass
        dlg = QDialog(self)
        dlg.resize(900, 600)
        dialog_style.prepare_dialog(dlg, title="批量筛相报告", modal=False)
        lay = QVBoxLayout(dlg)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        lay.addWidget(view, 1)
        copy = QPushButton("复制报告")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        dialog_style.close_footer(dlg, lay, extra_buttons=(copy,))
        self._batch_dialog = dlg
        dlg.show()

    def _on_screen_done(self, obs_t, rows, zero=0.0, near=(),
                        restored=False):
        if not restored:
            self._zoom.clear_view()
        self.rows = rows
        self.near = list(near)
        self.obs_t = np.asarray(obs_t, dtype=float)
        self._zero_used = float(zero)
        # 同构/固溶体提示：峰位分非常接近时，单靠峰位分不开
        # （Al/Ag、LiFePO4/LMFP 等）；在备注里明确要求用化学/晶胞
        # 进一步区分，不改变排序。必须在填表之前写，否则表格拿不到。
        if rows:
            top_score = float(rows[0].score) or 1.0
            for row in rows[1:]:
                if row.score >= 0.95 * top_score:
                    extra = "峰位与第一名接近，需化学/晶胞区分"
                    row.note = (row.note + "；" + extra) if row.note else extra
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = (
                (row.path.stem, None),
                (f"{row.score:.3f}", None),
                (f"{row.raw_score:.3f}", None),
                (f"{row.coverage:.2f}", None),
                (f"{row.purity:.2f}", None),
                (_chem_text(row), None),
                (f"{row.scale:.4f}", None),
                (getattr(row, "note", ""), None),
            )
            for col, (text, _v) in enumerate(values):
                item = QTableWidgetItem(text)
                if col == 0:
                    # 2026-12-03 用户："相的名字太长会显示不全"——列宽跟着
                    # 窗口走，长 CIF 名会被省略号截断；悬停显示完整文件名
                    item.setToolTip(row.path.name)
                elif col == 7:
                    # 备注列经常被列宽截断：悬停始终显示完整备注文本
                    # （2026-12-31 用户反馈：悬停也不全显示）。
                    note = str(getattr(row, "note", "") or "").strip()
                    if note:
                        item.setToolTip(note)
                elif col == 2:
                    # 绝对分（纯峰位分）偏低：橙字提醒 / 很低：红字强提醒
                    tone = _abs_score_tone(row.raw_score)
                    if tone:
                        theme.tone_item(item, tone)
                if 0 < col < 7:     # 数字列右对齐；备注列左对齐
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(i, col, item)
        self.table.blockSignals(False)
        if rows:
            self.table.selectRow(0)
            best = rows[0]
            # 2026-12-19：摘要详情搬到表格列 + 彩色悬停提示（候选表分数/备注
            # 格与这里都带完整 summary）；左侧只留一行紧凑的相名。
            self.best_label.setText(f"最佳匹配：{best.path.stem}")
            theme.tone(self.best_label, "info", extra="font-weight: 600;")
            quality, q_tone = _confidence_alert(best)
            self.quality_hint.setText(quality)
            if quality:
                theme.tone(self.quality_hint, q_tone or "warn",
                           extra="font-weight: 600;")
            self.quality_hint.setVisible(bool(quality))
            self._refresh_candidate_tooltips()
            self._set_send_enabled(True)
            self.cell_btn.setEnabled(True)
            self.residual_btn.setEnabled(True)
            self.export_btn.setEnabled(True)
            tmax = getattr(self, "_curve_tmax", None)
            range_warn = ""
            if tmax is not None and tmax < 30.0:
                range_warn = (f"；⚠ 当前曲线只到 {tmax:.1f}°，高角峰未覆盖，"
                              f"筛相结果仅作低角参考")
            prefix = "已恢复上次筛相结果" if restored else "筛相完成"
            self._set_status(
                f"{prefix}：{len(rows)} 个候选，观测峰 {obs_t.size} 根"
                + (f"；已对齐 2θ 零位 {zero:+.3f}°"
                   if abs(zero) > 0.005 else "")
                + (f"；样品元素表排除 {len(near)} 张相近相"
                   if near else "")
                + range_warn)
            _log(self.main,
                 f"物相筛选{'结果已恢复' if restored else '完成'}："
                 f"{len(rows)} 个候选，最佳 {best.path.stem}"
                 f"（相对分 {best.score:.3f}，绝对分 "
                 f"{best.raw_score:.3f}）"
                 + (f"；曲线只到 {tmax:.1f}°，高角峰未覆盖"
                    if tmax is not None and tmax < 30.0 else ""))
        else:
            self.best_label.setText("没有候选相能匹配观测峰")
            self.best_label.setToolTip("")
            theme.hint(self.best_label)
            self._clear_quality_hint()
            self._set_send_enabled(False)
            self.cell_btn.setEnabled(False)
            self.residual_btn.setEnabled(False)
            self.export_btn.setEnabled(True)
            self._set_status(("已恢复上次筛相结果：没有候选相"
                              if restored else "筛相完成：没有候选相"))
        self._show_near_misses(rows, near)
        self._draw_selected()

    def _best_summary_text(self, row) -> str:
        """最佳匹配摘要（悬停 warning/最佳行/标签时显示的纯文本 tooltip）。"""
        chem = _chem_text(row)
        lines = [
            f"最佳匹配：{row.path.stem}",
            f"相对分 {row.score:.3f}（第一=1）  "
            f"绝对分 {row.raw_score:.3f}",
            f"coverage {row.coverage:.2f} / purity {row.purity:.2f}"
            + (f" / 化学 {chem}" if chem and chem != "—" else ""),
        ]
        quality, _q_tone = _confidence_alert(row)
        if quality:
            lines.append(quality)
        return "\n".join(lines)

    def _abs_tooltip_text(self, row) -> str:
        """绝对分单元格的纯文本悬停说明（含两档提示）。"""
        raw = float(getattr(row, "raw_score", 0.0) or 0.0)
        tone = _abs_score_tone(raw)
        lines = [
            f"绝对分 {raw:.3f} = coverage × √purity（纯峰位分，不含化学因子）",
        ]
        if tone == "danger":
            lines.append(f"绝对分很低（< {LOW_ABS_SCORE_DANGER:.2f}）："
                         "结果很不可靠，只能当线索")
        elif tone == "warn":
            lines.append(f"绝对分偏低（< {LOW_ABS_SCORE_WARN:.2f}）："
                         "置信度低，只能算疑似")
        return "\n".join(lines)

    def _rel_tooltip_text(self) -> str:
        return ("相对分 = 本张图第一名归一化为 1.000；"
                "不同数据的相对分不能直接比较。")

    def _refresh_candidate_tooltips(self):
        """重挂候选表/最佳标签/警示文字的纯文本悬停提示（筛完/换主题时调用）。"""
        try:
            rows = getattr(self, "rows", None) or []
            table = getattr(self, "table", None)
            label = getattr(self, "best_label", None)
            quality_hint = getattr(self, "quality_hint", None)
            if table is None or label is None:
                return
            if not rows or table.rowCount() != len(rows):
                label.setToolTip("")
                if quality_hint is not None:
                    quality_hint.setToolTip("")
                return
            summary = self._best_summary_text(rows[0])
            label.setToolTip(summary)
            if quality_hint is not None:
                # 用户 2026-12-19：低绝对分/低质量警示文字出现时，
                # 悬停在这条带颜色的提示上就能看到最佳匹配摘要。
                quality_hint.setToolTip(summary)
            for i, row in enumerate(rows):
                for col in range(1, table.columnCount()):
                    item = table.item(i, col)
                    if item is None:
                        continue
                    if col == 7:
                        # 备注列只显示完整备注，不能被最佳匹配摘要覆盖
                        note = str(getattr(row, "note", "") or "").strip()
                        item.setToolTip(note if note else (
                            summary if i == 0 else ""))
                    elif i == 0:
                        item.setToolTip(summary)
                    elif col == 2:
                        item.setToolTip(self._abs_tooltip_text(row))
                    elif col == 1:
                        item.setToolTip(self._rel_tooltip_text())
        except RuntimeError:
            pass

    def _show_near_misses(self, rows, near):
        """被"样品元素"表排除的相近相：可能只是元素表漏写了元素。

        2026-11-16 用户反馈：元素表漏了 Mn，LMFP 相被静默删掉，结果
        看起来"永远是 LiFePO4"。这里把这类"只多出几个元素"的相带回
        界面并点名，分数高于当前最佳时给出橙色警告。
        """
        if not near:
            self.near_label.clear()
            self.near_label.setVisible(False)
            return
        best_near = near[0]
        extra = "、".join(best_near.extra)
        text = f"被样品元素表排除：{best_near.name}"
        if extra:
            text += f"（多 {extra}）"
        text += f"，相对分 {best_near.score:.3f}"
        if len(near) > 1:
            text += f"；另有 {len(near) - 1} 张相近相见日志"
        if rows and best_near.score > rows[0].score:
            text = ("⚠ 元素表可能漏了元素：" + text +
                    f"，高于当前最佳 {rows[0].score:.3f}；"
                    "若样品确实含这些元素，把它们加进「样品元素」再筛")
            theme.tone(self.near_label, "warn", extra="font-weight: 600;")
        else:
            theme.hint(self.near_label)
        self.near_label.setText(text)
        self.near_label.setVisible(True)
        _log(self.main, "被样品元素表排除的相近相："
             + "；".join(
                 f"{r.name}（多 {'、'.join(r.extra) or '—'}，"
                 f"相对分 {r.score:.3f}）" for r in near))

    # ── 画图 ────────────────────────────────────────────────
    # 图内文字一律英文（2026-11-17 用户："三大工作台的图默认全用英文，
    # 论文标准"）；界面文字仍是中文。
    def _reset_zoom(self):
        if self._zoom.reset_view():
            self._set_status("已复原默认视野")

    def _draw_placeholder(self):
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.55, "Phase screening", ha="center", va="center",
                fontsize=15, color=MUTED, transform=ax.transAxes)
        ax.text(0.5, 0.44, "Select a 1D curve, then press [Start screening]",
                ha="center", va="center", fontsize=10, color=MUTED,
                transform=ax.transAxes)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def _set_send_enabled(self, enabled):
        """两个送去精修入口的可用状态保持同步。"""
        for name in ("send_btn", "multi_send_btn"):
            button = getattr(self, name, None)
            if button is not None:
                button.setEnabled(bool(enabled))

    def _selected_row(self):
        idx = self.table.currentRow()
        if 0 <= idx < len(self.rows):
            return self.rows[idx]
        return None

    def _selected_rows(self):
        """表里所有选中的候选行（Ctrl/Cmd 多选时按行号排序）。"""
        model = self.table.selectionModel()
        indexes = (sorted({i.row() for i in model.selectedRows()})
                   if model is not None else [])
        rows = [self.rows[i] for i in indexes if 0 <= i < len(self.rows)]
        if not rows:
            current = self._selected_row()
            if current is not None:
                rows = [current]
        return rows

    def _update_phase_info(self):
        """在结果区常显当前选中的 CIF 是什么，防 Ti3AlC2/Ti3C2Al 看混。"""
        rows = self._selected_rows()
        if not rows:
            self.phase_info.clear()
            self.phase_info.setVisible(False)
            return
        if len(rows) > 1:
            self.phase_info.setText(
                f"已选 {len(rows)} 个相；图中是各自理论线叠加。")
            self.phase_info.setVisible(True)
            return
        row = rows[0]
        detail = format_cif_info(describe_cif(row.path))
        text = f"当前相：{row.path.name}"
        if detail:
            text += f"\n{detail}"
        self.phase_info.setText(text)
        self.phase_info.setToolTip(str(row.path))
        self.phase_info.setVisible(True)

    def _clear_phase_info(self):
        label = getattr(self, "phase_info", None)
        if label is not None:
            label.clear()
            label.setVisible(False)

    def _draw_selected(self):
        self._update_phase_info()
        if self.curve is None:
            return
        self._draw(self.curve, self._selected_rows())

    def _align_row_zero(self, row):
        """选中某个候选时按它自己的强线重估零位。

        筛相时所有候选先用第一名零位画一个初稿；如果用户点的是第 2/第
        12 名，套着别人的零位会显得永远偏。这里只对真正要画的候选懒加载
        一次 CIF，不拖慢整次筛相。
        """
        if (row.zero_deg is not None or row.refined_tth is not None
                or self.obs_t is None or self.curve is None):
            return
        try:
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation import phase_search as ps
            lam = float(self._last_wavelength or 1.5406)
            tth = np.asarray(self.curve[0], dtype=float)
            good = tth[np.isfinite(tth)]
            lo, hi = float(good.min()), float(good.max())
            structure = load_structure(str(row.path))
            zero = ps.estimate_zero(
                np.asarray(self.obs_t, dtype=float), structure, lam,
                lo, hi, scale=float(row.scale))
            d0, inten = ps.reflection_data(structure, lam, lo, hi)
            st, si = ps.scaled_positions(
                d0, inten, lam, float(row.scale), float(zero))
            row.tth = np.asarray(st, dtype=float)
            row.intensity = np.asarray(si, dtype=float)
            row.zero_deg = float(zero)
        except Exception:                          # noqa: BLE001
            # 估不出来就保留全局零位初稿，不要让叠图崩
            row.zero_deg = 0.0

    def _hkl_sticks_for_row(self, row, lo, hi, lam, min_inten, gap):
        """给物相图的 hkl 标注算 (2θ, 强度, 文字) 列表（失败返回空）。"""
        try:
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation import core as sim_core
            structure = load_structure(str(row.path))
            hkl, d0, _tth, inten = sim_core.reflection_table(
                structure, wavelength=lam, two_theta_range=(lo, hi), nmax=10)
            inten = np.asarray(inten, dtype=float)
            d0 = np.asarray(d0, dtype=float)
            if inten.size and np.max(inten) > 0:
                inten = inten / np.max(inten)
            scale = float(getattr(row, "scale", 1.0) or 1.0)
            zero = float(getattr(row, "zero_deg", None) or 0.0)
            sin_t = np.clip(0.5 * lam / (d0 * scale), 0.0, 1.0)
            tth = 2.0 * np.degrees(np.arcsin(sin_t)) + zero
            cand = []
            for h, x, ii in zip(hkl, tth, inten):
                try:
                    xv = float(x)
                    iv = float(ii)
                except (TypeError, ValueError):
                    continue
                if not (np.isfinite(xv) and np.isfinite(iv)):
                    continue
                if xv < lo or xv > hi or iv < min_inten:
                    continue
                lab = _format_hkl_short(h)
                if lab:
                    cand.append((xv, iv, lab))
            cand.sort(key=lambda r: r[0])
            out, last, count = [], -1e9, 0
            for xv, iv, lab in cand:
                if xv - last < gap:
                    continue
                out.append((xv, iv, lab))
                last = xv
                count += 1
                if count >= 36:
                    break
            return out
        except Exception:                          # noqa: BLE001
            return []

    def _stack_label_for(self, key, cfg):
        labels = cfg.get("stack_labels") if isinstance(
            cfg.get("stack_labels"), dict) else {}
        lab = labels.get(str(key))
        if lab:
            return str(lab)
        try:
            idx = self.curve_combo.findData(key)
            if idx >= 0:
                return self.curve_combo.itemText(idx)
        except Exception:                          # noqa: BLE001
            pass
        return "Sample"

    def _draw_stacked(self, ax, tth, y, rows, cfg, _num, obs_color, obs_lw,
                      height, stick_lw, stick_alpha, hkl_thr, hkl_font,
                      show_hkl):
        """参考图式上下堆叠：多条样品曲线 + 底部参考卡片棒线 + hkl 引线。"""
        keys = cfg.get("stack_keys") if isinstance(
            cfg.get("stack_keys"), list) else []
        cur_key = None
        try:
            cur_key = self.curve_combo.currentData()
        except Exception:                          # noqa: BLE001
            cur_key = None
        if not keys:
            keys = [cur_key]
        curves = []
        seen = set()
        for key in keys:
            skey = str(key)
            if skey in seen:
                continue
            seen.add(skey)
            if key == cur_key or (key is None and not curves):
                cth = np.asarray(tth, dtype=float)
                cy = np.asarray(y, dtype=float)
            else:
                try:
                    got = self._curve_for_key(key)
                except Exception:                  # noqa: BLE001
                    got = None
                if got is None:
                    continue
                cth = np.asarray(got[0], dtype=float)
                cy = np.asarray(got[1], dtype=float)
            if cth.size < 2 or cy.size != cth.size:
                continue
            good = np.isfinite(cth) & np.isfinite(cy)
            if not np.any(good):
                continue
            curves.append((skey, self._stack_label_for(key, cfg),
                           cth[good], cy[good]))
        if not curves:
            curves = [("current", "Sample", np.asarray(tth, dtype=float),
                       np.asarray(y, dtype=float))]
        step = _num("stack_step", 1.0, 0.5, 3.5)
        curve_scale = 0.82 * step
        palette = ("#2a9d8f", "#1f5fa8", "#c0392b", "#333333",
                   "#e08a1e", "#8e5aa8", "#1f6f8b", "#b05c9e")
        n_curves = len(curves)
        offsets_cfg = cfg.get("stack_offsets") if isinstance(
            cfg.get("stack_offsets"), dict) else {}
        bases = []
        for i, (skey, _label, _cth, _cy) in enumerate(curves):
            try:
                off = float(offsets_cfg.get(str(skey)) or 0.0)
            except (TypeError, ValueError):
                off = 0.0
            bases.append((n_curves - 1 - i + off) * step)
        top_tth = top_scaled = None
        xlo_all, xhi_all = 1e30, -1e30
        for i, (skey, label, cth, cy) in enumerate(curves):
            if i == 0:
                top_tth, top_scaled = cth, None
            ymin = float(np.nanmin(cy))
            ymax = float(np.nanmax(cy))
            span_y = ymax - ymin
            if not np.isfinite(span_y) or span_y <= 0:
                span_y = 1.0
            scaled = bases[i] + (cy - ymin) / span_y * curve_scale
            if i == 0:
                top_scaled = scaled
            color = (obs_color if (i == 0 and cfg.get("obs_color"))
                     else palette[i % len(palette)])
            line, = ax.plot(cth, scaled, "-", lw=obs_lw, color=color,
                            zorder=3 + i)
            try:
                line._xrd_phase_curve = str(skey)
                line._xrd_phase_base = float(bases[i])
            except Exception:                      # noqa: BLE001
                pass
            xlo_all = min(xlo_all, float(np.nanmin(cth)))
            xhi_all = max(xhi_all, float(np.nanmax(cth)))
            if label:
                ax.text(xlo_all + 0.02 * max(xhi_all - xlo_all, 1e-9),
                        bases[i] + 0.16 * step, label,
                        fontsize=9.3, color=INK, ha="left",
                        va="bottom", zorder=8)
        xlo, xhi = xlo_all, xhi_all
        span_x = max(xhi - xlo, 1e-9)
        lam = float(getattr(self, "_last_wavelength", None) or 1.5406)
        phases_cfg = cfg.get("phases") if isinstance(cfg.get("phases"),
                                                       dict) else {}
        label_gap = max(0.12, 0.012 * span_x)
        stick_amp = height * step * 0.6
        row_h = max(stick_amp + 0.16 * step, 0.42 * step)
        visible_rows = []
        for i, row in enumerate(rows):
            pkey = str(row.path)
            pc = phases_cfg.get(pkey) if isinstance(
                phases_cfg.get(pkey), dict) else {}
            if pc.get("show") is False:
                continue
            default_color = _PHASE_COLORS[i % len(_PHASE_COLORS)]
            color = str(pc.get("color") or default_color)
            default_label = (
                f"{row.path.stem} Bragg (refined cell)"
                if row.refined_tth is not None
                else f"{row.path.stem} Bragg positions")
            label = str(pc.get("label") or default_label)
            visible_rows.append((row, color, label, pc))
        bottom_base = -0.18 * step
        y_bottom = bottom_base
        for k, (row, color, label, pc) in enumerate(visible_rows):
            if row.refined_tth is not None:
                raw_t = np.asarray(row.refined_tth, dtype=float)
                raw_i = np.asarray(row.refined_intensity, dtype=float)
            else:
                self._align_row_zero(row)
                raw_t = np.asarray(row.tth, dtype=float)
                raw_i = np.asarray(row.intensity, dtype=float)
            keep = raw_i >= 0.02
            st = raw_t[keep]
            si = raw_i[keep]
            inr = (st >= xlo) & (st <= xhi)
            st, si = st[inr], si[inr]
            base = bottom_base - k * row_h
            ax.vlines(st, base, base + si * stick_amp,
                      color=color, lw=max(stick_lw, 0.9), alpha=stick_alpha,
                      zorder=2)
            if label:
                ax.text(xhi - 0.015 * span_x, base + 0.42 * stick_amp, label,
                        fontsize=8.8, color=color, fontweight="semibold",
                        ha="right", va="center", zorder=9)
            y_bottom = min(y_bottom, base)
        # 顶部曲线的 hkl 标注 + 竖直引得线
        if show_hkl and top_tth is not None and top_scaled is not None:
            order = np.argsort(top_tth)
            tx = top_tth[order]
            ty = top_scaled[order]
            for row, color, _label, _pc in visible_rows:
                for xv, _iv, lab in self._hkl_sticks_for_row(
                        row, xlo, xhi, lam, hkl_thr, label_gap):
                    try:
                        ypeak = float(np.interp(xv, tx, ty))
                    except Exception:              # noqa: BLE001
                        continue
                    y_line = ypeak + 0.08 * step
                    y_txt = ypeak + 0.095 * step
                    ax.plot([xv, xv], [ypeak, y_line], "-", color=color,
                            lw=0.8, zorder=9)
                    ax.text(xv, y_txt, lab, rotation=90,
                            fontsize=hkl_font, color=color, ha="center",
                            va="bottom", clip_on=False, zorder=10)
        y_top = (max(bases) if bases else 0.0) + curve_scale + 0.30 * step
        ax.set_xlim(xlo, xhi)
        ax.set_ylim(y_bottom - 0.05 * step, y_top)
        ax.set_yticks([])
        ax.set_title("")
        ax.set_xlabel("2θ (°)")
        ax.set_ylabel("Intensity (a.u.)")
        polish_axes(ax, label_size=9.5, tick_size=8.3)
        apply_figure_appearance(self.fig, self._appearance)
        self.fig.subplots_adjust(left=0.115, right=0.98, top=0.95,
                                 bottom=0.13)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def _draw(self, curve, rows):
        tth, y = curve
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        style = {}
        try:
            style = (self._appearance or {}).get("figure_style") or {}
        except Exception:                          # noqa: BLE001
            style = {}
        cfg = style.get("phase") if isinstance(style.get("phase"), dict) \
            else {}

        def _num(key, default, lo=None, hi=None):
            try:
                v = float(cfg.get(key) if cfg.get(key) is not None
                          else default)
            except (TypeError, ValueError):
                v = float(default)
            if lo is not None:
                v = max(lo, v)
            if hi is not None:
                v = min(hi, v)
            return v

        obs_color = str(cfg.get("obs_color") or _OBS_COLOR)
        obs_lw = _num("obs_lw", 1.25, 0.2, 6.0)
        height = _num("stick_height", 0.55, 0.02, 2.0)
        offset = _num("stick_offset", 0.0, -2.0, 2.0)
        stick_lw = _num("stick_lw", 1.15, 0.2, 6.0)
        stick_alpha = _num("stick_alpha", 0.88, 0.1, 1.0)
        hkl_gap = _num("hkl_gap", 0.10, 0.005, 1.0)
        hkl_font = _num("hkl_font", 7.0, 4.0, 14.0)
        show_hkl = bool(cfg.get("show_hkl", False))
        phases_cfg = cfg.get("phases") if isinstance(cfg.get("phases"),
                                                       dict) else {}
        if str(cfg.get("mode") or "overlay") == "stack":
            self._draw_stacked(ax, tth, y, rows, cfg, _num, obs_color,
                               obs_lw, height, stick_lw, stick_alpha,
                               hkl_gap, hkl_font, show_hkl)
            return

        ax.plot(tth, y, "-", lw=obs_lw, color=obs_color, label="Observed",
                zorder=2)
        span = float(np.nanmax(y) - np.nanmin(y))
        if not np.isfinite(span) or span <= 0:
            span = 1.0
        amp = height * span
        y0 = float(np.nanmin(y)) if np.isfinite(np.nanmin(y)) else 0.0
        base = y0 + offset * span
        xlo = float(np.nanmin(tth))
        xhi = float(np.nanmax(tth))
        lam = float(getattr(self, "_last_wavelength", None) or 1.5406)
        label_gap = max(0.12, 0.012 * max(xhi - xlo, 1e-6))
        for i, row in enumerate(rows):
            if row.refined_tth is not None:
                raw_t = np.asarray(row.refined_tth, dtype=float)
                raw_i = np.asarray(row.refined_intensity, dtype=float)
                default_label = f"{row.path.stem} Bragg (refined cell)"
            else:
                self._align_row_zero(row)
                raw_t = np.asarray(row.tth, dtype=float)
                raw_i = np.asarray(row.intensity, dtype=float)
                default_label = f"{row.path.stem} Bragg positions"
            pkey = str(row.path)
            pc = phases_cfg.get(pkey) if isinstance(
                phases_cfg.get(pkey), dict) else {}
            if pc.get("show") is False:
                continue
            default_color = _PHASE_COLORS[i % len(_PHASE_COLORS)]
            color = str(pc.get("color") or default_color)
            label = str(pc.get("label") or default_label)
            try:
                poff = float(pc.get("offset") or 0.0)
            except (TypeError, ValueError):
                poff = 0.0
            rbase = base + poff * span
            keep = raw_i >= 0.02
            sticks_t = raw_t[keep]
            sticks_i = raw_i[keep]
            in_range = (sticks_t >= xlo) & (sticks_t <= xhi)
            sticks_t, sticks_i = sticks_t[in_range], sticks_i[in_range]
            ax.vlines(sticks_t, rbase, rbase + sticks_i * amp,
                      color=color, lw=stick_lw, alpha=stick_alpha,
                      label=label, zorder=3)
            if show_hkl:
                for xv, iv, lab in self._hkl_sticks_for_row(
                        row, xlo, xhi, lam, hkl_gap, label_gap):
                    top = rbase + max(0.0, min(1.0, iv)) * amp
                    try:
                        ax.text(xv, top + 0.015 * span, lab, rotation=90,
                                fontsize=hkl_font, color=color,
                                ha="center", va="bottom", clip_on=True,
                                zorder=4)
                    except Exception:              # noqa: BLE001
                        pass
        if len(rows) == 1:
            row = rows[0]
            ax.set_title(
                f"{row.path.stem} · relative score {row.score:.3f} "
                f"(coverage {row.coverage:.2f}, purity {row.purity:.2f})",
                fontsize=10.5)
        elif rows:
            ax.set_title(f"{len(rows)} candidate phases overlaid",
                         fontsize=10.5)
        else:
            ax.set_title("Observed pattern", fontsize=10.5)
        ax.set_xlabel("2θ (°)")
        ax.set_ylabel("Intensity (a.u.)")
        polish_axes(ax, label_size=9.5, tick_size=8.5)
        leg = ax.legend(fontsize=8.8, loc="best", frameon=False)
        polish_legend(leg, fontsize=8.8, frame=False)
        apply_figure_appearance(self.fig, self._appearance)
        self.fig.subplots_adjust(left=0.105, right=0.98, top=0.92,
                                 bottom=0.13)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def render_copy_for_workbench(self, style):
        """在独立 Figure 上重画一份当前物相图（供画图工作台副本用）。

        2026-12-30 用户："物相图改物相图外观没反应"——画图工作台里改的是
        副本的样式档案；这里用源工作台同一套渲染代码，把最新 style.phase
        画进一个全新 Figure，不改源 figure / 控件。
        """
        if self.curve is None:
            return None
        from copy import deepcopy as _deepcopy
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        class _SilentCanvas:
            def draw_idle(self, *a, **k):
                pass

            def draw(self, *a, **k):
                pass

        class _SilentZoom:
            def after_redraw(self, *a, **k):
                pass

        class _RenderProxy:
            # 不能 shallow-copy QWidget（PySide 不可 pickle）；只把重画方法
            # 绑到本代理，其余只读数据/辅助函数转给源工作台。
            def __init__(self, src, fig, opts):
                self._src = src
                self.fig = fig
                self._appearance = opts
                self.canvas = _SilentCanvas()
                self._zoom = _SilentZoom()

            def __getattr__(self, name):
                return getattr(self._src, name)

            def _draw(self, *a, **k):
                return type(self._src)._draw(self, *a, **k)

            def _draw_stacked(self, *a, **k):
                return type(self._src)._draw_stacked(self, *a, **k)

        fig = Figure(figsize=tuple(self.fig.get_size_inches()),
                     dpi=float(getattr(self.fig, "dpi", 100.0) or 100.0))
        FigureCanvasAgg(fig)
        opts = dict(self._appearance or {})
        phase_cfg = (style or {}).get("phase") if isinstance(style, dict) \
            else None
        opts["figure_style"] = {"phase": _deepcopy(phase_cfg or {})}
        proxy = _RenderProxy(self, fig, opts)
        rows = self.rows
        sel = getattr(self, "_selected_rows", None)
        if callable(sel):
            try:
                rows = sel()
            except Exception:                      # noqa: BLE001
                rows = self.rows
        proxy._draw(self.curve, rows)
        return fig

    def _edit_appearance(self):
        """[画图工作台…]：跳到画图工作台编辑物相筛选图的外观。"""
        if self.curve is None:
            return
        from xrd_toolkit.gui.plot_workbench import open_external_figure

        def _apply(opts):
            self._appearance = dict(opts or {})
            self._draw_selected()
            self._set_status("图外观已应用（导出也用这套外观）")

        open_external_figure(
            self.main, "external:phase", "物相筛选图",
            lambda: self.fig, lambda: dict(self._appearance), _apply,
            view_label="物相工作台图",
            render_copy=lambda style: self.render_copy_for_workbench(style))

    # ── 候选表复制 ──────────────────────────────────────────
    def _table_tsv(self, selected_only=False):
        """候选表的 TSV：表头 + 行（右键菜单与测试共用）。"""
        model = self.table.selectionModel()
        rows = (sorted({i.row() for i in model.selectedRows()})
                if selected_only and model is not None
                else list(range(self.table.rowCount())))
        header = [self.table.horizontalHeaderItem(col).text()
                  for col in range(self.table.columnCount())]
        lines = ["\t".join(header)]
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
            self._set_status("候选表没有可复制的行")
            return 0
        QApplication.clipboard().setText(text)
        _log(self.main, f"已复制候选表 {n} 行")
        return n

    def _table_menu(self, pos):
        menu = QMenu(self.table)
        act_sel = menu.addAction("复制选中行")
        act_all = menu.addAction("复制全部")
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        if chosen is act_sel:
            self._copy_table(True)
        elif chosen is act_all:
            self._copy_table(False)

    # ── 扣主相再筛（混合盐认第二相）──────────────────────────
    def _start_residual_screen(self):
        """先扣掉选中主相的峰，再对剩余峰筛第二相（后台任务）。"""
        row = self._selected_row()
        if row is None:
            self._set_status("先在候选表里选一个主相")
            return None
        if self.curve is None:
            self._set_status("当前没有可用的 1D 曲线")
            return None
        if self._task is not None:
            self._set_status("上一轮筛相还在跑，请稍候")
            return None
        # 零位由服务层用**选中的主相**重新估计：筛相的全局零位来自
        # 第一名，如果第一名不是主相，直接拿来会一根主相峰都扣不掉。
        zero = None
        tth = np.asarray(self.curve[0], dtype=float)
        y = np.asarray(self.curve[1], dtype=float)
        self.screen_btn.setEnabled(False)
        self._set_send_enabled(False)
        self.cell_btn.setEnabled(False)
        self.residual_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self._set_status("扣主相再筛中，请稍候…")
        _log(self.main, f"扣主相再筛：{row.path.stem}（零位自动估计）")

        task = None

        def done(result):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self._set_send_enabled(True)
            self.cell_btn.setEnabled(True)
            self.residual_btn.setEnabled(True)
            self.export_btn.setEnabled(True)
            self._show_residual(result)
            self.residual_label.setText("扣主相再筛结论：" + result.conclusion())
            self.residual_label.setVisible(True)
            self._set_status(result.conclusion())
            _log(self.main, f"扣主相再筛：{result.conclusion()}")

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self.screen_btn.setEnabled(True)
            self._set_send_enabled(True)
            self.cell_btn.setEnabled(True)
            self.residual_btn.setEnabled(True)
            self.export_btn.setEnabled(True)
            self._set_status(f"扣主相再筛失败：{message}")
            _log(self.main, f"扣主相再筛失败：{message}")

        # 残余筛相至少给 0.10° 容差：界面默认 0.04° 是同步辐射口径，
        # 实验室 Cu 数据的零位/峰位差常有 0.1–0.2°，0.04° 会一根主相
        # 峰都扣不掉（2026-12-03 D8 实测）。
        residual_tol = max(float(self.tolerance.value()), 0.10)
        task = BackgroundTask(
            _residual_worker, tth, y, self.lib_dir, row.path, zero,
            residual_tol, float(self.prominence.value()),
            float(self.min_distance.value()),
            float(self.tmin_spin.value()),
            float(self._last_wavelength or 1.5406),
            self._target_kalpha2(),
            on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()
        return None

    def _show_residual(self, result):
        """非模态报告：结论 + 候选 + 未解释峰；可复制/保存。"""
        old = getattr(self, "_residual_dialog", None)
        if old is not None:
            try:
                old.close()
            except Exception:                  # noqa: BLE001
                pass
        dlg = QDialog(self)
        dlg.resize(840, 620)
        dialog_style.prepare_dialog(
            dlg, title=f"扣主相再筛：{result.main_name}", modal=False)
        lay = QVBoxLayout(dlg)
        summary = QLabel(result.conclusion())
        summary.setWordWrap(True)
        theme.hint(summary)
        lay.addWidget(summary)
        text = result.report()
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        lay.addWidget(view, 1)
        copy = QPushButton("复制报告")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))

        def _save():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            start = dialog_style.last_dir("phase_report")
            default = start / f"residual_phase_id_{result.main_name}_{stamp}.txt"
            path, _ = QFileDialog.getSaveFileName(
                dlg, "保存扣主相再筛报告", str(default), "文本 (*.txt)",
                options=QFileDialog.DontUseNativeDialog)
            if not path:
                return
            dialog_style.remember_dir("phase_report", path)
            p = Path(path).expanduser()
            if p.is_dir():
                p = p / default.name
            if p.suffix.lower() != ".txt":
                p = p.with_suffix(".txt")
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
            except OSError as err:             # noqa: BLE001
                QMessageBox.critical(dlg, "保存失败", user_error_text(err))
                return
            self._set_status(f"已保存报告：{p.name}")

        save = QPushButton("保存报告…")
        theme.style_save_button(save)
        save.clicked.connect(_save)
        dialog_style.close_footer(dlg, lay, extra_buttons=(copy, save))
        self._residual_dialog = dlg
        dlg.show()

    # ── 送去精修 ────────────────────────────────────────────
    def _refine_selected_cell(self):
        """峰位级晶胞精修（七个晶系）；结果显示在非模态对话框。"""
        row = self._selected_row()
        if row is None:
            self._set_status("先在候选表里选一个相")
            return None
        manual = _parse_peak_text(self.manual_peaks_edit.text())
        observed = (manual if manual.size >= 3
                    else (None if self.obs_t is None
                          else np.asarray(self.obs_t, dtype=float)))
        if observed is None or observed.size < 3:
            self._set_status("还没有观测峰：先点 [开始筛相]，"
                             "或用「按选中相自动找峰」")
            return None
        wavelength = self._last_wavelength
        if wavelength is None:
            try:
                wavelength = float(
                    _collect_geometry(self.main)["wavelength_m"] * 1e10)
            except (KeyError, TypeError):
                self._set_status("当前几何没有波长：在参数栏顶部「几何」里选一条（普通 Cu 靶选 cu_lab_1d）")
                return None
        # 自动找峰已经估过零位时，把它作为晶胞精修的初始匹配零位；
        # 否则整体偏移 0.2–0.4° 的峰会在“粗匹配”阶段被当成没有峰。
        zero0 = 0.0
        if (manual.size >= 3 and self._auto_peak_zero is not None
                and self._auto_peak_row is row):
            zero0 = float(self._auto_peak_zero)
        elif row.zero_deg is not None:
            zero0 = float(row.zero_deg)
        elif self._zero_used is not None:
            zero0 = float(self._zero_used)
        try:
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation.cell_refine import refine_cell
            structure = load_structure(str(row.path))
            refine_k = bool(
                getattr(self, "refine_k_chk", None) is not None
                and self.refine_k_chk.isEnabled()
                and self.refine_k_chk.isChecked())
            try:
                result = refine_cell(
                    structure, observed, wavelength=float(wavelength),
                    match_tol_deg=float(self.tolerance.value()), max_hkl=12,
                    zero0=zero0, refine_displacement=refine_k)
            except Exception:
                if not refine_k:
                    raise
                # k 多一个自由参数，峰少时先保证能出晶胞；退回只修 zero
                result = refine_cell(
                    structure, observed, wavelength=float(wavelength),
                    match_tol_deg=float(self.tolerance.value()), max_hkl=12,
                    zero0=zero0, refine_displacement=False)
                _log(self.main,
                     "峰位精修晶胞：样品位移 k 拟合失败/峰数不足，"
                     "已自动退回只修 zero")
        except Exception as err:                   # noqa: BLE001
            self._set_status(f"峰位精修晶胞失败：{user_error_text(err)}")
            _log(self.main, f"峰位精修晶胞失败：{user_error_text(err)}")
            return None
        # 2026-11-14：精修结果不写回 CIF/候选，但**叠加图**改用它重画——
        # 筛相的 scale 是粗扫的各向同性缩放，非立方相/晶胞略有差异时会
        # 把理论峰间距拉宽（低角偏左、高角偏右）；精修晶胞+零位能对齐。
        applied = False
        sticks = self._refined_sticks(row, result, float(wavelength))
        if sticks is not None:
            row.refined_tth, row.refined_intensity = sticks
            row.refined_note = f"精修晶胞 a={result.cell.get('a', float('nan')):.4f}"
            applied = True
            self._draw_selected()
        self._show_cell_refine(result, row, applied=applied)
        self._set_status(
            f"峰位精修晶胞：{row.path.stem} {result.system}，"
            f"匹配 {len(result.matches)} 根，RMS {result.rms_deg:.4f}°"
            f"，k {result.displacement_deg:+.4f}°"
            + ("；叠加图已按精修晶胞重画" if applied else ""))
        _log(self.main, f"峰位精修晶胞：{row.path.stem}（{result.system}）"
                        f" 匹配 {len(result.matches)} 根，"
                        f"RMS {result.rms_deg:.4f}°"
                        + ("；叠加图已按精修晶胞重画" if applied else ""))
        return result

    def _refined_sticks(self, row, result, wavelength):
        """用精修晶胞 + 零位重算该相的理论峰位（只给叠图用）。"""
        try:
            from pymatgen.core import Lattice, Structure
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation import phase_search as ps
            structure = load_structure(str(row.path))
            cell = result.cell
            lattice = Lattice.from_parameters(
                float(cell["a"]), float(cell["b"]), float(cell["c"]),
                float(cell["alpha"]), float(cell["beta"]),
                float(cell["gamma"]))
            refined = Structure(
                lattice, structure.species, structure.frac_coords,
                site_properties=structure.site_properties,
                coords_are_cartesian=False)
            if self.curve is None or len(self.curve[0]) == 0:
                return None
            tth = np.asarray(self.curve[0], dtype=float)
            d0, inten = ps.reflection_data(
                refined, float(wavelength), float(np.min(tth)),
                float(np.max(tth)))
            st, si = ps.scaled_positions(
                d0, inten, float(wavelength), 1.0,
                float(result.zero_deg))
            st = np.asarray(st, dtype=float)
            k = float(getattr(result, "displacement_deg", 0.0) or 0.0)
            if k:
                st = st + k * np.cos(np.radians(st) / 2.0)
            return (st, np.asarray(si, dtype=float))
        except Exception as err:                   # noqa: BLE001
            _log(self.main, f"精修晶胞叠图失败：{user_error_text(err)}")
            return None

    def _auto_peaks_selected(self):
        """按选中 CIF 的强线自动找峰，并给出精修门槛。"""
        row = self._selected_row()
        if row is None:
            self._set_status("先在候选表里选一个相")
            return None
        if self.curve is None:
            self._set_status("还没有曲线")
            return None
        wavelength = self._last_wavelength
        if wavelength is None:
            try:
                wavelength = float(
                    _collect_geometry(self.main)["wavelength_m"] * 1e10)
            except (KeyError, TypeError):
                self._set_status("当前几何没有波长")
                return None
        try:
            from xrd_toolkit.simulation import load_structure
            structure = load_structure(str(row.path))
            zero0 = (float(row.zero_deg)
                     if row.zero_deg is not None
                     else float(self._zero_used or 0.0))
            found = auto_peaks_for_candidate(
                structure, self.curve[0], self.curve[1],
                float(wavelength), scale=1.0, zero=zero0,
                tol=max(0.12, min(0.20,
                              1.5 * float(self.tolerance.value()))))
        except Exception as err:                  # noqa: BLE001
            self._set_status(f"自动找峰失败：{user_error_text(err)}")
            _log(self.main, f"按选中相自动找峰失败：{user_error_text(err)}")
            return None
        if found.peaks.size:
            self.manual_peaks_edit.setText(
                ", ".join(f"{v:.4f}" for v in found.peaks))
            self._auto_peak_zero = float(found.zero)
            self._auto_peak_row = row
        else:
            self._auto_peak_zero = None
            self._auto_peak_row = None
        self._show_auto_peaks(row, found)
        if found.enough_zero:
            self.cell_btn.setEnabled(True)
            self._set_status(
                f"自动找峰：{row.path.stem} 找到 {len(found.found)} 根，"
                f"达到所需峰数（只 zero 需 {found.min_zero} 根，"
                f"zero+k 需 {found.min_k} 根）；可点 [峰位精修晶胞]")
        else:
            self.cell_btn.setEnabled(False)
            self._set_status(
                f"自动找峰：{row.path.stem} 找到 {len(found.found)} 根，"
                f"低于精修所需峰数（只 zero 需 {found.min_zero} 根，"
                f"zero+k 需 {found.min_k} 根）")
        _log(self.main,
             f"候选验证：{row.path.stem} 找到 {len(found.found)} 根，"
             f"所需峰数 zero={found.min_zero}/k={found.min_k}")
        return found

    def _show_auto_peaks(self, row, found):
        lines = [
            "=== 按选中相自动找峰（候选验证） ===",
            f"CIF: {row.path}",
            f"找到: {len(found.found)} 根；"
            f"精修所需峰数: 只 zero {found.min_zero} 根 / zero+k "
            f"{found.min_k} 根",
            f"全局解: scale={found.scale:.5f} zero={found.zero:+.4f}°",
            "找到的峰: " + " ".join(f"{a:.4f}" for a, _c, _r in found.found),
            "未找到的理论线: "
            + (" ".join(f"{c:.4f}" for c, _i, _r in found.missing)
               if found.missing else "（无）"),
            "",
            "说明：这是候选相验证，不是重新排名；未解释的观测峰不参与",
            "这里的找峰，报告里的“未找到理论线”仍需人工判断。",
        ]
        text = "\n".join(lines)
        dlg = QDialog(self)
        dlg.resize(760, 480)
        dialog_style.prepare_dialog(
            dlg, title=f"自动找峰：{row.path.stem}", modal=False)
        lay = QVBoxLayout(dlg)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        lay.addWidget(view, 1)
        copy = QPushButton("复制")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        dialog_style.close_footer(dlg, lay, extra_buttons=(copy,))
        self._auto_peak_dialog = dlg
        dlg.show()

    def _show_cell_refine(self, result, row, applied=False):
        old = getattr(self, "_cell_dialog", None)
        if old is not None:
            try:
                old.close()
            except Exception:                      # noqa: BLE001
                pass
        dlg = QDialog(self)
        dlg.resize(760, 560)
        dialog_style.prepare_dialog(
            dlg, title=f"峰位精修晶胞：{row.path.stem}", modal=False)
        lay = QVBoxLayout(dlg)
        note = (
            "结果不写回 CIF/候选；叠加图已按这次精修的晶胞 + 零位"
            "（以及样品位移 k）重画（只改显示，重新筛相后恢复筛相晶胞）。\n\n"
            if applied else
            "结果不写回 CIF/候选，只作检查与交接（叠加图未改）。\n\n")
        text = note + result.report()
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(text)
        lay.addWidget(view, 1)
        copy = QPushButton("复制报告")
        copy.clicked.connect(
            lambda: QApplication.clipboard().setText(text))

        def _save():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            start = dialog_style.last_dir("phase_report")
            default = start / f"cell_refine_{row.path.stem}_{stamp}.txt"
            path, _ = QFileDialog.getSaveFileName(
                dlg, "保存峰位精修晶胞报告", str(default), "文本 (*.txt)",
                options=QFileDialog.DontUseNativeDialog)
            if not path:
                return
            dialog_style.remember_dir("phase_report", path)
            p = Path(path).expanduser()
            if p.is_dir():
                p = p / f"cell_refine_{row.path.stem}_{stamp}.txt"
            if p.suffix.lower() != ".txt":
                p = p.with_suffix(".txt")
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
            except OSError as err:                 # noqa: BLE001
                QMessageBox.critical(dlg, "保存失败", user_error_text(err))
                return
            self._set_status(f"已保存报告：{p.name}")

        save = QPushButton("保存报告…")
        theme.style_save_button(save)
        save.clicked.connect(_save)
        dialog_style.close_footer(dlg, lay, extra_buttons=(copy, save))
        self._cell_dialog = dlg
        dlg.show()

    def _save_figure(self):
        """存当前候选叠加图（与面板 [保存图片…] 同一套格式）。"""
        from xrd_toolkit.gui.plot_export import save_figure_with_options
        if not self.rows:
            self._set_status("还没有筛相结果；先点 [开始筛相]")
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        saved = save_figure_with_options(
            self.main, self.fig, f"phase_screen_{stamp}",
            title="保存筛相图", on_edit=self._edit_appearance)
        if saved is not None:
            self._set_status(f"已保存 {saved.name}")

    def _send_to_refine(self):
        """现有入口：当前行作主相送去精修（行为保持不变）。"""
        row = self._selected_row()
        if row is None:
            self._set_status("先在候选表里点一行")
            return
        self._enter_refine_with(row, ())

    def _make_multi_send_dialog(self, rows, current_row):
        """可替换的确认框工厂（测试直接替换 exec/返回值）。"""
        editor = getattr(self.main, "refine_editor", None)
        chk = getattr(editor, "chk_extra_lebail", None)
        default_lebail = bool(chk.isChecked()) if chk is not None else True
        return _MultiSendDialog(
            rows, current_row=current_row, parent=self,
            default_lebail=default_lebail)

    def _multi_send_to_refine(self):
        """多选候选：弹确认框选主相 + 勾选其他相，一起送进精修工作台。"""
        rows = self._selected_rows()
        if len(rows) < 2:
            self._set_status(
                "先在候选表里多选主相和其他相（按住 Ctrl/Cmd），"
                "再点 [多相送去精修…]；只送一个相请用 [送去精修]")
            return None
        current = self._selected_row()
        if current is None or not any(row is current for row in rows):
            current = rows[0]
        dlg = self._make_multi_send_dialog(rows, current)
        if dlg.exec() != QDialog.Accepted:
            return None
        main_row = dlg.main_row()
        extra_rows = dlg.extra_rows()
        if main_row is None or not extra_rows:
            return None
        self._enter_refine_with(main_row, extra_rows)
        return None

    def _enter_refine_with(self, row, extra_rows=()):
        """公共发送链路：row 作主相；extra_rows 逐个追加为其他相。

        原有 [送去精修] 传 extra_rows=()，所以行为保持原样；多相确认框
        传入勾选的其他相，仍走同一套曲线/CIF 预选与工作台切换。
        """
        if row is None:
            self._set_status("先在候选表里点一行")
            return False
        main_path = _row_cif_path(row)
        curve_key = self.curve_combo.currentData()
        if str(curve_key or "").startswith("product:"):
            # 文件栏的 1D 产物：先读缓存开一张 1D 面板，再交给精修。
            source = self._product_sources.get(curve_key)
            if source is None:
                self._set_status("这条 1D 产物已失效，请重新选曲线")
                return False
            from xrd_toolkit.gui.plot_views import _open_product_panel
            panel_key = _open_product_panel(self.main, source)
            if panel_key not in self.main.plot_docks:
                self._set_status("无法读取该 1D 产物（文件可能已被删除）")
                return False
            self.refresh_curves()
            idx = self.curve_combo.findData(panel_key)
            if idx >= 0:
                self.curve_combo.setCurrentIndex(idx)
            curve_key = panel_key
        if str(curve_key or "").startswith("file:") or self._selected_dock() is None:
            self._set_status("文件曲线没有对应的 1D 面板，不能直接送去精修")
            return False
        # 2026-11-18 用户："点送去精修会闪一瞬全屏空白"——先在工作台
        # 显示之前把曲线/CIF 选好，第一帧就是观测曲线。
        try:
            from xrd_toolkit.gui.app import prepare_refine_source
            prepare_refine_source(self.main, curve_key, str(main_path))
        except Exception as err:                   # noqa: BLE001
            self._set_status(f"送去精修失败：{user_error_text(err)}")
            return False
        self.main.phase_btn.setChecked(False)      # 退出物相模式
        self.main.refine_btn.setChecked(True)      # 进入精修模式
        editor = getattr(self.main, "refine_editor", None)
        if editor is None:
            self._set_status("精修工作台没打开")
            return False
        editor.set_source(curve_key, str(main_path))
        extras = list(extra_rows or ())
        if not extras:
            _log(self.main, f"已把 {main_path.stem} 送去精修"
                            f"（{self.curve_combo.currentText()}）")
            return True
        added = []
        skipped = []
        for extra in extras:
            extra_path = _row_cif_path(extra)
            if _same_cif_path(extra_path, main_path):
                skipped.append(f"{extra_path.stem}（与主相相同）")
                continue
            if not extra_path.is_file():
                skipped.append(f"{extra_path.stem}（文件不存在）")
                continue
            if editor.add_extra_phase(extra_path):
                added.append(extra_path.stem)
            else:
                skipped.append(f"{extra_path.stem}（已存在或不可加入）")
        parts = [f"其他相：{'、'.join(added) if added else '无'}"]
        if skipped:
            parts.append(f"跳过：{'、'.join(skipped)}")
        if added:
            mode = ("Le Bail"
                    if getattr(editor, "chk_extra_lebail", None) is not None
                    and editor.chk_extra_lebail.isChecked() else "结构因子")
            parts.append(f"默认{mode}，可在 [其他相（多相）…] 逐相改选项")
        detail = "；".join(parts)
        editor._set_status(f"已选好曲线与结构；已带入{detail}")
        _log(self.main,
             f"已把 {main_path.stem} 送去精修"
             f"（{self.curve_combo.currentText()}）；带入{detail}")
        return True

    def _write_phase_csv(self, path):
        """写候选表 CSV；返回实际路径（校验/建目录/原子替换）。

        路径是文件夹或没有后缀时自动补文件名 / .csv；先写同目录临时文件
        再 os.replace，避免半截文件，也把 EBADF 这类怪路径挡在 try 里。
        """
        p = Path(path).expanduser()
        if p.is_dir():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            p = p / f"phase_screen_{stamp}.csv"
        if p.suffix.lower() not in (".csv", ".txt"):
            p = p.with_suffix(".csv")
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        try:
            with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write("# XRD Toolkit phase screen\n")
                fh.write(f"# curve: {self.curve_combo.currentText()}\n")
                fh.write(f"# library: {self.lib_dir}\n")
                required, possible = self._element_texts()
                fh.write(f"# elements: {self._elements_union_text() or '(all)'}\n")
                fh.write(f"# elements_required: {required or '-'}\n")
                fh.write(f"# elements_possible: {possible or '-'}\n")
                for miss in getattr(self, "near", []):
                    fh.write(
                        f"# excluded_by_elements: {miss.name}"
                        f" (extra {'/'.join(miss.extra) or '-'})"
                        f" score={miss.score:.6f}\n")
                fh.write("# wavelength_A: "
                         f"{float(self._last_wavelength or 0.0):.6f}\n")
                fh.write("# generated: "
                         f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                writer = csv.writer(fh)
                writer.writerow(["phase", "score", "score_absolute",
                                 "coverage", "purity", "chemistry_factor",
                                 "required_hit", "missing_required",
                                 "scale", "note", "path"])
                for row in self.rows:
                    writer.writerow([
                        row.path.stem, f"{row.score:.6f}",
                        f"{row.raw_score:.6f}",
                        f"{row.coverage:.6f}", f"{row.purity:.6f}",
                        f"{row.chemistry_factor:.6f}",
                        f"{row.required_hit:.6f}",
                        "/".join(row.missing),
                        f"{row.scale:.6f}", getattr(row, "note", ""),
                        str(row.path)])
            os.replace(tmp, p)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return p

    def _export_results(self, path, *, fallback=True):
        """把候选表写成 CSV（path 必给；界面按钮走 _export_csv_dialog）。"""
        if not self.rows:
            self._set_status("还没有可导出的筛相结果；先点 [开始筛相] 出候选")
            return
        try:
            actual = self._write_phase_csv(path)
        except OSError as err:
            if not fallback:
                self._set_status(f"导出失败：{user_error_text(err)}")
                return
            fallback_dir = paths.default_outputs_dir()
            stamp = time.strftime("%Y%m%d-%H%M%S")
            try:
                actual = self._write_phase_csv(
                    fallback_dir / f"phase_screen_{stamp}.csv")
            except OSError as err2:
                self._set_status(f"导出失败：{user_error_text(err2)}")
                return
            self._set_status(
                f"原位置不可用（{user_error_text(err)}），"
                f"已导出到 {actual}")
            _log(self.main,
                 f"筛相结果原位置写不进（{err}），已回退到 {actual}")
            return
        self._set_status(f"已导出 {actual.name}（{len(self.rows)} 行）")
        _log(self.main, f"筛相结果已导出：{actual}")
        return actual

    def _export_csv_dialog(self):
        """弹出保存对话框选择候选表 CSV 位置（默认在 outputs 目录）。"""
        if not self.rows:
            self._set_status("还没有可导出的筛相结果；先点 [开始筛相] 出候选")
            return None
        stamp = time.strftime("%Y%m%d-%H%M%S")
        default_dir = dialog_style.last_dir(
            "phase_csv", paths.default_outputs_dir())
        try:
            default_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        default_path = default_dir / f"phase_screen_{stamp}.csv"
        path, _selected = QFileDialog.getSaveFileName(
            self, "导出候选表 CSV", str(default_path),
            "CSV (*.csv);;文本 (*.txt);;所有文件 (*)",
            options=QFileDialog.DontUseNativeDialog)
        if not path:
            self._set_status("已取消导出")
            return None
        dialog_style.remember_dir("phase_csv", path)
        return self._export_results(path)

    def _clear_residual_note(self):
        """清掉上一次 [扣主相再筛] 的常驻结论（换曲线/相库/重新筛时）。"""
        label = getattr(self, "residual_label", None)
        if label is not None:
            label.clear()
            label.setVisible(False)
        self._clear_quality_hint()

    def _clear_quality_hint(self):
        label = getattr(self, "quality_hint", None)
        if label is not None:
            label.clear()
            label.setToolTip("")
            label.setVisible(False)

    def _set_status(self, text):
        self.status.setText(text)

    # ── 筛相进度条（2026-11-17）─────────────────────────────
    def _show_screen_progress(self, total: int = 1) -> None:
        bar = getattr(self, "screen_bar", None)
        if bar is None:
            return
        self._screen_progress_state = {}
        bar.setRange(0, max(1, int(total)))
        bar.setValue(0)
        bar.setFormat("筛相准备中…")
        bar.setVisible(True)
        self._screen_timer.start()

    def _poll_screen_progress(self) -> None:
        """定时器读 worker 写的共享 dict → 推进度条（不跨线程碰 Qt）。"""
        bar = getattr(self, "screen_bar", None)
        state = getattr(self, "_screen_progress_state", None) or {}
        if bar is None or not state.get("total"):
            return
        total = max(1, int(state["total"]))
        done = min(total, max(0, int(state.get("done", 0))))
        bar.setRange(0, total)
        bar.setValue(done)
        bar.setFormat(f"{state.get('label') or '筛相'} %v/%m")

    def _hide_screen_progress(self) -> None:
        timer = getattr(self, "_screen_timer", None)
        if timer is not None:
            timer.stop()
        bar = getattr(self, "screen_bar", None)
        if bar is not None:
            bar.setVisible(False)


def _labeled_row(text, widget):
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    row.addWidget(QLabel(text))
    row.addWidget(widget, 1)
    return row
