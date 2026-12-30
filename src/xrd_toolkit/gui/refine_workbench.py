"""全谱精修中央工作台（2026-10-30）。

打开方式：工具栏 [精修]。内容和掩膜工作台一样装进中央 MDI 子窗口
（不是独立窗口，也不占参数面板的一页）：精修要同时看曲线、参数表和
差值图，塞进窄面板会太挤。进入时收起参数坞和日志坞，退出只隐藏
子窗口，曲线/结果都留着。

布局：

       顶部  曲线 [下拉] [用当前图]   结构 [下拉] [打开 CIF…] [内置相库] [相库…]
         几何 [下拉]   λ = … Å（几何可在这里直接切换；旧结果会提示重做）
    ┌──────────────┬────────────────────────────────────┐
    │ 精修选项      │ 观测 / 计算 / 背景                │
    │ 背景          │ obs − calc 差值                    │
    │ [开始精修]    │ 布拉格刻度                         │
    │ Rwp           ├────────────────────────────────────┤
    │               │ 参数表 | 报告                      │
    └──────────────┴────────────────────────────────────┘
    状态行

数据来源：选中的 1D 面板的**积分曲线**（`last_tth` / `last_intensity`，
不是画出来的处理链结果）。背景由工作台自己估计，避免和处理页的扣背景
叠成二次相减。波长取当前几何配置条目。

精修本身走 `simulation.fit.fit_pattern`（与命令行脚本同一个引擎），
放在后台线程跑，界面不卡。
"""
import csv
import json
import os
import re
import threading
import time
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QInputDialog, QLineEdit, QListWidget,
    QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QTabWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from xrd_toolkit import config, paths
from xrd_toolkit.gui import dialog_style
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.files.open_figures import set_workbench_open
from xrd_toolkit.gui.figure_appearance import (
    apply_figure_appearance, edit_figure_appearance)
from xrd_toolkit.gui.figure_zoom import (
    FigureZoomController, attach_canvas_nav)
from xrd_toolkit.gui.panel_state import _collect_geometry, _log, set_geometry
from xrd_toolkit.gui.panel_widgets import _BelowCombo, _WrappedLabel
from xrd_toolkit.gui.plot_export import save_figure_with_options
from xrd_toolkit.gui.refine_history import (
    HISTORY_LIMIT, HistoryDialog, append_history, make_history_entry,
    normalize_history)
from xrd_toolkit.gui.structure_3d import (
    Structure3DView, build_structure_scene)
from xrd_toolkit.gui import theme
from xrd_toolkit.gui.polish import GlassSplitter
from xrd_toolkit.gui.theme import section_header, set_role
from xrd_toolkit.gui.tasks import BackgroundTask, user_error_text
from xrd_toolkit.services.background import estimate_baseline_sliding
from xrd_toolkit.services.curve_qc import find_isolated_spikes
from xrd_toolkit.services.instrument_baseline import (
    baseline_names, baseline_record, remove_named_baseline,
    save_named_baseline, set_active_baseline, suggested_name)
from xrd_toolkit.simulation.plot_style import polish_axes

# 拟合图本身改由 simulation.plots.draw_fit 画（配色/标注都在那边），
# 这里只留"拟合前观测曲线"用的深墨色。
_OBS_COLOR = "#1f2933"


def _path_identity(path) -> str:
    """CIF 路径归一（避免相对路径/软链接把同一份 CIF 重复加入）。"""
    text = str(path or "").strip()
    if not text:
        return ""
    try:
        resolved = Path(text).expanduser().resolve()
    except OSError:
        resolved = Path(text).expanduser().absolute()
    return os.path.normcase(str(resolved))


def _combo_cif_index(combo, cif_path) -> int:
    """按路径找结构下拉项：先精确匹配，再按归一化路径匹配。"""
    if not cif_path:
        return -1
    idx = combo.findData(str(Path(str(cif_path)).expanduser()))
    if idx >= 0:
        return idx
    key = _path_identity(cif_path)
    if not key:
        return -1
    for i in range(combo.count()):
        data = combo.itemData(i)
        if data and _path_identity(data) == key:
            return i
    return -1


def _extra_phase_labels(paths) -> list:
    """给其他相 CIF 生成唯一标签（任意相库/文件名都不撞：默认 stem 第一段，
    重名时退回完整 stem 再加序号；冒号替换避免与 label:param 冲突）。"""
    used = set()
    labels = []
    for raw in paths:
        stem = Path(str(raw)).stem or "extra"
        base = (stem.split("_")[0] or stem).replace(":", "_")
        label = base
        full = stem.replace(":", "_")
        if label in used:
            label = full
        n = 2
        while label in used:
            label = f"{full}_{n}"
            n += 1
        used.add(label)
        labels.append(label)
    return labels


def _finite_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _site_refinement_rows(model, result=None) -> list:
    """SiteModel + FitResult → 每个位点的初值/修后/Δ/esd（纯函数，无 Qt）。

    坐标参数是沿 orbit.basis 的位移系数，这里换算成代表位点的绝对
    分数坐标；Δ 用未绕回的位移（避免 0/1 周期边界误判）。占位参数
    occ_<位点> 是总占位绝对值（初值 orbit.base_occ）。
    """
    params = (getattr(result, "params", None) or {}) \
        if result is not None else {}
    stderr = (getattr(result, "stderr", None) or {}) \
        if result is not None else {}
    rows = []
    for orbit in model.orbits.values():
        row = {
            "label": orbit.label,
            "wyckoff": orbit.wyckoff,
            "n_free": int(orbit.n_free),
            "n_equiv": len(orbit.indices),
            "params": tuple(orbit.params),
            "base_xyz": tuple(float(v) for v in orbit.base),
            "final_xyz": None,
            "delta_xyz": None,
            "coord_esd_xyz": None,
            "coord_esd_note": "",
            "coord_refined": False,
            "delta_angstrom": None,
            "base_occ": float(orbit.base_occ),
            "final_occ": float(orbit.base_occ),
            "delta_occ": None,
            "occ_esd": None,
            "occ_refined": False,
        }
        if result is not None and orbit.params:
            vals = [_finite_float(params.get(name))
                    for name in orbit.params]
            if all(v is not None for v in vals):
                coeffs = np.asarray(vals, dtype=float)
                disp = np.asarray(orbit.basis, dtype=float) @ coeffs
                if np.all(np.isfinite(disp)):
                    final = (orbit.base + disp) % 1.0
                    row["final_xyz"] = tuple(float(v) for v in final)
                    row["delta_xyz"] = tuple(float(v) for v in disp)
                    row["coord_refined"] = True
                    # 轴向基（x_Fe5/z_Fe5）可直接给逐轴 esd；斜方向基
                    # （c0_…）只给方向系数 esd，不硬拆成假 xyz esd。
                    axis_esd = {}
                    axis_aligned = True
                    for j, pname in enumerate(orbit.params):
                        vec = np.asarray(orbit.basis[:, j], dtype=float)
                        axis = None
                        for i, _name in enumerate("xyz"):
                            if (abs(abs(vec[i]) - 1.0) < 1e-8
                                    and np.all(np.abs(
                                        vec[np.arange(3) != i]) < 1e-8)):
                                axis = i
                                break
                        if axis is None or axis in axis_esd:
                            axis_aligned = False
                            break
                        axis_esd[axis] = _finite_float(
                            stderr.get(pname))
                    if axis_aligned:
                        row["coord_esd_xyz"] = tuple(
                            axis_esd.get(i) for i in range(3))
                    else:
                        parts = []
                        for pname in orbit.params:
                            esd = _finite_float(stderr.get(pname))
                            parts.append(
                                f"{pname} ±{esd:.5f}"
                                if esd is not None else f"{pname} ±—")
                        row["coord_esd_note"] = "方向 " + "，".join(parts)
                    try:
                        cart = model.structure.lattice.get_cartesian_coords(
                            disp)
                        dist = float(np.linalg.norm(cart))
                        if np.isfinite(dist):
                            row["delta_angstrom"] = dist
                    except Exception:                  # noqa: BLE001
                        pass
        if result is not None and orbit.occ_param in params:
            val = _finite_float(params.get(orbit.occ_param))
            if val is not None:
                row["occ_refined"] = True
                row["final_occ"] = float(val)
                row["delta_occ"] = float(val) - row["base_occ"]
                row["occ_esd"] = _finite_float(
                    stderr.get(orbit.occ_param))
        rows.append(row)
    return rows


def _fmt_fixed_num(value, digits=5) -> str:
    number = _finite_float(value)
    if number is None:
        return "—"
    if abs(number) < 0.5 * 10.0 ** (-digits):
        number = 0.0
    return f"{number:.{digits}f}"


def _fmt_signed_num(value, digits=5) -> str:
    number = _finite_float(value)
    if number is None:
        return "—"
    if abs(number) < 0.5 * 10.0 ** (-digits):
        return f"{0.0:.{digits}f}"
    return f"{number:+.{digits}f}"


def _fmt_site_vector(values, *, signed=False, digits=5) -> str:
    parts = []
    for value in values:
        if signed:
            parts.append(_fmt_signed_num(value, digits))
        else:
            parts.append(_fmt_fixed_num(value, digits))
    return "  ".join(parts)


def _format_site_coord_text(row) -> str:
    lines = [f"初值  {_fmt_site_vector(row.get('base_xyz') or ())}"]
    if row.get("coord_refined"):
        lines.append(f"精修  {_fmt_site_vector(row.get('final_xyz') or ())}")
        lines.append(
            f"Δ     {_fmt_site_vector(row.get('delta_xyz') or (), signed=True)}")
        esd_xyz = row.get("coord_esd_xyz")
        if esd_xyz is not None:
            parts = []
            for value in esd_xyz:
                number = _finite_float(value)
                parts.append("—" if number is None
                             else f"±{number:.5f}")
            lines.append("esd   " + "  ".join(parts))
        elif row.get("coord_esd_note"):
            lines.append("esd   " + str(row["coord_esd_note"]))
        dist = _finite_float(row.get("delta_angstrom"))
        if dist is not None:
            lines.append(f"|Δ| ≈ {dist:.4f} Å")
    elif int(row.get("n_free") or 0) == 0:
        lines.append("精修  固定（特殊位置）")
    else:
        lines.append("精修  —（未精修）")
    return "\n".join(lines)


def _format_site_occ_text(row) -> str:
    lines = [f"初值  {_fmt_fixed_num(row.get('base_occ'), 4)}"]
    if row.get("occ_refined"):
        lines.append(
            f"精修  {_fmt_fixed_num(row.get('final_occ'), 4)}")
        esd = _finite_float(row.get("occ_esd"))
        esd_text = "—" if esd is None else f"±{esd:.4f}"
        lines.append(
            f"Δ     {_fmt_signed_num(row.get('delta_occ'), 4)}  {esd_text}")
    else:
        lines.append("精修  —（未精修）")
    return "\n".join(lines)


def _safe_filename_part(text, fallback="structure") -> str:
    raw = str(text or "").strip()
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", raw).strip(" .")
    return cleaned or fallback


def _unique_output_path(path) -> Path:
    """同名文件不覆盖：已存在时自动加 _2/_3…。"""
    path = Path(path)
    if not path.exists():
        return path
    for i in range(2, 10000):
        candidate = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path


class _StructureExportDialog(QDialog):
    """3D 结构预览保存选项：勾选要保存的图/CSV 与显示项。"""

    def __init__(self, parent=None, *, cif_name="", has_result=False,
                 view=None, default_dir="", default_prefix=""):
        super().__init__(parent)
        self.resize(580, 540)
        dialog_style.prepare_dialog(self, title="保存 3D 结构 / 数据",
                                    modal=True)
        self._view = view
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        hint = QLabel(
            "选择要保存的内容（可多选）。3D 图按当前视角和下面勾选的"
            "显示项渲染，不会改动界面上的显示开关。")
        hint.setWordWrap(True)
        theme.hint(hint)
        lay.addWidget(hint)
        if cif_name:
            cif_label = QLabel(f"当前结构：{cif_name}")
            theme.hint(cif_label)
            lay.addWidget(cif_label)

        image_box = QGroupBox("3D 结构图")
        image_lay = QVBoxLayout(image_box)
        image_lay.setSpacing(6)
        row1 = QHBoxLayout()
        self.chk_image = QCheckBox("导出 3D 结构图")
        self.chk_image.setChecked(True)
        row1.addWidget(self.chk_image)
        row1.addWidget(QLabel("格式"))
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItem("PNG 位图", "png")
        self.fmt_combo.addItem("SVG 矢量", "svg")
        row1.addWidget(self.fmt_combo)
        row1.addWidget(QLabel("分辨率"))
        self.scale_combo = QComboBox()
        self.scale_combo.addItem("1×（当前视图）", 1)
        self.scale_combo.addItem("2×", 2)
        self.scale_combo.addItem("3×", 3)
        row1.addWidget(self.scale_combo)
        row1.addStretch(1)
        image_lay.addLayout(row1)
        row2 = QHBoxLayout()
        self.chk_transparent = QCheckBox("透明背景")
        self.chk_legend = QCheckBox("图内包含元素图例")
        self.chk_legend.setChecked(True)
        row2.addWidget(self.chk_transparent)
        row2.addWidget(self.chk_legend)
        row2.addStretch(1)
        image_lay.addLayout(row2)
        row3 = QHBoxLayout()
        self.chk_compare = QCheckBox("包含初值虚影与位移箭头")
        self.chk_bonds = QCheckBox("包含键")
        self.chk_cell = QCheckBox("包含单胞与晶轴")
        if view is not None:
            self.chk_compare.setChecked(view.chk_compare.isChecked())
            self.chk_bonds.setChecked(view.chk_bonds.isChecked())
            self.chk_cell.setChecked(view.chk_cell.isChecked())
        else:
            for box in (self.chk_compare, self.chk_bonds, self.chk_cell):
                box.setChecked(True)
        row3.addWidget(self.chk_compare)
        row3.addWidget(self.chk_bonds)
        row3.addWidget(self.chk_cell)
        row3.addStretch(1)
        image_lay.addLayout(row3)
        lay.addWidget(image_box)
        self._image_widgets = (
            self.fmt_combo, self.scale_combo, self.chk_transparent,
            self.chk_legend, self.chk_compare, self.chk_bonds,
            self.chk_cell)

        data_box = QGroupBox("数据（CSV）")
        data_lay = QVBoxLayout(data_box)
        data_lay.setSpacing(6)
        self.chk_sites = QCheckBox(
            "位点表 CSV（初值 → 精修后、Δ、esd、占位）")
        self.chk_atoms = QCheckBox(
            "全部原子坐标 CSV（初值/精修后 x, y, z、占位）")
        data_lay.addWidget(self.chk_sites)
        data_lay.addWidget(self.chk_atoms)
        if not has_result:
            no_res = QLabel(
                "当前没有可用于这张 CIF 的精修结果：图和 CSV 只包含"
                " CIF 初值。")
            no_res.setWordWrap(True)
            theme.hint(no_res)
            data_lay.addWidget(no_res)
        lay.addWidget(data_box)

        out_box = QGroupBox("保存位置")
        out_lay = QVBoxLayout(out_box)
        out_lay.setSpacing(6)
        folder_row = QHBoxLayout()
        folder_row.addWidget(QLabel("文件夹"))
        self.folder_edit = QLineEdit(str(default_dir))
        folder_row.addWidget(self.folder_edit, 1)
        self.browse_btn = QPushButton("浏览…")
        self.browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(self.browse_btn)
        out_lay.addLayout(folder_row)
        prefix_row = QHBoxLayout()
        prefix_row.addWidget(QLabel("文件名前缀"))
        self.prefix_edit = QLineEdit(str(default_prefix or "structure"))
        prefix_row.addWidget(self.prefix_edit, 1)
        out_lay.addLayout(prefix_row)
        out_hint = QLabel(
            "将生成：<前缀>.png 或 .svg、<前缀>_sites.csv、"
            "<前缀>_atoms.csv（只写勾选的文件；同名文件不覆盖）。")
        out_hint.setWordWrap(True)
        theme.hint(out_hint)
        out_lay.addWidget(out_hint)
        lay.addWidget(out_box)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        theme.tone(self._note, "warn")
        lay.addWidget(self._note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.save_btn = buttons.button(QDialogButtonBox.Ok)
        self.cancel_btn = buttons.button(QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        dialog_style.style_button_box(buttons, accept_text="保存",
                                      cancel_text="取消")

        self.chk_image.toggled.connect(self._sync_enabled)
        self._sync_enabled()

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "选择保存文件夹", self.folder_edit.text().strip())
        if folder:
            self.folder_edit.setText(folder)

    def _sync_enabled(self, *_args):
        enabled = bool(self.chk_image.isChecked())
        for widget in self._image_widgets:
            widget.setEnabled(enabled)

    def options(self) -> dict:
        return {
            "image": bool(self.chk_image.isChecked()),
            "image_format": str(self.fmt_combo.currentData() or "png"),
            "scale": int(self.scale_combo.currentData() or 1),
            "transparent": bool(self.chk_transparent.isChecked()),
            "legend": bool(self.chk_legend.isChecked()),
            "show_compare": bool(self.chk_compare.isChecked()),
            "show_bonds": bool(self.chk_bonds.isChecked()),
            "show_cell": bool(self.chk_cell.isChecked()),
            "sites_csv": bool(self.chk_sites.isChecked()),
            "atoms_csv": bool(self.chk_atoms.isChecked()),
            "folder": str(self.folder_edit.text() or "").strip(),
            "prefix": str(self.prefix_edit.text() or "").strip(),
        }

    def _on_accept(self):
        opts = self.options()
        if not (opts["image"] or opts["sites_csv"] or opts["atoms_csv"]):
            self._note.setText("至少勾选一项要保存的内容")
            return
        if not opts["folder"]:
            self._note.setText("请填写保存文件夹")
            return
        if not opts["prefix"]:
            self._note.setText("请填写文件名前缀")
            return
        self._note.clear()
        self.accept()


def _stage_label(names) -> str:
    """参数名元组 → 用户看得懂的阶段名（只用于进度条文字）。"""
    labels = []
    for name in names or ():
        if name == "zero":
            label = "零位"
        elif name in ("u", "v", "w", "x", "y"):
            label = "峰宽"
        elif name in ("a", "b", "c", "alpha", "beta", "gamma"):
            label = "晶胞"
        elif name in ("size_um", "mustrain"):
            label = "微结构"
        elif name == "b_iso" or str(name).startswith("b_"):
            label = "温度因子"
        elif str(name).startswith("coord_"):
            label = "原子坐标"
        elif str(name).startswith("occ_"):
            label = "占位"
        elif str(name).startswith("intensity_a"):
            label = "强度多项式"
        elif name == "md_r":
            label = "织构"
        elif ":" in str(name):
            label = "其他相"
        else:
            label = str(name)
        if label not in labels:
            labels.append(label)
    return "+".join(labels) or "收口"


class _FitProgress:
    """后台拟合 → GUI 的线程安全进度快照（只存数字/参数名）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._done = 0
        self._total = 0
        self._names = ()

    def update(self, done, total, names):
        with self._lock:
            self._done = int(done)
            self._total = int(total)
            self._names = tuple(names or ())

    def snapshot(self):
        with self._lock:
            return self._done, self._total, self._names

# 拟合质量提示阈值（Rwp %）：超过就把数字标红并给下一步建议（2026-11-18）。
# 15% 是"真实数据里明显不对劲"的量级——GUI 的 LMFP 快精修约 10%，
# 校准标样约 4%，处理产物则普遍在几十个百分点。
_RWP_WARN_PERCENT = 15.0


def _fmt(value):
    """参数表里的数字格式：None 画破折号，其余尽量用 6 位有效数字。"""
    if value is None:
        return "—"
    try:
        return f"{float(value):.6g}"
    except (TypeError, ValueError):
        return str(value)


def _cell_free(structure, free):
    """按晶系裁剪晶胞参数（2026-12-07 起支持全部七个晶系）。

    立方只留 a；四方/六方 a,c；菱方 a,α；正交 a,b,c；单斜
    a,b,c + 那个非 90° 角；三斜六参数。返回 (新的 free 列表,
    给用户看的说明或 None)。
    """
    from xrd_toolkit.simulation.cell_refine import crystal_system
    from xrd_toolkit.simulation.fit import (
        CELL_PARAM_NAMES, cell_free_names)
    if not any(name in free for name in CELL_PARAM_NAMES):
        return list(free), None
    lat = structure.lattice
    cell0 = (*[float(v) for v in lat.abc], *[float(v) for v in lat.angles])
    system = crystal_system(lat)
    allowed = list(cell_free_names(system, cell0))
    rest = [name for name in free if name not in CELL_PARAM_NAMES]
    kept = [name for name in free if name in allowed]
    dropped = [name for name in free
               if name in CELL_PARAM_NAMES and name not in allowed]
    note = None
    if dropped:
        note = (f"{system} 晶胞只精修 {'、'.join(allowed)}；"
                f"已跳过 {'、'.join(dropped)}")
    return rest + kept, note


def _quality_line(result, processed):
    """结果行的拟合优度（2026-11-18：按市场标准口径）。

    Rietveld 类精修软件的通行做法是同时给
    Rwp、Rp 和 GoF（约化 χ² = (Rwp/Rexp)²，越接近 1 越贴合计数噪声）。
    处理产物用等权权重、没有背景模型，χ² 不再是统计量，所以只报
    Rwp/Rp 并注明相对——不给一个看着像 GoF 其实没意义的数字。
    """
    line = f"Rwp = {result.rwp:.3f}%   Rp = {result.rp:.3f}%"
    if processed:
        return line + "   （处理产物，相对）"
    return line + f"   GoF = {result.reduced_chi2:.3g}"


_OPTION_LABELS = {
    "cell": "晶胞（按晶系）",
    "displacement": "样品位移（低角 cosθ）",
    "instr": "仪器峰形 U/V/W/X/Y",
    "micro": "样品微结构 Size/Mustrain",
    "b": "温度因子 B",
    "lebail": "Le Bail（强度自由）",
    "intensity_poly": "强度多项式（2θ 2 阶）",
}


def _option_advice_line(key: str, recommended, reason: str,
                        checked=None) -> str:
    """把一条精修选项建议格式化成固定一行（✔/✘/◎ + 当前状态话术）。"""
    label = _OPTION_LABELS.get(key, key)
    if recommended is True:
        mark = "✔"
        if checked is True:
            action = "保持勾选"
        elif checked is False:
            action = "改为勾选"
        else:
            action = "建议勾选"
    elif recommended is False:
        mark = "✘"
        if checked is True:
            action = "建议关闭（取消勾选）"
        elif checked is False:
            action = "保持不勾"
        else:
            action = "建议先不勾"
    else:
        mark = "◎"
        if checked is True:
            action = "可选（当前已勾，看 esd 决定保留或关闭）"
        elif checked is False:
            action = "可选（当前未勾，需要时再勾）"
        else:
            action = "可选（看 esd 决定）"
    return f"{mark} {label}：{action}——{reason}"


def _background_advice_line(ctx: dict, fwhm_med,
                            tth_span=None) -> str:
    """背景窗口建议行（◎ 建议值）：与 [按峰宽建议窗口] 同一口径。

    约 8×FWHM；宽 2θ 范围（跨度 ≥30°）且峰很尖时下限取 1.5°（防止
    峰尾让自动基线在峰位鼓包），限制在 0.20–3.00°。
    """
    current = (ctx or {}).get("bg_window")
    if fwhm_med is not None:
        try:
            med = float(fwhm_med)
            if np.isfinite(med) and med > 0:
                span = float(tth_span or 0.0)
                floor = 1.5 if span >= 30.0 else 0.20
                raw = 8.0 * med
                suggest = max(0.20, min(3.00, round(max(raw, floor), 2)))
                note = f"约 8×FWHM（典型 FWHM {med:.3f}°）"
                if span >= 30.0 and raw < floor:
                    note += f"；宽角防基线鼓包下限 {floor:.2f}°"
                if current is None:
                    return f"◎ 背景窗口：建议 {suggest:.2f}°——{note}"
                cur = float(current)
                if abs(cur - suggest) <= 0.05:
                    action = f"保持 {cur:.2f}°"
                else:
                    action = (f"建议改为 {suggest:.2f}°"
                              f"（当前 {cur:.2f}°）")
                return f"◎ 背景窗口：{action}——{note}"
        except (TypeError, ValueError):
            pass
    if current is not None:
        try:
            return (f"◎ 背景窗口：保持当前 {float(current):.2f}°——"
                    "峰宽数据不足，暂无可计算建议")
        except (TypeError, ValueError):
            pass
    return "◎ 背景窗口：先点 [按峰宽建议窗口] 或手动检查"


def _default_advice(ctx: dict, reason: str) -> list[str]:
    """没有足够证据时的保守默认清单（仍逐项写清楚）。"""
    ctx = ctx or {}
    chk = ctx.get("checked") or {}
    has_cif = bool(ctx.get("has_cif"))
    conclusion = f"结论：数据不足（{reason}），先按保守默认；补齐数据后再评估。"
    return [
        conclusion,
        _option_advice_line(
            "cell", has_cif,
            "有 CIF 时先以晶胞为起点" if has_cif
            else "未选 CIF，先选结构相后再勾",
            chk.get("cell")),
        _option_advice_line(
            "displacement", False, f"{reason}，先按保守默认不勾",
            chk.get("displacement")),
        _option_advice_line(
            "instr", False, f"{reason}，先靠常数峰宽 W，暂不放开全项",
            chk.get("instr")),
        _option_advice_line(
            "micro", False, f"{reason}，暂不放开微结构",
            chk.get("micro")),
        _option_advice_line(
            "b", False, f"{reason}，保持不勾", chk.get("b")),
        _option_advice_line(
            "lebail", False, f"{reason}，常规精修不勾",
            chk.get("lebail")),
        _option_advice_line(
            "intensity_poly", False, f"{reason}，先不勾",
            chk.get("intensity_poly")),
        _background_advice_line(ctx, None),
    ]


def _data_check_advice(facts: dict, ctx: dict) -> list[str]:
    """把评估证据翻译成逐项精修选项建议（只读，不改勾选）。"""
    ctx = ctx or {}
    chk = ctx.get("checked") or {}
    cif_present = bool(facts.get("cif_present"))
    cif_ok = facts.get("cif_ok")           # True / False / None(未对照)
    cif_reason = facts.get("cif_reason") or (
        "CIF 多数峰对不上，先确认相、晶胞与 λ/几何")
    n_peaks = int(facts.get("n_peaks") or 0)
    tth_span = float(facts.get("tth_span") or 0.0)
    tth_max = float(facts.get("tth_max") or 0.0)
    fwhm_med = facts.get("fwhm_med")
    slope = facts.get("fwhm_slope")
    scale_off = facts.get("cif_scale_off")
    shift_corr = facts.get("shift_corr")
    fixed = bool(ctx.get("fixed_instrument"))
    base_name = str(ctx.get("baseline_name") or "").strip()
    base_txt = f"（{base_name}）" if base_name else ""

    def line(key, rec, reason):
        return _option_advice_line(key, rec, reason, chk.get(key))

    lines = []
    if not cif_present:
        lines.append(line("cell", False, "未选 CIF，先选结构相"))
    elif cif_ok is not True:
        lines.append(line("cell", False, cif_reason))
    elif n_peaks < 6:
        lines.append(line(
            "cell", "optional",
            "CIF 对得上，但显著峰不足，只能低置信度试晶胞（看 esd）"))
    elif scale_off is not None and float(scale_off) > 0.003:
        lines.append(line(
            "cell", True,
            f"CIF 晶胞尺度差约 {float(scale_off) * 100:.1f}%，晶胞精修可吸收"))
    elif shift_corr is not None and float(shift_corr) > 0.55:
        lines.append(line(
            "cell", True, "峰位残差随 2θ 增大，先检查/精修晶胞与波长"))
    elif tth_span < 15.0:
        lines.append(line(
            "cell", "optional",
            f"CIF 对得上，但 2θ 跨度仅 {tth_span:.1f}°，"
            "晶胞与 zero/位移难分开，只能低置信度试（看 esd）"))
    else:
        lines.append(line("cell", True, "CIF 对得上，晶胞作为峰位基础"))

    if not cif_present or cif_ok is not True:
        lines.append(line(
            "displacement", False, "先确认相与峰位系统差，再考虑加位移"))
    elif tth_span < 15.0:
        lines.append(line(
            "displacement", False,
            f"2θ 跨度仅 {tth_span:.1f}°，位移与 zero/晶胞难以分开"))
    elif n_peaks < 6:
        lines.append(line(
            "displacement", False, "显著峰不足，位移易与 zero/晶胞混淆"))
    elif shift_corr is not None and float(shift_corr) < -0.55:
        lines.append(line(
            "displacement", True, "峰位残差随 2θ 减小，符合低角 cosθ 位移特征"))
    else:
        lines.append(line(
            "displacement", False, "未见明显低角系统偏差，先不勾"))

    if fixed:
        lines.append(line(
            "instr", False,
            f"已固定标样基线{base_txt}，仪器峰形保持固定"))
    elif not cif_present or cif_ok is not True:
        lines.append(line(
            "instr", False, "先确认相/峰位，暂不放开仪器峰形全项"))
    elif n_peaks < 6:
        lines.append(line(
            "instr", False, "显著峰不足，先靠常数峰宽 W"))
    elif tth_span < 15.0 or tth_max < 60.0:
        trend_txt = "（FWHM 随 2θ 增大）" if (
            slope is not None and float(slope) > 0.001) else ""
        lines.append(line(
            "instr", "optional",
            "2θ 跨度或高角覆盖有限" + trend_txt +
            "；无标样基线时做峰形/基线可保留，只做晶胞定量可先关靠常数 W"))
    elif slope is not None and float(slope) > 0.001:
        lines.append(line(
            "instr", True, "无匹配标样基线，峰宽随 2θ 增大，先放开仪器峰形"))
    elif slope is not None and abs(float(slope)) <= 0.001:
        lines.append(line(
            "instr", False,
            "FWHM 趋势基本不变，常数 W 通常够用；全开 U/V/W/X/Y 易与背景互换"))
    else:
        lines.append(line(
            "instr", False, "峰宽随 2θ 减小，先不放开全项（避免与微结构/背景互替）"))

    if not fixed:
        lines.append(line(
            "micro", False, "没有匹配的标样基线，Size/Mustrain 与仪器峰形强相关"))
    elif not cif_present or cif_ok is not True:
        lines.append(line(
            "micro", False, "先确认相/结构模型，再考虑微结构"))
    elif tth_max < 60.0 or n_peaks < 6:
        lines.append(line(
            "micro", False, "高角覆盖或峰数不足，微结构不可辨识"))
    elif slope is not None and float(slope) > 0.001:
        lines.append(line(
            "micro", True, "有固定标样基线且峰宽随 2θ 增大，Size/Mustrain 可辨识"))
    else:
        lines.append(line(
            "micro", False, "有基线但 FWHM 随角度趋势不明显，先不勾"))

    if chk.get("lebail") is True:
        lines.append(line("b", False, "Le Bail 模式下 B 不可用"))
    elif not cif_present or cif_ok is not True:
        lines.append(line(
            "b", False, "CIF 未确认/对不上，先确认相和结构模型，暂不勾 B"))
    elif tth_max >= 60.0 and n_peaks >= 6:
        lines.append(line(
            "b", "optional",
            "高角数据足够；只有要看热振动/占位时再勾，B 与占位/择优取向简并"))
    else:
        lines.append(line(
            "b", False, "高角数据不足，B 与标度/背景/占位简并，先不勾"))

    if cif_ok is True:
        lines.append(line(
            "lebail", False, "结构模型可用，常规结构精修不勾 Le Bail"))
    elif not cif_present:
        lines.append(line(
            "lebail", "optional",
            "还没选 CIF；若只想看峰形/晶胞可临时勾 Le Bail"))
    else:
        detail = ("CIF 对照证据不足" if "证据不足" in cif_reason
                  else "CIF 多数峰对不上")
        lines.append(line(
            "lebail", "optional",
            f"{detail}；可临时用 Le Bail 只看峰形/晶胞，不解读结构"))

    if chk.get("intensity_poly") is True:
        lines.append(line(
            "intensity_poly", "optional",
            "默认不勾；仅当整体强度趋势/择优取向明显时保留并看 esd"))
    else:
        lines.append(line(
            "intensity_poly", False,
            "默认不勾；仅在明显强度趋势/择优取向时才考虑"))

    fwhm_bg = facts.get("fwhm_bg", fwhm_med)
    lines.append(_background_advice_line(
        ctx, fwhm_bg if n_peaks >= 6 else None, tth_span))

    n_un = facts.get("cif_n_unmatched")
    frac = facts.get("cif_frac")
    if (cif_ok is True and n_un is not None and int(n_un) >= 2
            and frac is not None and float(frac) >= 0.5):
        lines.append(
            f"✔ 其他相/杂相：建议检查并加入未选相——"
            f"{int(n_un)}/{facts.get('cif_n_obs')} 根较强峰未匹配")
    elif (cif_ok is False and frac is not None
          and float(frac) < 0.5):
        lines.append(
            "◎ 其他相/杂相：建议检查是否选错 CIF/λ，或含未选相——"
            "多数较强峰对不上当前 CIF")
    if not cif_present:
        conclusion = "结论：未选 CIF，先从结构相开始，暂不建议精修。"
    elif cif_ok is not True:
        if "证据不足" in cif_reason:
            conclusion = ("结论：暂不建议精修——CIF 对照证据不足"
                          "（强峰太少），先补数据或降低噪声、确认曲线质量。")
        else:
            conclusion = ("结论：暂不建议精修——先确认相/结构模型、"
                          "晶胞与 λ/几何（或检查其他相）。")
    elif n_peaks < 6 or tth_span < 15.0:
        conclusion = ("结论：数据有限（峰数或 2θ 跨度不足），"
                      "只能按下面保守建议低置信度试修；别把微结构/B 当结论。")
    else:
        conclusion = "结论：CIF 匹配良好，可按下面建议精修（先少量参数，逐步看 esd/残差）。"
    return [conclusion] + lines


def _scan_cif_scale(obs, d0, inten, lam, *, tol=0.15):
    """扫晶胞尺度 0.96–1.04，返回最优 (scale, zero, 理论 2θ 位置)。

    与“每个尺度调用 estimate_zero + scaled_positions”同口径，但复用
    已算好的 (d0, inten)：estimate_zero 内部会重算整套反射表；81 个
    尺度就是 81 次 CIF 反射表（2026-12-21 用户反馈：数据评估开启后
    非常卡——实测在后台线程占 GIL 22 s，界面跟着卡）。
    """
    from xrd_toolkit.simulation import phase_search as ps
    obs = np.asarray(obs, dtype=float)
    d0 = np.asarray(d0, dtype=float)
    inten = np.asarray(inten, dtype=float)
    if obs.size == 0 or d0.size == 0:
        return 1.0, 0.0, np.asarray([], dtype=float)
    strong = inten >= 0.02
    d0_strong, inten_strong = d0[strong], inten[strong]
    obs_col = obs[:, None]
    best = None
    for scale in np.linspace(0.96, 1.04, 81):
        scale_f = float(scale)
        zero = 0.0
        if d0_strong.size:
            th_strong, _ = ps.scaled_positions(
                d0_strong, inten_strong, lam, scale_f, 0.0)
            j = np.argmin(np.abs(obs_col - th_strong[None, :]), axis=1)
            near = np.abs(th_strong[j] - obs) <= 0.5
            if int(near.sum()) >= 3:
                cand = float(np.median(obs[near] - th_strong[j[near]]))
                if abs(cand) <= 0.5:
                    zero = cand
        th_scan, _ = ps.scaled_positions(d0, inten, lam, scale_f, zero)
        j = np.argmin(np.abs(obs_col - th_scan[None, :]), axis=1)
        dist = np.abs(th_scan[j] - obs)
        hit = dist <= tol
        n_hit = int(hit.sum())
        mean = float(np.mean(dist[hit])) if n_hit else float("inf")
        score = (n_hit, -mean)
        if best is None or score > best[0]:
            best = (score, scale_f, zero, th_scan)
    return best[1], best[2], best[3]


def _data_check_lines(tth, y, cif_path=None, wavelength=None, context=None):
    """只读数据评估：返回 (证据行, 逐项建议行)，不修改任何精修选项。

    证据只写能说清的事：峰数/2θ 覆盖/FWHM 趋势、当前 CIF 强峰对照、
    峰位残差趋势；建议区由 `_data_check_advice` 结合当前勾选状态逐项
    写清 ✔/✘/◎ 与理由。绝不自动改勾选或参数。
    """
    ctx = dict(context or {})
    ctx.setdefault("has_cif", bool(cif_path))
    tth = np.asarray(tth, dtype=float)
    y = np.asarray(y, dtype=float)
    good = np.isfinite(tth) & np.isfinite(y)
    tth, y = tth[good], y[good]
    if tth.size < 20:
        return (["曲线点太少，无法评估。"],
                _default_advice(ctx, "数据点太少"))
    try:
        from scipy.signal import find_peaks, peak_widths
    except ImportError:
        return (["缺少 scipy，无法做峰宽评估。"],
                _default_advice(ctx, "缺少 scipy"))
    span_y = float(np.max(y) - np.min(y))
    peaks, props = find_peaks(
        y, prominence=max(0.03 * span_y, 1e-12), distance=3)
    if peaks.size == 0:
        return (["没有识别到显著峰。"],
                _default_advice(ctx, "未识别到显著峰"))
    prominences = np.asarray(props.get("prominences", []), dtype=float)
    step = float(np.median(np.diff(tth)))
    widths = peak_widths(y, peaks, rel_height=0.5)[0] * step
    good_w = np.isfinite(widths) & (widths >= 0.01) & (widths <= 3.0)
    # 只用最显著的若干根做 FWHM 趋势，避免弱噪声峰把统计拉偏
    order = np.argsort(prominences)[::-1][: min(30, peaks.size)]
    use = np.array([good_w[i] for i in order], dtype=bool)
    sel = order[use]
    tth_span = float(tth.max() - tth.min())
    facts = {
        "ok": True,
        "n_peaks": int(peaks.size),
        "tth_span": tth_span,
        "tth_max": float(tth.max()),
        "cif_present": bool(cif_path),
        "cif_ok": None,
    }
    lines = [
        f"峰：{peaks.size} 根显著峰；2θ {tth.min():.2f}–"
        f"{tth.max():.2f}°（跨度 {tth_span:.1f}°）。"
    ]
    if peaks.size < 6:
        lines.append(
            "低置信度：显著峰少于 6 根，峰宽/强度类判断都不可靠。")
    if tth_span < 15.0:
        lines.append(
            "低置信度：2θ 跨度太小，zero、样品位移和晶胞彼此很难分开。")
    if tth.max() < 60.0:
        lines.append(
            "高角覆盖不足：最高 2θ <60°，size/strain/Biso 可辨识性不足。")
    elif peaks.size < 6:
        lines.append(
            "角度覆盖：最高 2θ ≥60°，但显著峰不足，size/strain/Biso 仍不可辨识。")
    else:
        lines.append("角度覆盖：最高 2θ ≥60°且峰数足够，size/strain/Biso 具备可辨识性。")

    if sel.size >= 3:
        tsel = tth[peaks[sel]]
        wsel = widths[sel]
        med = float(np.median(wsel))
        slope = float(np.polyfit(tsel, wsel, 1)[0])
        facts["fwhm_med"] = med
        facts["fwhm_slope"] = slope
        bg_w = widths[(widths >= 0.02) & (widths <= 1.0)]
        if bg_w.size:
            facts["fwhm_bg"] = float(np.percentile(bg_w, 75))
        if slope > 0.001:
            trend = "随 2θ 增大"
        elif slope < -0.001:
            trend = "随 2θ 减小"
        else:
            trend = "基本不变"
        confidence = ("低置信度" if peaks.size < 6 or sel.size < 4
                      else "中置信度")
        lines.append(
            f"FWHM：中位 {med:.3f}°，趋势{trend}"
            f"（斜率 {slope:+.4f}°/°）（{confidence}）。")
    else:
        lines.append("FWHM：可用的孤立峰太少，趋势无法可靠估计。")

    # 用当前 CIF 的强峰做保守对照：只报“多数对不上”或“少数未匹配”，
    # 不做 Biso/占位/择优取向的自动归因。
    if not cif_path or wavelength is None:
        lines.append("未选 CIF 或波长：无法做峰位/缺相对照。")
        facts["cif_ok"] = None
        facts["cif_reason"] = "未选 CIF 或波长，无法完成对照"
    else:
        try:
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation import phase_search as ps
            structure = load_structure(str(cif_path))
            lam = float(wavelength)
            d0, inten = ps.reflection_data(structure, lam,
                                           float(tth.min()), float(tth.max()))
            # 峰位匹配用**全部**理论峰（包括弱线）；只拿强线会把观测到的
            # 弱峰误报成“未解释峰”（拉曼式的假阳性）。
            if d0.size < 3:
                lines.append("当前 CIF 在这个 2θ 范围内没有足够峰，"
                             "无法对照。")
                facts["cif_ok"] = False
                facts["cif_reason"] = "当前 CIF 在 2θ 范围内峰不足"
            else:
                # 只拿显著峰做匹配，容差固定为 0.15°；先在 0.96–1.04
                # 扫一次晶胞尺度——CIF 晶胞和数据略有差异时，直接用
                # scale=1 会把整片高角峰误报成“未解释峰”。
                obs = tth[peaks]
                keep = prominences >= max(0.05 * span_y, 1e-12)
                obs = obs[keep]
                if obs.size:
                    tol = 0.15
                    best_scale, zero, th_t = _scan_cif_scale(
                        obs, d0, inten, lam, tol=tol)
                    obs_col = obs[:, None]
                    j = np.argmin(np.abs(obs_col - th_t[None, :]), axis=1)
                    close = np.abs(th_t[j] - obs) <= tol
                    matched_obs = obs[close].tolist()
                    shifts = (obs[close] - th_t[j[close]]).tolist()
                    n_match = len(matched_obs)
                    n_un = int(obs.size - n_match)
                    frac = n_match / float(obs.size)
                    scale_off = abs(best_scale - 1.0)
                    if frac < 0.4:
                        lines.append(
                            f"CIF 对照：{n_match}/{obs.size} 根较强峰能对上；"
                            "多数峰对不上，先确认结构、晶胞和几何 λ，"
                            "暂不能据此判断杂相。")
                        facts.update({
                            "cif_ok": False,
                            "cif_reason": "CIF 多数峰对不上，先确认相、晶胞与 λ/几何",
                            "cif_n_match": n_match, "cif_n_obs": obs.size,
                            "cif_frac": frac,
                        })
                    elif n_match < 4:
                        lines.append(
                            f"CIF 对照：{n_match}/{obs.size} 根较强峰对上，"
                            "但匹配峰太少（<4），无法可靠判断相/晶胞；"
                            "先补数据或降低噪声。")
                        facts.update({
                            "cif_ok": False,
                            "cif_reason": f"CIF 对照证据不足（仅 {n_match} 根强峰），先补数据或降低噪声",
                            "cif_n_match": n_match, "cif_n_obs": obs.size,
                            "cif_frac": frac,
                        })
                    else:
                        facts.update({
                            "cif_ok": True, "cif_n_match": n_match,
                            "cif_n_obs": obs.size, "cif_frac": frac,
                            "cif_n_unmatched": n_un,
                            "cif_scale_off": scale_off,
                        })
                        if scale_off > 0.003:
                            lines.append(
                                f"CIF 对照：{n_match}/{obs.size} 根较强峰对上；"
                                f"晶胞尺度差约 "
                                f"{scale_off * 100:.1f}%（最佳缩放 "
                                f"{best_scale:.4f}）——这是晶胞初值差，"
                                "晶胞精修通常会吸收；不要把这整片峰误当成杂相。")
                        if n_un >= 2 and frac >= 0.5:
                            lines.append(
                                f"CIF 对照：{n_match}/{obs.size} 根对上，"
                                f"{n_un} 根较强观测峰未匹配——可能含未选相/"
                                "杂相（中置信度）；先检查其他相，峰高归因需等精修残差。")
                        elif scale_off <= 0.003:
                            lines.append(
                                f"CIF 对照：{n_match}/{obs.size} 根较强峰对上，"
                                "未见明显未解释峰。")
                    if len(shifts) >= 4 and scale_off <= 0.003:
                        sh = np.asarray(shifts, dtype=float)
                        corr = float(np.corrcoef(matched_obs, sh)[0, 1])
                        if abs(corr) >= 0.55:
                            facts["shift_corr"] = corr
                            if corr > 0:
                                lines.append(
                                    "峰位残差随 2θ 增大（可能来自晶胞/波长，"
                                    "中置信度）。")
                            else:
                                lines.append(
                                    "峰位残差随 2θ 减小（符合样品位移 k 特征，"
                                    "中置信度）。")
        except Exception as exc:          # noqa: BLE001
            lines.append(f"CIF 对照未完成：{type(exc).__name__}: {exc}")
            facts["cif_ok"] = False
            facts["cif_reason"] = f"CIF 对照未完成（{type(exc).__name__}）"
    lines.append(
        "无法判断：峰高异常可能来自 Biso、占位、择优取向或背景，"
        "单张谱不能唯一归因。")
    return lines, _data_check_advice(facts, ctx)


def _result_advice_lines(facts: dict, context=None) -> list[str]:
    """精修后把诊断证据翻译成具体的选项建议（只读，不改勾选）。"""
    ctx = context or {}
    chk = ctx.get("checked") or {}
    lines: list[str] = []
    added: set[str] = set()

    def add(key, rec, reason):
        if key in added:
            return
        added.add(key)
        lines.append(_option_advice_line(key, rec, reason, chk.get(key)))

    if not facts.get("converged"):
        lines.append(
            "✘ 先不要增加或调整精修选项：拟合未完全收敛——"
            "先检查初值/边界/背景与数据范围，收敛后再看残差。")
        return lines

    new_peaks = facts.get("new_peaks") or []
    old_peaks = facts.get("old_peaks") or []
    systematic = bool(facts.get("systematic_bins"))
    corr = facts.get("pos_corr")
    wr = facts.get("width_ratio")

    if new_peaks:
        lines.append(
            "✔ 其他相/杂相：建议检查并加入未选相——"
            "残余峰不在已有峰位，不能靠精修参数吸收。")
        add("b", False, "残余峰在新峰位，B/占位不能解释新峰")
        add("intensity_poly", False, "残余峰在新峰位，多项式不能解释新峰")

    if corr is not None:
        if corr > 0.5:
            add("cell", True, "峰位残差随 2θ 增大，先检查/精修晶胞与波长")
        elif corr < -0.5:
            add("displacement", True,
                "峰位残差随 2θ 减小，符合低角 cosθ 位移")

    if wr is not None:
        if wr < 0.85:
            if ctx.get("fixed_instrument"):
                add("micro", True,
                    f"计算峰宽比观测窄约 {(1 - wr) * 100:.0f}%，"
                    "有固定标样基线")
            else:
                add("instr", True,
                    f"计算峰宽比观测窄约 {(1 - wr) * 100:.0f}%，"
                    "无固定标样基线时先放开/检查仪器峰形")
                if chk.get("micro"):
                    add("micro", False,
                        "没有固定标样基线时 Size/Mustrain 与仪器峰形强相关，"
                        "先不勾")
        elif wr > 1.15:
            add("micro", False,
                f"计算峰宽比观测宽约 {(wr - 1) * 100:.0f}%，"
                "微结构/峰宽模型可能过宽")
            lines.append(
                "◎ 背景窗口：建议按峰宽重新检查（点 [按峰宽建议窗口]）— "
                "峰宽偏宽时优先核对背景窗口")

    if (old_peaks or systematic) and corr is None and wr is None:
        lines.append(
            "◎ 背景窗口：建议按峰宽重新检查（点 [按峰宽建议窗口]）— "
            "已有峰位或成段残差，先核对背景/峰形模型")
        add("b", False, "存在峰位/背景类残差时，请勿使用 B/占位吸收")
        add("intensity_poly", False, "先解决背景/峰宽模型，暂不靠多项式吸收")

    bad = [str(x) for x in facts.get("bad_params") or []]
    if bad:
        low = [x.lower() for x in bad]
        if any(k in low for k in ("size_um", "mustrain")):
            add("micro", False, "esd 过大，Size/Mustrain 可能不可辨识")
        if any(k in low for k in ("u", "v", "w", "x", "y")):
            add("instr", False,
                "仪器峰形参数 esd 过大；建议关闭该组或改用固定标样基线")
        if any(k in low for k in ("a", "b", "c", "alpha", "beta", "gamma")):
            add("cell", False, "晶胞参数 esd 过大，先确认峰位/λ 或固定晶胞")
        if any(k == "b_iso" or k.startswith("b_") for k in low):
            add("b", False, "温度因子 B 的 esd 过大，建议关闭")
        if any("displacement" in k for k in low):
            add("displacement", False, "样品位移 esd 过大，建议关闭")
        if any(k.startswith("intensity_a") or "poly" in k for k in low):
            add("intensity_poly", False, "强度多项式 esd 过大，建议关闭")

    if not lines:
        lines.append(
            "✔ 当前精修选项可保持——未发现明显单参数证据；"
            "看差值图确认无成片残差后再考虑加参数。")
    return lines


def _result_diag_lines(result, context=None):
    """精修后只读诊断：看本次结果的残差、峰对照和 esd。

    只做能说清证据的结论；峰高异常不自动归因（Biso/占位/择优取向
    单谱无法唯一区分）。调用方只在 result 存在时显示这张卡。
    """
    lines = []
    try:
        rwp = float(getattr(result, "rwp", float("nan")))
        rp = float(getattr(result, "rp", float("nan")))
        gof = float(getattr(result, "reduced_chi2", float("nan")))
        n_obs = int(getattr(result, "n_obs", 0) or 0)
        n_par = int(getattr(result, "n_params", 0) or 0)
        lines.append(
            f"本次结果：Rwp {rwp:.3f}% / Rp {rp:.3f}% / GoF {gof:.3g}；"
            f"{n_obs} 点、{n_par} 参数。")
        found = False
        new_peaks = []
        old_peaks = []
        pos_corr = None
        width_ratio = None
        bad = []
        if not bool(getattr(result, "success", True)):
            found = True
            lines.append(
                f"拟合未完全收敛：{getattr(result, 'message', '')}。"
                "先不要加参数，先看初值/边界/背景。")
        tth = np.asarray(getattr(result, "tth", []), dtype=float)
        obs = np.asarray(getattr(result, "y_obs", []), dtype=float)
        calc = np.asarray(getattr(result, "y_calc", []), dtype=float)
        good = (np.isfinite(tth) & np.isfinite(obs) & np.isfinite(calc))
        if good.sum() < 20:
            lines.append("有效数据点太少，无法做残差诊断。")
            return lines
        tth, obs, calc = tth[good], obs[good], calc[good]
        z = (obs - calc) / np.sqrt(np.maximum(obs, 1.0))
        z = z[np.isfinite(z)]
        if z.size:
            rms = float(np.sqrt(np.mean(z ** 2)))
            frac3 = float(np.mean(np.abs(z) > 3.0) * 100.0)
            lines.append(
                f"残差强度：RMS z≈{rms:.2f}，|z|>3 占 {frac3:.1f}%。")

        # 按 2θ 分箱看同号残差：比单点 z 稳，能区分“整段背景/峰形问题”
        edges = np.linspace(float(tth.min()), float(tth.max()), 21)
        which = np.digitize(tth, edges) - 1
        bins = []
        for i in range(20):
            sel = which == i
            if int(sel.sum()) >= 20:
                mean = float(np.mean(z[sel]))
                if abs(mean) >= 2.0:
                    lo, hi = edges[i], edges[i + 1]
                    bins.append((abs(mean), lo, hi, mean))
        bins.sort(reverse=True)
        for _amp, lo, hi, mean in bins[:2]:
            found = True
            side = "偏高" if mean > 0 else "偏低"
            lines.append(
                f"系统残差：2θ {lo:.1f}–{hi:.1f}° 平均{side}"
                f"（z={mean:+.1f}）——先看背景/峰形/晶胞，别急着加参数。")

        # 残差峰：是落在已有峰位，还是完全新的峰位
        try:
            from scipy.signal import find_peaks, peak_widths
            absz = np.abs(z)
            rpks, rprops = find_peaks(
                absz, prominence=3.0, distance=max(3, int(z.size / 200)))
            if rpks.size:
                heights = np.asarray(rprops.get("prominences", []),
                                     dtype=float)
                take = rpks[np.argsort(heights)[::-1][:6]]
                obs_span = float(np.max(obs) - np.min(obs))
                opks, _ = find_peaks(
                    obs, prominence=max(0.03 * obs_span, 1e-12), distance=3)
                for p in take:
                    nearest = (float(np.min(np.abs(tth[opks] - tth[p])))
                               if opks.size else float("inf"))
                    (old_peaks if nearest <= 0.30 else new_peaks).append(
                        float(tth[p]))
            if new_peaks:
                found = True
                shown = ", ".join(f"{v:.2f}°" for v in sorted(new_peaks)[:4])
                lines.append(
                    f"残余峰不在已有峰位：{shown}——可能含未选相/杂相"
                    "（中置信度）；先检查其他相。")
            if old_peaks:
                found = True
                shown = ", ".join(f"{v:.2f}°" for v in sorted(old_peaks)[:4])
                lines.append(
                    f"残余峰集中在已有峰位：{shown}——峰位/峰宽/背景模型"
                    "尚未完全吻合（中置信度），请勿据此判断峰高/占位。")

            # 观测峰与计算峰的峰位/峰宽对照
            obs_span = float(np.max(obs) - np.min(obs))
            opks, _ = find_peaks(
                obs, prominence=max(0.03 * obs_span, 1e-12), distance=3)
            cpks, _ = find_peaks(
                calc, prominence=max(0.03 * obs_span, 1e-12), distance=3)
            if opks.size >= 4 and cpks.size >= 4:
                ow = peak_widths(obs, opks, rel_height=0.5)[0]
                cw = peak_widths(calc, cpks, rel_height=0.5)[0]
                pairs = []
                for oi, p in enumerate(opks):
                    j = int(np.argmin(np.abs(tth[cpks] - tth[p])))
                    if abs(float(tth[cpks[j]] - tth[p])) <= 0.30:
                        pairs.append((oi, j))
                if len(pairs) >= 4:
                    ox = np.asarray([tth[opks[i]] for i, _ in pairs])
                    dx = np.asarray([tth[opks[i]] - tth[cpks[j]]
                                     for i, j in pairs])
                    if float(np.ptp(dx)) > 0.03 and np.std(dx) > 0:
                        corr = float(np.corrcoef(ox, dx)[0, 1])
                        if abs(corr) >= 0.5:
                            pos_corr = corr
                            if corr > 0:
                                found = True
                                lines.append(
                                    "峰位残差随 2θ 增大（可能来自晶胞/波长，"
                                    "中置信度）。")
                            else:
                                found = True
                                lines.append(
                                    "峰位残差随 2θ 减小（符合样品位移 k 特征，"
                                    "中置信度）。")
                    ratios = np.asarray(
                        [cw[j] / ow[i] for i, j in pairs
                         if ow[i] > 0 and np.isfinite(cw[j])], dtype=float)
                    ratios = ratios[np.isfinite(ratios) & (ratios > 0)]
                    if ratios.size >= 4:
                        med = float(np.median(ratios))
                        width_ratio = med
                        if med < 0.85:
                            found = True
                            lines.append(
                                "计算峰宽比观测窄约 "
                                f"{(1 - med) * 100:.0f}%——峰宽模型可能不足"
                                "（中置信度）。")
                        elif med > 1.15:
                            found = True
                            lines.append(
                                "计算峰宽比观测宽约 "
                                f"{(med - 1) * 100:.0f}%——峰宽模型或背景"
                                "可能过宽（中置信度）。")
        except Exception:                     # noqa: BLE001
            pass

        # 参数 esd：远大于数值的参数基本没有可辨识性
        for name, value in (getattr(result, "params", {}) or {}).items():
            esd = (getattr(result, "stderr", {}) or {}).get(name)
            if esd is None or not np.isfinite(esd) or not np.isfinite(value):
                continue
            # 跳过“参数本身接近 0”的情况：zero≈0 时相对 esd 再大也没有
            # 实际意义，别制造假警告。
            if (abs(float(value)) > 1e-3
                    and abs(float(esd)) > 1e-3
                    and abs(float(esd)) > 0.5 * abs(float(value))):
                bad.append(str(name))
        if bad:
            found = True
            lines.append(
                "esd 较大，以下参数可能没有可辨识性：" +
                "、".join(bad[:5]) +
                ("…" if len(bad) > 5 else "") +
                "（中置信度）；考虑固定或减少相关参数。")

        if not found:
            lines.append(
                "未发现明显的单参数证据；看差值图确认没有成片残差后，"
                "不建议继续加参数。")
        lines.append(
            "注意：峰高类残差仍可能来自 Biso/占位/择优取向/背景，"
            "单张谱不能唯一归因。")
        advice = _result_advice_lines({
            "converged": bool(getattr(result, "success", True)),
            "new_peaks": list(new_peaks),
            "old_peaks": list(old_peaks),
            "systematic_bins": bool(bins),
            "pos_corr": pos_corr,
            "width_ratio": width_ratio,
            "bad_params": list(bad),
        }, context)
        if advice:
            lines.append("")
            lines.append("下一步建议（只读，不改勾选）：")
            lines.extend(advice)
    except Exception as exc:                  # noqa: BLE001
        return [f"精修诊断失败：{type(exc).__name__}: {exc}"]
    return lines


def _fit_worker(cif_path, tth, y, wavelength, free, lebail, bg_window,
                max_nfev, extra_paths=(), extra_lebail=True,
                instrument=None, processed=False, cancel_event=None,
                intensity_poly=0, extra_options=None, b_iso_override=None,
                bg_mode="auto", progress=None):
    """后台线程里的纯计算：读 CIF → 估背景 → 全谱最小二乘。

    不能碰任何界面控件（见 gui.tasks 的线程规则）。pymatgen 属可选
    依赖，缺了要把它自己的安装提示原样交给用户，所以这里把 ImportError
    转成 RuntimeError（ImportError 会被当成"程序内部错误"包装掉）。

    extra_paths 是额外相 CIF（如 Al 集流体）；instrument 是固定的
    仪器参数字典（zero/U/V/W/X/Y），给定时按 initial 传进去、调用方
    已把它们从 free 里拿掉。

    返回 (FitResult, 说明或 None)：说明用来告诉用户晶胞参数被按晶系
    裁剪过（如立方晶胞只精修 a）。
    """
    try:
        from xrd_toolkit.simulation import b_iso_from_cif, fit_pattern, load_structure
    except ImportError as err:
        raise RuntimeError(str(err)) from err

    structure = load_structure(str(cif_path))
    free, note = _cell_free(structure, free)
    b_iso = (float(b_iso_override) if b_iso_override is not None
             else (b_iso_from_cif(str(cif_path)) or None))
    # 处理产物（BG）已经扣过背景/可能平滑过：不再二次扣背景，权重改等权。
    # 这不是"更准"，而是承认输入已经不是原始计数，避免 Poisson 假设
    # 和二次相减把峰强/晶胞拉偏（2026-11-17 用户讨论）。
    if processed:
        bg_window = 0.0
    background = None
    if bg_window > 0:
        background = estimate_baseline_sliding(tth, y, float(bg_window))
    extras = []
    extra_options = dict(extra_options or {})
    extra_paths = list(extra_paths or ())
    extra_labels = _extra_phase_labels(extra_paths)
    for path, label in zip(extra_paths, extra_labels):
        opts = dict(extra_options.get(str(path), {}))
        item = {
            "structure": load_structure(str(path)),
            "label": label,
            "b_iso": b_iso_from_cif(str(path)) or None,
            "refine_intensities": bool(extra_lebail),
        }
        if "refine_intensities" in opts:
            item["refine_intensities"] = bool(opts["refine_intensities"])
        item["refine_cell"] = bool(opts.get("refine_cell", False))
        free_opts = [str(key) for key in (opts.get("free") or ())]
        if item["refine_intensities"]:
            # Le Bail 逐反射强度自由：B 不改变强度，旧保存的 b_iso 直接忽略
            free_opts = [key for key in free_opts if key != "b_iso"]
        if free_opts:
            item["free"] = tuple(free_opts)
        for key in ("size_um", "mustrain", "b_iso"):
            if key in opts:
                item[key] = float(opts[key])
        if opts.get("md") is not None:
            axis, r = opts["md"]
            item["md"] = (tuple(axis), float(r))
        extras.append(item)
    kwargs = {
        "wavelength": float(wavelength),
        "b_iso": b_iso,
        "background": background,
        "weights": ("uniform" if processed else "poisson"),
        "refine_intensities": bool(lebail),
        "free": tuple(free),
        "max_nfev": int(max_nfev),
        "cancel_event": cancel_event,
    }
    if int(intensity_poly) > 0:
        kwargs["intensity_poly"] = int(intensity_poly)
    if extras:
        kwargs["extra_phases"] = extras
    if instrument:
        kwargs["initial"] = dict(instrument)
    if background is not None and bg_mode != "auto_flat":
        kwargs["background_knots"] = 0.25
        kwargs["background_smooth"] = 0.1
    if lebail:
        # Le Bail 下晶胞不参与非线性优化，但要按 initial 的晶胞重建峰位
        kwargs["cell_refine"] = True
    if progress is not None:
        kwargs["progress_callback"] = progress.update
    if processed:
        note = (note + "；" if note else "") + (
            "处理产物：不再扣背景、等权权重；Rwp/esd/wt%/χ² 仅供相对比较")
    return fit_pattern(structure, tth, y, **kwargs), note


class RefineWorkbench(QWidget):
    """精修工作台的界面与流程（由主窗口装进 MDI 子窗口）。"""

    def __init__(self, main_window):
        super().__init__()
        self.main = main_window
        self.setObjectName("refine_workbench")

        self.result = None
        # 历次精修轻量快照（最多 10 条，随 session 恢复；见 refine_history）
        self._history = []
        self._curve_key = None
        self._bg_window_by_curve = {}
        self._task = None
        self._diag_task = None
        self._diag_seq = 0
        self._cancel_event = None
        self._fit_started = 0.0
        self._fit_timer = QTimer(self)
        self._fit_timer.setInterval(500)
        self._fit_timer.timeout.connect(self._tick_fit_timer)
        self._extra_cifs = []
        self._extra_phase_paths = []
        self._extra_options = {}       # path -> 额外相拟合选项（配方用）
        self._recipe_b_iso = None      # 生产配方的固定 B 初值；None = 用 CIF
        self._product_sources = {}     # 文件栏产物条目：key -> Source
        self._processed_curve = False  # 当前曲线是否是处理产物（BG）
        self._appearance = {}          # 工作台图外观（图外观…）
        self._weight_appearance = {}   # 相分数条图外观
        self._zoom_range = None        # 自定义局部放大 (lo, hi)
        self._last_zoom_index = 0      # 自定义取消时回到上一项
        # 结构参数（原子坐标/占位）：按当前 CIF 的空间群列轨道；None =
        # 还没算（小节展开时才建，见 _ensure_sites）
        self._site_model = None
        self._site_cif = None
        self._site_rows = {}           # label -> (orbit, 坐标项, 占位项)
        self._site_info_items = {}     # label -> (坐标结果项, 占位结果项)
        # {"params": {...}, "wavelength": Å, ...}：启动时从落盘文件读回
        # （app.create_window 的 window.instrument_baseline），保存时再
        # 写回磁盘；W-H 页读同一份。
        self._instrument = getattr(main_window, "instrument_baseline", None)
        self._instrument_name = str(
            getattr(main_window, "instrument_baseline_name", "") or "")
        self._last_wavelength = None
        self._fix_auto_unchecked = False
        # Le Bail 勾上时临时关掉 B / 强度多项式，取消勾选再恢复原选择
        self._lebail_latched = False
        self._lebail_saved_b = False
        self._lebail_saved_poly = False
        # 拟合开始那一刻的参数快照：报告用（拟合完再改下拉框也不会写错）
        self._fit_meta = None
        self._fit_result_note = ""
        # 精修页自己的相库（默认内置精选库）
        self.lib_dir = paths.phase_library_dir()

        self._build_ui()
        theme.normalize_workbench_buttons(self)
        self._refresh_baseline_combo()
        baseline_matches = False
        if self._instrument is not None:
            self._update_instrument_label()
            self.chk_fix_instrument.setEnabled(True)
            # 默认策略：基线波长与当前几何一致时，直接勾“固定仪器”，
            # 不再默认放开 U/V/W/X/Y（2026-12-02 卡死/过参数化修复）。
            try:
                lam = float(_collect_geometry(main_window)["wavelength_m"] * 1e10)
                stored = float(self._instrument.get("wavelength") or 0.0)
                if stored and abs(stored - lam) <= 0.02:
                    baseline_matches = True
                    self.chk_fix_instrument.setChecked(True)
            except (KeyError, TypeError, ValueError):
                pass
        if not baseline_matches:
            # 没有匹配的仪器基线时，Size/Mustrain 与 U/V/W/X/Y 不可辨识；
            # 默认不放开它们（Rwp 不变，但不会再报一个无意义的尺寸）。
            self.chk_micro.setChecked(False)
            self.chk_micro.setToolTip(
                "没有匹配的标样基线时默认关闭：Size/Mustrain 与仪器峰形"
                "强相关，放开容易得到非物理值")
        self.refresh_curves()
        self.refresh_cifs()
        legacy = getattr(main_window, "_legacy_refine_defaults", None)
        if isinstance(legacy, dict):
            try:
                delattr(main_window, "_legacy_refine_defaults")
            except AttributeError:
                pass
            self.apply_legacy_defaults(legacy)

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
            w = min(max(int(getattr(self, "_side_w_before", 330)),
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
        self.curve_combo.setMinimumWidth(110)
        self.curve_combo.currentIndexChanged.connect(self._on_curve_changed)
        top.addWidget(self.curve_combo, 1)
        self.use_focus_btn = QPushButton("用当前图")
        self.use_focus_btn.setToolTip("把焦点所在的 1D 图选进左边的曲线框")
        self.use_focus_btn.clicked.connect(self._use_focus_curve)
        top.addWidget(self.use_focus_btn)
        top.addSpacing(10)
        top.addWidget(QLabel("结构"))
        self.cif_combo = QComboBox()
        self.cif_combo.setMinimumWidth(120)
        self.cif_combo.currentIndexChanged.connect(self._refresh_sites)
        top.addWidget(self.cif_combo, 1)
        self.open_cif_btn = QPushButton("打开 CIF…")
        self.open_cif_btn.setToolTip("从任意位置加入一张 CIF 结构")
        self.open_cif_btn.clicked.connect(self._open_cif)
        top.addWidget(self.open_cif_btn)
        self.bundled_lib_btn = QPushButton("内置相库")
        self.bundled_lib_btn.setToolTip(
            "使用软件自带的精选相库（常见无机物/电池材料），并直接弹出结构选择")
        self.bundled_lib_btn.clicked.connect(self._use_bundled_library)
        top.addWidget(self.bundled_lib_btn)
        self.library_mgr_btn = QPushButton("相库…")
        self.library_mgr_btn.setToolTip(
            "管理相库：内置精选库、已安装的扩展库、在线下载与 zip 导入；"
            "选好相库后会直接弹出结构选择")
        self.library_mgr_btn.clicked.connect(self._open_library_manager)
        top.addWidget(self.library_mgr_btn)
        root.addLayout(top)

        # 几何单独一行：精修模式里参数坞收起了，不能逼用户退出去改几何。
        # 换几何可能换 λ；旧精修结果按旧 λ 算，必须提示/清空。
        geo_row = QHBoxLayout()
        geo_row.setSpacing(6)
        geo_row.addWidget(QLabel("几何"))
        self.geometry_combo = _BelowCombo()
        self.geometry_combo.setObjectName("refine_geometry_combo")
        self.geometry_combo.setMinimumWidth(140)
        self.geometry_combo.setSizePolicy(QSizePolicy.Ignored,
                                          QSizePolicy.Preferred)
        for name, entry in config.CONFIGS.items():
            self.geometry_combo.addItem(
                config.entry_display(name, entry), name)
        self.geometry_combo.currentIndexChanged.connect(
            self._on_geometry_changed)
        geo_row.addWidget(self.geometry_combo, 1)
        self.lambda_label = QLabel("λ")
        self.lambda_label.setWordWrap(True)
        theme.hint(self.lambda_label)
        self.lambda_label.setToolTip(
            "波长跟随第二行「几何」；换几何后旧精修结果会失效")
        geo_row.addWidget(self.lambda_label, 1)
        self.side_toggle = QPushButton("侧栏")
        self.side_toggle.setCheckable(True)
        self.side_toggle.setChecked(True)
        self.side_toggle.setToolTip("显示/收起右侧参数栏（窄窗口给图让地方）")
        self.side_toggle.toggled.connect(self._on_side_toggle)
        geo_row.addWidget(self.side_toggle)
        root.addLayout(geo_row)
        self._refresh_geometry_combo()

        split = GlassSplitter(Qt.Horizontal)
        root.addWidget(split, 1)

        self.side_scroll = QScrollArea()
        left_scroll = self.side_scroll
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 侧栏默认 330 px，允许拖宽（260–440）或收起；诊断文字变化时
        # 不再把分割条推来推去（min/max 夹住，文字换行）。
        left_scroll.setMinimumWidth(260)
        left_scroll.setMaximumWidth(440)
        left_scroll.setSizePolicy(QSizePolicy.Preferred,
                                  QSizePolicy.Expanding)
        self.left_scroll = left_scroll
        self._side_min = 260
        self._side_max = 440
        self._side_default = 330
        self._side_w_before = 330
        self._side_collapsed = False
        # 常驻竖滚动条：诊断卡出现/消失时视口宽度不变，文字不会左右重排。
        left_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(8, 4, 8, 4)
        left_lay.setSpacing(6)

        left_lay.addWidget(section_header("数据", first=True))
        self.range_label = QLabel("还没有选曲线")
        self.range_label.setWordWrap(True)
        theme.hint(self.range_label)
        self.range_label.setToolTip(
            "精修用这条 1D 曲线的积分数据，背景由工作台自己估计；"
            "波长取顶部选中的几何配置。")
        left_lay.addWidget(self.range_label)
        self.source_mode_label = QLabel("")
        self.source_mode_label.setWordWrap(True)
        theme.hint(self.source_mode_label)
        left_lay.addWidget(self.source_mode_label)
        self.qc_label = QLabel("")
        self.qc_label.setWordWrap(True)
        theme.hint(self.qc_label)
        left_lay.addWidget(self.qc_label)

        left_lay.addWidget(section_header("数据评估"))
        self.diag_btn = QPushButton("开始评估（只读）")
        self.diag_btn.setToolTip(
            "评估数据质量（峰数、2θ 覆盖、FWHM 趋势、CIF 峰位对照），"
            "并逐项建议精修选项；只给建议，不自动改勾选/参数")
        self.diag_btn.clicked.connect(self._run_data_check)
        left_lay.addWidget(self.diag_btn)
        self.diag_label = QLabel(
            "选曲线后点 [开始评估（只读）]；只读，不改选项。")
        self.diag_label.setWordWrap(True)
        theme.hint(self.diag_label)
        self.diag_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left_lay.addWidget(self.diag_label)
        self.advice_header = section_header("评估建议")
        left_lay.addWidget(self.advice_header)
        self.advice_label = QLabel("评估完成后这里逐项列出建议。")
        self.advice_label.setWordWrap(True)
        theme.hint(self.advice_label)
        self.advice_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left_lay.addWidget(self.advice_label)
        # 精修后诊断：没有结果时整段隐藏，避免把“数据事实”误当成
        # “精修结论”。结果出来后自动出现（内联，不弹模态框）。
        self.result_diag_header = section_header("精修诊断")
        self.result_diag_header.setVisible(False)
        left_lay.addWidget(self.result_diag_header)
        self.result_diag_label = QLabel("")
        self.result_diag_label.setWordWrap(True)
        theme.hint(self.result_diag_label)
        self.result_diag_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.result_diag_label.setVisible(False)
        left_lay.addWidget(self.result_diag_label)

        left_lay.addWidget(section_header("背景"))
        bg_row = QHBoxLayout()
        bg_row.setSpacing(4)
        self.bg_combo = QComboBox()
        self.bg_combo.addItem("自动基线", "auto")
        self.bg_combo.addItem("自动基线（仅基线）", "auto_flat")
        self.bg_combo.addItem("无", "none")
        self.bg_combo.setItemData(
            0, "滑动窗背景 + 0.25° 局部修正；适合真实数据", Qt.ToolTipRole)
        self.bg_combo.setItemData(
            1, "只估平滑背景，不加 0.25° 局部修正；适合干净/合成数据、"
               "密集尖峰", Qt.ToolTipRole)
        self.bg_combo.setItemData(
            2, "完全不扣背景；只适合已确认零背景的数据", Qt.ToolTipRole)
        bg_row.addWidget(self.bg_combo, 1)
        bg_row.addWidget(QLabel("窗口"))
        self.bg_window = QDoubleSpinBox()
        self.bg_window.setRange(0.05, 3.0)
        self.bg_window.setSingleStep(0.05)
        self.bg_window.setDecimals(2)
        self.bg_window.setValue(0.2)
        self.bg_window.setSuffix(" °")
        self.bg_window.setToolTip(
            "滑动窗口宽度：越小越贴峰底，越大越平缓。"
            "宽峰/实验室数据可放宽到 1–3°；尖峰数据保持 0.2° 左右。")
        self.bg_window.valueChanged.connect(self._remember_bg_window)
        bg_row.addWidget(self.bg_window)
        left_lay.addLayout(bg_row)
        self.suggest_bg_btn = QPushButton("按峰宽建议窗口")
        self.suggest_bg_btn.setToolTip(
            "按当前曲线的峰宽建议窗口：约 8×FWHM，限制在 0.20–3.00°。"
            "宽峰数据会给出更大窗口，避免把峰当背景扣掉。")
        self.suggest_bg_btn.clicked.connect(self._suggest_bg_window)
        left_lay.addWidget(self.suggest_bg_btn)

        left_lay.addWidget(section_header("精修选项"))
        self.chk_cell = QCheckBox("晶胞（按晶系）")
        self.chk_cell.setChecked(True)
        self.chk_cell.setToolTip(
            "按 CIF 晶系放开允许的晶胞参数：立方 a；四方/六方 a,c；"
            "菱方 a,α；正交 a,b,c；单斜 a,b,c + 非 90° 角；三斜六参数")
        self.chk_instr = QCheckBox("仪器峰形 U/V/W/X/Y")
        # 默认仍放开峰形：没有 LaB₆ 基线时，峰宽主要靠它解释；有匹配
        # 基线时下面会自动勾「固定仪器」，_start_fit 会把 U/V/W/X/Y
        # 从 free 里移除（2026-12-02 稳定策略）。
        self.chk_instr.setChecked(True)
        self.chk_instr.setToolTip(
            "Caglioti 与 Lorentzian 峰宽项；关闭后仍会精修常数峰宽 W。"
            "要完全固定峰形，请用标样基线 +「固定仪器」")
        self.chk_micro = QCheckBox("样品微结构 Size/Mustrain")
        self.chk_micro.setChecked(True)
        self.chk_b = QCheckBox("温度因子 B")
        self.chk_b.setToolTip(
            "从 CIF 的 Uiso 起步；默认固定——窄 2θ 范围下 B 与强度标度、"
            "背景强相关，容易被它们吸收；数据含高角峰、想看热振动或精修"
            "占位时再勾。B 与占位是简并对；Le Bail 模式下不可用。")
        self._chk_b_tip = self.chk_b.toolTip()
        self.chk_lebail = QCheckBox("Le Bail（强度自由）")
        self.chk_lebail.setToolTip(
            "每条峰的强度单独解出，不看结构因子；适合只看峰形与晶胞。"
            "勾选后会自动关闭并置灰「温度因子 B」与「强度多项式」")
        self.chk_intensity_poly = QCheckBox("强度多项式（2θ 2 阶）")
        self.chk_intensity_poly.setChecked(False)
        self.chk_intensity_poly.setToolTip(
            "给结构强度乘 1 + a1·z + a2·z²，吸收偏振/吸收/消光等平滑响应；"
            "生产配方默认打开")
        self._chk_poly_tip = self.chk_intensity_poly.toolTip()
        self.chk_displacement = QCheckBox("样品位移（低角 cosθ）")
        self.chk_displacement.setChecked(False)
        self.chk_displacement.setToolTip(
            "Δ2θ = 系数 × cosθ：低角峰整体偏移时用；与 zero（常数平移）"
            "不同，不绑定具体样品/仪器")
        for widget in (self.chk_cell, self.chk_instr, self.chk_micro,
                       self.chk_b, self.chk_lebail, self.chk_intensity_poly,
                       self.chk_displacement):
            left_lay.addWidget(widget)
        recipe_row = QHBoxLayout()
        recipe_row.setSpacing(6)
        self.recipe_load_btn = QPushButton("载入配方…")
        self.recipe_load_btn.setToolTip(
            "从 JSON 文件载入精修配方：其他相、强度多项式、固定仪器与"
            "自由参数；只改本页选项，不动主相 CIF 和曲线")
        self.recipe_load_btn.clicked.connect(self._load_recipe_dialog)
        recipe_row.addWidget(self.recipe_load_btn, 1)
        self.recipe_save_btn = QPushButton("保存配方…")
        theme.style_save_button(self.recipe_save_btn)
        self.recipe_save_btn.setToolTip(
            "把当前精修选项（自由参数、强度多项式、固定仪器、其他相）"
            "存成 JSON 配方文件，方便复用")
        self.recipe_save_btn.clicked.connect(self._save_recipe_dialog)
        recipe_row.addWidget(self.recipe_save_btn, 1)
        left_lay.addLayout(recipe_row)

        left_lay.addWidget(section_header("仪器"))
        baseline_row = QHBoxLayout()
        baseline_row.setSpacing(4)
        self.baseline_combo = QComboBox()
        self.baseline_combo.setMinimumWidth(150)
        self.baseline_combo.setToolTip(
            "已保存的仪器基线（多台仪器/多个波长各存一份）；"
            "选中即用于本次精修与 1D 页 W-H")
        self.baseline_combo.currentIndexChanged.connect(
            self._on_baseline_selected)
        baseline_row.addWidget(self.baseline_combo, 1)
        self.baseline_delete_btn = QPushButton("删除")
        self.baseline_delete_btn.setToolTip("删除选中的已保存基线")
        self.baseline_delete_btn.clicked.connect(self._delete_baseline)
        baseline_row.addWidget(self.baseline_delete_btn)
        left_lay.addLayout(baseline_row)
        self.chk_fix_instrument = QCheckBox("固定仪器（标样基线）")
        self.chk_fix_instrument.setEnabled(False)
        self.chk_fix_instrument.setToolTip(
            "先精修一张标样（LaB₆/CeO₂/Si 等）并点 [保存为仪器基线…]；"
            "之后精修样品时固定 zero/U/V/W/X/Y，只精修样品的晶胞与微结构")
        left_lay.addWidget(self.chk_fix_instrument)
        self.instrument_label = QLabel("仪器基线：未保存")
        self.instrument_label.setWordWrap(True)
        theme.hint(self.instrument_label)
        left_lay.addWidget(self.instrument_label)
        self.save_instrument_btn = QPushButton("保存为仪器基线…")
        theme.style_save_button(self.save_instrument_btn)
        self.save_instrument_btn.setEnabled(False)
        self.save_instrument_btn.setToolTip(
            "把这次标样精修得到的仪器峰形参数存起来，供样品精修复用")
        self.save_instrument_btn.clicked.connect(self._save_instrument_baseline)
        left_lay.addWidget(self.save_instrument_btn)
        self.chk_fix_instrument.toggled.connect(
            lambda on: self.chk_instr.setEnabled(not on))
        self.chk_lebail.toggled.connect(self._on_lebail_toggled)

        # 左侧只放高频控件（2026-11-18 用户 1+2+4；2026-11-19 用户：
        # "宽度是问题、长度可以"——"更多"折叠取消，按钮直接排出来）：
        # 结构参数/额外相用非模态窗口，其余按钮直接放在右侧栏。
        left_lay.addWidget(section_header("进阶"))
        self.site_btn = QPushButton("结构参数（坐标/占位）…")
        self.site_btn.setToolTip(
            "精修主相 CIF 的原子坐标/占位；坐标按空间群只放开允许的方向")
        self.site_btn.clicked.connect(self._show_site_page)
        left_lay.addWidget(self.site_btn)
        self.extra_btn = QPushButton("其他相（多相）…")
        self.extra_btn.setToolTip(
            "多相精修：加入其他相 CIF；每相可选结构因子/Le Bail、"
            "晶胞、峰形、B")
        self.extra_btn.clicked.connect(self._show_extra_page)
        left_lay.addWidget(self.extra_btn)

        self.run_btn = QPushButton("开始精修")
        set_role(self.run_btn, "primary")
        self.run_btn.setToolTip("用选中的 1D 曲线和 CIF 做全谱最小二乘拟合")
        self.run_btn.clicked.connect(self._start_fit)
        left_lay.addWidget(self.run_btn)

        save_row = QHBoxLayout()
        save_row.setSpacing(4)
        self.save_btn = QPushButton("保存图片…")
        theme.style_save_button(self.save_btn)
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_figure)
        self.copy_btn = QPushButton("复制报告")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_report)
        save_row.addWidget(self.save_btn, 1)
        save_row.addWidget(self.copy_btn, 1)
        left_lay.addLayout(save_row)
        self.history_btn = QPushButton("历次精修对比…")
        self.history_btn.setToolTip(
            "查看最近 10 次精修记录，任选两次对比指标、参数与派生量"
            "（只读；随会话恢复）")
        self.history_btn.setEnabled(False)
        self.history_btn.clicked.connect(self._show_history_dialog)
        left_lay.addWidget(self.history_btn)
        self.appearance_btn = QPushButton("画图工作台…")
        self.appearance_btn.setIcon(theme.nav_icon("draw"))
        self.appearance_btn.setIconSize(QSize(theme.NAV_ICON_PX,
                                              theme.NAV_ICON_PX))
        self.appearance_btn.setToolTip(
            "跳到画图工作台改标题/轴标签/精修图外观，并从那里导出"
            "（也可点图右上角的铅笔图标）")
        self.appearance_btn.setEnabled(False)
        self.appearance_btn.clicked.connect(self._edit_appearance)
        left_lay.addWidget(self.appearance_btn)

        self.rwp_label = QLabel("Rwp = —")
        self.rwp_label.setWordWrap(True)
        theme.style(self.rwp_label, "font-size: 15px; font-weight: 600;")
        self.rwp_label.setToolTip(
            "Rwp/Rp：标准 Rietveld 拟合优度（加权/未加权剖面 R）。\n"
            "GoF：约化 χ² = (Rwp/Rexp)²，越接近 1 说明残差只剩计数噪声；"
            "处理产物用等权权重，χ² 不是统计量，不报 GoF。")
        left_lay.addWidget(self.rwp_label)
        self.quality_hint = QLabel("")
        self.quality_hint.setWordWrap(True)
        theme.tone(self.quality_hint, "danger")
        self.quality_hint.setMinimumWidth(0)
        self.quality_hint.setSizePolicy(QSizePolicy.Ignored,
                                        QSizePolicy.Preferred)
        self.quality_hint.setVisible(False)
        left_lay.addWidget(self.quality_hint)
        # 长提示/参数名不反向撑宽侧栏；宽度固定后只换行/省略。
        for _label in (self.range_label, self.source_mode_label,
                       self.qc_label, self.diag_label,
                       self.result_diag_label, self.instrument_label):
            _label.setMinimumWidth(0)
            _label.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
        left_lay.addStretch(1)
        left_scroll.setWidget(left)

        right = GlassSplitter(Qt.Vertical)
        self.fig = Figure(figsize=(7.2, 5.2))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # 拟合图显示控制（2026-12-12）：局部放大 / 差值倍数 / 强度坐标。
        # 只改显示，不改任何拟合参数。
        self.zoom_combo = QComboBox()
        self.zoom_combo.addItem("局部放大窗：关", "off")
        self.zoom_combo.addItem("局部放大窗：低角", "low")
        self.zoom_combo.addItem("局部放大窗：最强峰", "peak")
        self.zoom_combo.addItem("局部放大窗：自定义…", "custom")
        self.zoom_combo.setToolTip("在拟合图里嵌一个局部放大窗（只影响显示）")
        self.zoom_combo.currentIndexChanged.connect(self._on_zoom_changed)
        self.resid_combo = QComboBox()
        for text, value in (("差值 ×1", 1.0), ("差值 ×2", 2.0),
                            ("差值 ×5", 5.0)):
            self.resid_combo.addItem(text, value)
        self.resid_combo.setToolTip("obs−calc 差值曲线放大倍数（只影响显示）")
        self.resid_combo.currentIndexChanged.connect(
            self._on_plot_control_changed)
        self.yscale_combo = QComboBox()
        self.yscale_combo.addItem("强度：线性", "linear")
        self.yscale_combo.addItem("强度：√", "sqrt")
        self.yscale_combo.addItem("强度：log", "log")
        self.yscale_combo.setToolTip("强度轴显示方式（只影响显示）")
        self.yscale_combo.currentIndexChanged.connect(self._on_scale_changed)
        controls = QHBoxLayout()
        controls.setSpacing(4)
        for widget in (self.zoom_combo, self.resid_combo,
                       self.yscale_combo):
            controls.addWidget(widget)
        controls.addStretch(1)
        fig_box = QWidget()
        fig_lay = QVBoxLayout(fig_box)
        fig_lay.setContentsMargins(0, 0, 0, 0)
        fig_lay.setSpacing(2)
        fig_lay.addLayout(controls)
        fig_lay.addWidget(self.canvas, 1)
        right.addWidget(fig_box)
        self._zoom = FigureZoomController(self.canvas, pan_when_off=True)
        self._nav = attach_canvas_nav(
            self.canvas, self._zoom, on_reset=self._reset_zoom,
            on_draw=self._edit_appearance)
        self.zoom_btn = self._nav.zoom_btn
        self.home_btn = self._nav.home_btn
        self.draw_btn = self._nav.draw_btn
        self.zoom_btn.setObjectName("refine_zoom_btn")
        self.home_btn.setObjectName("refine_home_btn")
        self.draw_btn.setObjectName("refine_draw_btn")
        self.draw_btn.setEnabled(False)      # 同左栏 [画图工作台…]：有曲线才亮

        self.tabs = QTabWidget()
        self.param_table = QTableWidget(0, 4)
        self.param_table.setHorizontalHeaderLabels(
            ["参数", "初值", "拟合值", "esd"])
        self.param_table.verticalHeader().setVisible(False)
        self.param_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.param_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.param_table.setAlternatingRowColors(True)
        self.param_table.setShowGrid(False)
        self.param_table.setFrameShape(QFrame.NoFrame)
        self.param_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch)
        self.param_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.param_table.customContextMenuRequested.connect(self._param_menu)
        self.report_view = QPlainTextEdit()
        self.report_view.setReadOnly(True)
        self.report_view.setPlaceholderText("精修完成后这里显示完整报告")

        # 结构参数/额外相 = 配置，不与结果混在一起：改成非模态弹窗
        # （2026-11-18 用户问题 2，按建议 A）。右侧标签只留参数表/报告。
        self.site_dialog = QDialog(self)
        self.site_dialog.resize(1080, 850)
        dialog_style.prepare_dialog(
            self.site_dialog, title="结构参数（原子坐标 / 占位）",
            modal=False)
        site_lay = QVBoxLayout(self.site_dialog)
        site_lay.setContentsMargins(8, 8, 8, 8)
        site_lay.setSpacing(4)
        self.site_hint = QLabel("切到本页时列出当前 CIF 可精修的位点")
        self.site_hint.setWordWrap(True)
        theme.hint(self.site_hint)
        site_lay.addWidget(self.site_hint)
        self.site_table = QTableWidget(0, 6)
        self.site_table.setHorizontalHeaderLabels(
            ["位点", "Wyckoff", "精修坐标",
             "坐标 x, y, z（初值 → 精修后）", "精修占位",
             "占位（初值 → 精修后）"])
        self.site_table.horizontalHeaderItem(3).setToolTip(
            "分数坐标 x / y / z：CIF 初值 → 本次精修结果；"
            "Δ = 精修后 − 初值；esd 为坐标位移拟合标准误")
        self.site_table.horizontalHeaderItem(5).setToolTip(
            "位点总占位：CIF 初值 → 本次精修结果；"
            "Δ = 精修后 − 初值；esd 为占位拟合标准误")
        self.site_table.verticalHeader().setVisible(False)
        self.site_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.site_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.site_table.setWordWrap(True)
        self.site_table.setShowGrid(False)
        self.site_table.setFrameShape(QFrame.NoFrame)
        self.site_table.setAlternatingRowColors(True)
        header = self.site_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        # 位点表在上、3D 结构在下，中间可拖分隔；3D 组件可独立复用。
        self.site_split = GlassSplitter(Qt.Vertical, self.site_dialog)
        self.site_split.setChildrenCollapsible(False)
        self.site_split.addWidget(self.site_table)
        self.site_3d = Structure3DView(self.site_dialog)
        self.site_3d.export_requested.connect(
            self._show_structure_export_dialog)
        self.site_split.addWidget(self.site_3d)
        self.site_split.setStretchFactor(0, 1)
        self.site_split.setStretchFactor(1, 1)
        self.site_split.setSizes([300, 380])
        site_lay.addWidget(self.site_split, 1)
        self.site_dialog.hide()

        self.extra_dialog = QDialog(self)
        self.extra_dialog.resize(460, 320)
        dialog_style.prepare_dialog(self.extra_dialog, title="其他相（多相）",
                                    modal=False)
        extra_lay = QVBoxLayout(self.extra_dialog)
        extra_lay.setContentsMargins(8, 8, 8, 8)
        extra_lay.setSpacing(4)
        self.extra_list = QListWidget()
        self.extra_list.setToolTip("其他相（多相）：可逐相选择结构因子/"
                                   "Le Bail、晶胞、峰形、B")
        extra_lay.addWidget(self.extra_list, 1)
        extra_row = QHBoxLayout()
        extra_row.setSpacing(4)
        self.add_extra_btn = QPushButton("加 CIF…")
        self.add_extra_btn.clicked.connect(self._choose_extra_cif)
        self.remove_extra_btn = QPushButton("移除")
        self.remove_extra_btn.clicked.connect(self._remove_extra_cif)
        self.extra_options_btn = QPushButton("选项…")
        self.extra_options_btn.setToolTip(
            "逐相选择：结构因子 / Le Bail、精修晶胞、峰形（Size/Mustrain）、"
            "温度因子 B")
        self.extra_options_btn.clicked.connect(self._edit_extra_options)
        extra_row.addWidget(self.add_extra_btn, 1)
        extra_row.addWidget(self.remove_extra_btn, 1)
        extra_row.addWidget(self.extra_options_btn)
        extra_lay.addLayout(extra_row)
        self.chk_extra_lebail = QCheckBox("其他相默认强度自由（Le Bail）")
        self.chk_extra_lebail.setChecked(True)
        self.chk_extra_lebail.setToolTip(
            "没有单独设置的其他相：峰强交给数据逐反射解出（适合基片/箔材）")
        extra_lay.addWidget(self.chk_extra_lebail)
        extra_hint = QLabel("其他相可选结构因子/Le Bail、晶胞、峰形、B；"
                            "原子坐标/占位仍只精修主相")
        extra_hint.setWordWrap(True)
        theme.hint(extra_hint)
        extra_lay.addWidget(extra_hint)
        self.extra_dialog.hide()

        # 摘要页（2026-12-12）：Rwp/Rp/χ² + 相分数条，一屏看懂这次精修。
        self.summary_tab = QWidget()
        summary_lay = QVBoxLayout(self.summary_tab)
        summary_lay.setContentsMargins(8, 6, 8, 6)
        summary_lay.setSpacing(6)
        self.summary_headline = QLabel("精修完成后这里显示摘要")
        theme.style(
            self.summary_headline,
            "font-size: 16px; font-weight: 600; color: {TEXT};")
        self.summary_headline.setWordWrap(True)
        self.summary_detail = QLabel("")
        self.summary_detail.setWordWrap(True)
        theme.hint(self.summary_detail)
        summary_lay.addWidget(self.summary_headline)
        summary_lay.addWidget(self.summary_detail)
        self.weight_fig = Figure(figsize=(5.6, 1.6))
        self.weight_canvas = FigureCanvasQTAgg(self.weight_fig)
        self.weight_canvas.setMinimumHeight(150)
        self.weight_canvas.setSizePolicy(QSizePolicy.Expanding,
                                         QSizePolicy.Expanding)
        summary_lay.addWidget(self.weight_canvas, 1)
        self.tabs.addTab(self.summary_tab, "摘要")
        self.tabs.addTab(self.param_table, "参数表")
        self.tabs.addTab(self.report_view, "报告")
        self._fill_summary(None)
        right.addWidget(self.tabs)
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 1)
        # 参数表至少露出五六行：图上三栏 + 残差 + 刻度已经很高，不显式
        # 分配的话分给下方标签页的只剩一条缝。
        right.setSizes([420, 220])
        split.addWidget(right)
        split.addWidget(left_scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([760, 330])
        split.setChildrenCollapsible(False)
        self.main_split = split

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("选一条 1D 曲线和一张 CIF，点 [开始精修]")
        theme.hint(self.status)
        status_row.addWidget(self.status, 1)
        self.fit_progress = QProgressBar()
        self.fit_progress.setObjectName("refine_progress")
        self.fit_progress.setFixedWidth(190)
        self.fit_progress.setMaximumHeight(14)
        self.fit_progress.setVisible(False)
        status_row.addWidget(self.fit_progress)
        self.stop_fit_btn = QPushButton("停止")
        self.stop_fit_btn.setToolTip("停止当前精修；已算出的中间结果丢弃")
        self.stop_fit_btn.setVisible(False)
        self.stop_fit_btn.clicked.connect(self._cancel_fit)
        status_row.addWidget(self.stop_fit_btn)
        root.addLayout(status_row)

    # ── 曲线与结构列表 ───────────────────────────────────────
    def refresh_curves(self):
        """把当前打开、已经算完的 1D 面板列进下拉框（保留原选择）。"""
        keep = self.curve_combo.currentData()
        self.curve_combo.blockSignals(True)
        self.curve_combo.clear()
        seen = set()
        modified = set(getattr(
            self.main, "_workbench_modified_panel_keys", ()) or ())
        for key, dock in getattr(self.main, "plot_docks", {}).items():
            if not str(key).startswith("1D|"):
                continue
            if key in modified:
                continue                      # 已进入画图修改的图不再进分析
            src = getattr(dock, "panel_source", None)
            if src is not None and src.kind == gui_sources.BG:
                continue                    # 处理产物禁入精修（2026-12-02）
            if getattr(dock, "last_tth", None) is None:
                continue
            title = dock.windowTitle() or str(key).split("|", 1)[-1]
            self.curve_combo.addItem(title, key)
            seen.add(str(getattr(dock, "panel_file", "") or ""))
        # 文件栏里的 1D 产物 / 外部 1D 直接可用（2026-11-11）；处理产物
        # **不再列进来**（2026-12-02 用户："直接不允许处理后的 1D 进精修"）：
        # 它已扣背景/平滑/裁剪，Rwp 与定量口径都不再可比。
        self._product_sources = {}
        for source in gui_sources.all_sources(self.main):
            if source.kind not in (gui_sources.ONED, gui_sources.CURVE):
                continue
            key = f"product:{gui_sources.source_id(source)}"
            self._product_sources[key] = source
            kind_text = ("1D 产物" if source.kind == gui_sources.ONED
                         else "外部 1D")
            self.curve_combo.addItem(
                f"{gui_sources.panel_display(source)}（{kind_text}）", key)
        self.curve_combo.blockSignals(False)
        idx = self.curve_combo.findData(keep) if keep else -1
        if idx < 0 and self.curve_combo.count():
            idx = 0
        if idx >= 0:
            self.curve_combo.setCurrentIndex(idx)
        self._on_curve_changed()

    def refresh_cifs(self):
        """列出仓库自带的参考 CIF，外加用户自己打开过的。"""
        keep = self.cif_combo.currentData()
        self.cif_combo.blockSignals(True)
        self.cif_combo.clear()
        seen = set()

        def add(path):
            path = Path(str(path)).expanduser()
            if not path.is_file():
                return
            key = _path_identity(path)
            if key in seen:
                return
            seen.add(key)
            self.cif_combo.addItem(path.stem, str(path))

        base = self.lib_dir
        if base.is_dir():
            for path in sorted(base.glob("*.cif")):
                add(path)
        for path in self._extra_cifs:
            add(path)
        self.cif_combo.blockSignals(False)
        idx = _combo_cif_index(self.cif_combo, keep) if keep else -1
        if idx >= 0:
            self.cif_combo.setCurrentIndex(idx)

    def apply_legacy_defaults(self, defaults):
        """把旧版项目方案里的精修设置导进本页（迁移用；不做一键切换）。"""
        defaults = dict(defaults or {})
        raw_lib = str(defaults.get("phase_library") or "").strip()
        lib = Path(raw_lib).expanduser() if raw_lib else None
        if lib is not None and lib.is_dir():
            self.lib_dir = lib
        else:
            self.lib_dir = paths.phase_library_dir()
        self.refresh_cifs()
        recipe = defaults.get("recipe")
        if isinstance(recipe, dict):
            self._apply_recipe_dict(recipe)
        self._set_status(f"已导入旧方案：精修设置（相库 {self.lib_dir.name}）")

    def set_source(self, curve_key=None, cif_path=None):
        """外部入口（物相工作台的 [送去精修]）预选曲线与 CIF。

        曲线按面板 key 找；CIF 不在当前列表里就加进「用户打开过的」
        那一份再刷新——物相工作台可以用任意相库目录。
        """
        if curve_key:
            idx = self.curve_combo.findData(curve_key)
            if idx >= 0:
                self.curve_combo.setCurrentIndex(idx)
        if cif_path:
            path = Path(str(cif_path)).expanduser()
            idx = _combo_cif_index(self.cif_combo, path)
            if idx < 0:
                key = _path_identity(path)
                if not any(_path_identity(existing) == key
                           for existing in self._extra_cifs):
                    self._extra_cifs.append(path)
                self.refresh_cifs()
                idx = _combo_cif_index(self.cif_combo, path)
            if idx >= 0:
                self.cif_combo.setCurrentIndex(idx)
        # 外部入口（物相 [送去精修]）进来时窗口已经显示：选完曲线立刻
        # 同步画一次，别让第一帧停在空图/占位（2026-11-18 用户反馈）。
        self.render_now()
        self._set_status("已选好曲线与结构，点 [开始精修]")

    def _choose_structure_dialog(self, title: str = "选择结构") -> bool:
        """弹出可搜索的结构列表；选中后直接填进结构下拉（不再手动再点）。"""
        count = self.cif_combo.count()
        if count <= 0:
            self._set_status("当前相库里没有可用的 CIF 结构")
            return False
        dlg = QDialog(self)
        dialog_style.prepare_dialog(dlg, title=title, modal=True,
                                    min_width=380)
        lay = QVBoxLayout(dlg)
        hint = QLabel("选择后直接作为当前精修结构；可在上方搜索结构名。")
        hint.setWordWrap(True)
        theme.hint(hint)
        lay.addWidget(hint)
        search = QLineEdit()
        search.setPlaceholderText("搜索结构名…")
        lay.addWidget(search)
        lst = QListWidget()
        lst.setMinimumHeight(240)
        for i in range(count):
            text = self.cif_combo.itemText(i)
            path = str(self.cif_combo.itemData(i) or "")
            lst.addItem(text)
            it = lst.item(i)
            it.setData(Qt.ItemDataRole.UserRole, i)
            if path:
                it.setToolTip(path)
        lay.addWidget(lst, 1)

        def _filter(text):
            needle = str(text or "").strip().lower()
            first_visible = -1
            for i in range(lst.count()):
                it = lst.item(i)
                visible = (not needle) or needle in it.text().lower() or (
                    needle in str(it.toolTip() or "").lower())
                it.setHidden(not visible)
                if visible and first_visible < 0:
                    first_visible = i
            cur = lst.currentItem()
            if first_visible >= 0 and (
                    cur is None or cur.isHidden()):
                lst.setCurrentRow(first_visible)

        search.textChanged.connect(_filter)
        lst.itemDoubleClicked.connect(lambda _it: dlg.accept())
        cur_idx = self.cif_combo.currentIndex()
        if 0 <= cur_idx < lst.count():
            lst.setCurrentRow(cur_idx)
        dialog_style.footer(dlg, lay, accept_text="使用这个结构",
                            cancel_text="取消")
        search.setFocus()
        if dlg.exec() != QDialog.Accepted:
            return False
        row = lst.currentRow()
        if row < 0 or lst.item(row) is None or lst.item(row).isHidden():
            row = next((i for i in range(lst.count())
                        if not lst.item(i).isHidden()), -1)
        if row < 0:
            return False
        target = lst.item(row).data(Qt.ItemDataRole.UserRole)
        try:
            idx = int(target)
        except (TypeError, ValueError):
            idx = row
        if 0 <= idx < self.cif_combo.count():
            self.cif_combo.setCurrentIndex(idx)
        self._refresh_sites()
        self._set_status(f"已选择结构：{self.cif_combo.currentText()}")
        return True

    def _use_bundled_library(self):
        """[内置相库]：切到随包精选相库并直接弹出结构选择。"""
        self.lib_dir = paths.phase_library_dir()
        self.refresh_cifs()
        count = (len(list(self.lib_dir.glob("*.cif")))
                 if self.lib_dir.is_dir() else 0)
        self._set_status(f"已切换到内置精选相库（{count} 张 CIF）")
        if count:
            self._choose_structure_dialog("内置相库 · 选择结构")

    def _open_library_manager(self):
        from xrd_toolkit.gui.phase_library import PhaseLibraryDialog
        dlg = PhaseLibraryDialog(self, current=self.lib_dir)
        if dlg.exec() != QDialog.Accepted or dlg.chosen_path is None:
            return
        self.lib_dir = Path(dlg.chosen_path)
        self.refresh_cifs()
        count = (len(list(self.lib_dir.glob("*.cif")))
                 if self.lib_dir.is_dir() else 0)
        self._set_status(f"已切换到「{dlg.chosen_name}」（{count} 张 CIF）")
        if count:
            self._choose_structure_dialog(f"「{dlg.chosen_name}」· 选择结构")

    def _open_cif(self):
        start = dialog_style.last_dir("phase_cif", self.lib_dir)
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 CIF", str(start),
            "CIF (*.cif);;所有文件 (*)")
        if not path:
            return
        dialog_style.remember_dir("phase_cif", path)
        chosen = Path(path)
        if chosen not in self._extra_cifs:
            self._extra_cifs.append(chosen)
        self.refresh_cifs()
        idx = self.cif_combo.findData(str(chosen))
        if idx >= 0:
            self.cif_combo.setCurrentIndex(idx)
        self._set_status(f"已加入结构 {chosen.name}")

    # ── 额外相与仪器基线 ────────────────────────────────────
    def add_extra_phase(self, path):
        """加入一张其他相 CIF（多相）；主相/重复/不存在返回 False。"""
        path = Path(str(path)).expanduser()
        if not path.is_file():
            self._set_status(f"找不到其他相 CIF：{path.name}")
            return False
        key = _path_identity(path)
        main_data = (self.cif_combo.currentData()
                     if hasattr(self, "cif_combo") else None)
        if main_data and _path_identity(main_data) == key:
            self._set_status(f"{path.stem} 是当前主相，不能同时作为其他相")
            return False
        if any(_path_identity(existing) == key
               for existing in self._extra_phase_paths):
            return False
        self._extra_phase_paths.append(path)
        self.extra_list.addItem(path.stem)
        item = self.extra_list.item(self.extra_list.count() - 1)
        item.setToolTip(str(path))
        self._update_extra_button()
        self._set_status(f"已加入其他相 {path.stem}")
        return True

    def _update_extra_button(self):
        count = self.extra_list.count()
        self.extra_btn.setText(
            f"其他相（多相 {count}）…" if count else "其他相（多相）…")

    def _current_recipe(self) -> dict:
        """当前精修选项 → 可保存的配方字典（与旧 refine_recipe 同结构）。"""
        free = {
            "cell": bool(self.chk_cell.isChecked()),
            "micro": bool(self.chk_micro.isChecked()),
            "b": bool(self.chk_b.isChecked()),
            "instr": bool(self.chk_instr.isChecked()),
            "displacement": bool(self.chk_displacement.isChecked()),
        }
        extra_cifs = []
        extra_options = {}
        try:
            structures = paths.structures_dir().resolve()
        except OSError:
            structures = None
        for path in self._extra_phase_paths:
            try:
                rel = path.resolve().relative_to(structures) \
                    if structures is not None else None
            except (OSError, ValueError):
                rel = None
            extra_cifs.append(str(rel) if rel is not None else str(path))
            opts = self._extra_options.get(str(path))
            if isinstance(opts, dict) and opts:
                extra_options[path.name] = dict(opts)
        recipe = {
            "free": free,
            "intensity_poly": (
                2 if (self.chk_intensity_poly.isChecked()
                      and not self.chk_lebail.isChecked()) else 0),
            "fixed_instrument": bool(
                self.chk_fix_instrument.isChecked()
                and self.chk_fix_instrument.isEnabled()),
            "bg_mode": str(self.bg_combo.currentData() or "none"),
            "extra_cifs": extra_cifs,
        }
        if extra_options:
            recipe["extra_options"] = extra_options
        if self._recipe_b_iso is not None:
            recipe["b_iso"] = float(self._recipe_b_iso)
        return recipe

    def _apply_recipe_dict(self, recipe) -> bool:
        """把一份配方字典套到本页控件（迁移 / 载入 JSON 共用）。"""
        if not isinstance(recipe, dict):
            return False
        free = recipe.get("free") or {}
        if "cell" in free:
            self.chk_cell.setChecked(bool(free["cell"]))
        if "micro" in free:
            self.chk_micro.setChecked(bool(free["micro"]))
        if "b" in free:
            self.chk_b.setChecked(bool(free["b"]))
        if "instr" in free:
            self.chk_instr.setChecked(bool(free["instr"]))
        if "displacement" in free:
            self.chk_displacement.setChecked(bool(free["displacement"]))
        self.chk_intensity_poly.setChecked(
            int(recipe.get("intensity_poly") or 0) > 0)
        self.chk_lebail.setChecked(False)
        if "fixed_instrument" in recipe:
            # 配方显式写 false 时也要取消（否则会留着之前基线自动勾上的状态；
            # 没有基线、复选框禁用时不可能真的固定仪器，统一按未勾处理）
            want_fixed = bool(recipe.get("fixed_instrument"))
            if want_fixed and not self.chk_fix_instrument.isEnabled():
                want_fixed = False
            self.chk_fix_instrument.setChecked(want_fixed)
        bg_mode = recipe.get("bg_mode")
        if bg_mode in ("auto", "auto_flat", "none"):
            idx = self.bg_combo.findData(bg_mode)
            if idx >= 0:
                self.bg_combo.setCurrentIndex(idx)
        for name in recipe.get("extra_cifs") or []:
            path = Path(name)
            if not path.is_absolute():
                path = paths.structures_dir() / name
            if not path.is_file():
                _log(self.main, f"精修配方：找不到其他相 {path}")
                continue
            if self.add_extra_phase(path):
                opts = (recipe.get("extra_options") or {}).get(
                    Path(name).name)
                if isinstance(opts, dict):
                    self._extra_options[str(path)] = dict(opts)
                self.chk_extra_lebail.setChecked(True)
        b_iso = recipe.get("b_iso")
        self._recipe_b_iso = float(b_iso) if isinstance(
            b_iso, (int, float)) and not isinstance(b_iso, bool) else None
        return True

    def _save_recipe_dialog(self) -> None:
        start = dialog_style.last_dir("refine_recipe", paths.OUTPUTS_DIR)
        path_str, _ = QFileDialog.getSaveFileName(
            self, "保存精修配方", str(Path(start) / "refine_recipe.json"),
            "精修配方 (*.json);;所有文件 (*)")
        if not path_str:
            return
        dialog_style.remember_dir("refine_recipe", path_str)
        path = Path(path_str)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(
                {"version": 1, "refine_recipe": self._current_recipe()},
                ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as err:                     # noqa: BLE001
            QMessageBox.warning(self, "保存配方失败", user_error_text(err))
            return
        _log(self.main, f"精修：配方已保存：{path}")
        self._set_status(f"精修配方已保存：{path.name}")

    def _load_recipe_dialog(self) -> None:
        start = dialog_style.last_dir("refine_recipe", paths.OUTPUTS_DIR)
        path_str, _ = QFileDialog.getOpenFileName(
            self, "载入精修配方", str(start),
            "精修配方 (*.json);;所有文件 (*)")
        if not path_str:
            return
        dialog_style.remember_dir("refine_recipe", path_str)
        try:
            data = json.loads(Path(path_str).read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:       # noqa: BLE001
            self._set_status(f"精修配方读取失败：{user_error_text(err)}")
            return
        recipe = (data.get("refine_recipe")
                  if isinstance(data, dict)
                  and isinstance(data.get("refine_recipe"), dict) else data)
        if not self._apply_recipe_dict(recipe):
            self._set_status("这个文件不是有效的精修配方")
            return
        _log(self.main, f"精修：已载入配方：{Path(path_str).name}")
        self._set_status(f"已载入精修配方：{Path(path_str).name}")

    def _choose_extra_cif(self):
        start = dialog_style.last_dir("phase_cif", self.lib_dir)
        path, _ = QFileDialog.getOpenFileName(
            self, "加入其他相 CIF", str(start),
            "CIF (*.cif);;所有文件 (*)")
        if path:
            dialog_style.remember_dir("phase_cif", path)
            self.add_extra_phase(path)

    def _remove_extra_cif(self):
        row = self.extra_list.currentRow()
        if row < 0:
            return
        self.extra_list.takeItem(row)
        path = self._extra_phase_paths.pop(row)
        self._extra_options.pop(str(path), None)
        self._update_extra_button()

    def _edit_extra_options(self):
        """逐相设置：结构因子/Le Bail、晶胞、峰形、B（多相 Rietveld 入口）。"""
        row = self.extra_list.currentRow()
        if row < 0 or row >= len(self._extra_phase_paths):
            self._set_status("先在列表里选中一个其他相，再点 [选项…]")
            return
        path = self._extra_phase_paths[row]
        opts = dict(self._extra_options.get(str(path)) or {})
        dlg = QDialog(self.extra_dialog)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        lay.addWidget(QLabel("强度来源"))
        kind = QComboBox()
        kind.addItem("结构因子（Rietveld）", False)
        kind.addItem("Le Bail（逐反射强度）", True)
        current_kind = bool(opts.get(
            "refine_intensities", self.chk_extra_lebail.isChecked()))
        kind.setCurrentIndex(1 if current_kind else 0)
        lay.addWidget(kind)
        # 自动换行的灰字说明：按实际宽度撑高（普通 QLabel.setWordWrap
        # 在弹窗里只算一行高，下面的说明会被裁掉——2026-12-31 用户）。
        kind_hint = _WrappedLabel("")
        theme.hint(kind_hint)
        lay.addWidget(kind_hint)
        chk_cell = QCheckBox("精修晶胞（按晶系放开允许参数）")
        chk_cell.setChecked(bool(opts.get("refine_cell", False)))
        lay.addWidget(chk_cell)
        free = set(opts.get("free") or ())
        chk_size = QCheckBox("精修峰形 Size")
        chk_mustrain = QCheckBox("精修峰形 Mustrain")
        chk_b = QCheckBox("精修温度因子 B")
        chk_size.setChecked("size_um" in free)
        chk_mustrain.setChecked("mustrain" in free)
        chk_b.setChecked("b_iso" in free)
        for widget in (chk_size, chk_mustrain, chk_b):
            lay.addWidget(widget)
        b_remember = {"value": bool(chk_b.isChecked())}

        def _sync_kind(*_args):
            is_lebail = bool(kind.currentData())
            if is_lebail:
                if chk_b.isEnabled():
                    b_remember["value"] = bool(chk_b.isChecked())
                chk_b.setChecked(False)
                kind_hint.setText(
                    "Le Bail（逐反射强度）：每根峰的强度由数据解出，"
                    "与主相/其他相的结构因子无关；可继续精修晶胞与"
                    "峰形 Size/Mustrain，温度因子 B 与强度简并、不参与。")
                chk_b.setToolTip(
                    "Le Bail 强度逐反射自由，温度因子 B 不再改变强度；"
                    "勾选会被忽略")
            else:
                chk_b.setChecked(bool(b_remember["value"]))
                kind_hint.setText(
                    "结构因子（Rietveld）：用 CIF 计算强度；可精修晶胞、"
                    "峰形 Size/Mustrain 与温度因子 B。")
                chk_b.setToolTip(
                    "从 CIF 的 Uiso 起步；窄 2θ/峰少时容易与标度、背景"
                    "或占位简并")
            chk_b.setEnabled(not is_lebail)

        kind.currentIndexChanged.connect(_sync_kind)
        _sync_kind()
        hint = _WrappedLabel("原子坐标/占位：其他相暂不支持；主相在 [结构参数] 里改。"
                             "多相定量会自动出现在 wt% 表。")
        theme.hint(hint)
        lay.addWidget(hint)
        dialog_style.footer(dlg, lay, accept_text="确定", cancel_text="取消")
        # 布局与控件全部建好后再按 sizeHint/屏幕夹取尺寸；原先在布局
        # 之前调用会把弹窗先缩成 100×30，文字显示不全。
        dlg.setMinimumWidth(380)
        dialog_style.prepare_dialog(
            dlg, title=f"其他相选项：{path.stem}", modal=True)
        dlg.adjustSize()
        if dlg.exec() != QDialog.Accepted:
            return
        values = dict(opts)
        values["refine_intensities"] = bool(kind.currentData())
        values["refine_cell"] = bool(chk_cell.isChecked())
        new_free = []
        if chk_size.isChecked():
            new_free.append("size_um")
        if chk_mustrain.isChecked():
            new_free.append("mustrain")
        if chk_b.isChecked() and not values["refine_intensities"]:
            new_free.append("b_iso")
        values["free"] = new_free
        self._extra_options[str(path)] = values
        self._set_status(
            f"其他相 {path.stem}："
            f"{'Le Bail' if values['refine_intensities'] else '结构因子'}"
            + ("；精修晶胞" if values["refine_cell"] else "")
            + (f"；自由参数 {'/'.join(new_free)}" if new_free else ""))

    def _refresh_baseline_combo(self, select=None):
        """重建基线下拉：不使用 + 已保存的命名基线。"""
        combo = getattr(self, "baseline_combo", None)
        if combo is None:
            return
        current = (str(select) if select is not None
                   else str(getattr(self, "_instrument_name", "") or ""))
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("（不使用已保存基线）", "")
        for name in baseline_names():
            combo.addItem(name, name)
        idx = combo.findData(current) if current else 0
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        if hasattr(self, "baseline_delete_btn"):
            self.baseline_delete_btn.setEnabled(bool(combo.currentData()))

    def _on_baseline_selected(self, _index):
        """下拉换基线：立即用于本次精修与 1D 页 W-H；空项 = 不使用。"""
        combo = getattr(self, "baseline_combo", None)
        name = str((combo.itemData(combo.currentIndex())
                    if combo is not None else "") or "")
        self._instrument_name = name
        if not name:
            self._instrument = None
            self.main.instrument_baseline = None
            self.main.instrument_baseline_name = ""
            self.chk_fix_instrument.setChecked(False)
            self.chk_fix_instrument.setEnabled(False)
            self._update_instrument_label()
            try:
                set_active_baseline("")
            except (OSError, ValueError) as err:
                _log(self.main, f"保存基线选择失败：{user_error_text(err)}")
            self._set_status("仪器基线：不使用已保存基线")
            self._refresh_baseline_combo()
            return
        record = baseline_record(name)
        if record is None:
            self._set_status(f"仪器基线「{name}」已不存在")
            self._instrument_name = ""
            self._refresh_baseline_combo()
            return
        self._instrument = record
        self.main.instrument_baseline = record
        self.main.instrument_baseline_name = name
        self.chk_fix_instrument.setEnabled(True)
        self._update_instrument_label()
        # 波长和当前几何一致才自动勾「固定仪器」；不一致时留给用户决定
        try:
            lam = float(_collect_geometry(self.main)["wavelength_m"] * 1e10)
            stored = float(record.get("wavelength") or 0.0)
            self.chk_fix_instrument.setChecked(
                bool(stored) and abs(stored - lam) <= 0.02)
        except (KeyError, TypeError, ValueError):
            self.chk_fix_instrument.setChecked(False)
        try:
            set_active_baseline(name)
        except (OSError, ValueError) as err:
            _log(self.main, f"保存基线选择失败：{user_error_text(err)}")
        self._set_status(f"仪器基线：{name}")
        self._refresh_baseline_combo(select=name)

    def _delete_baseline(self):
        """删除当前下拉选中的命名基线。"""
        combo = getattr(self, "baseline_combo", None)
        name = str((combo.currentData() if combo is not None else "") or "")
        if not name:
            return
        answer = QMessageBox.question(
            self, "删除仪器基线", f"删除已保存的仪器基线「{name}」？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            removed = remove_named_baseline(name)
        except OSError as err:
            self._set_status(f"删除失败：{user_error_text(err)}")
            return
        if not removed:
            self._set_status(f"仪器基线「{name}」已不存在")
        if self._instrument_name == name:
            self._instrument_name = ""
            self._instrument = None
            self.main.instrument_baseline = None
            self.main.instrument_baseline_name = ""
            self.chk_fix_instrument.setChecked(False)
            self.chk_fix_instrument.setEnabled(False)
            self._update_instrument_label()
        self._refresh_baseline_combo()
        self._set_status(f"仪器基线已删除：{name}")

    def _update_instrument_label(self):
        if self._instrument is None:
            self.instrument_label.setText("仪器基线：未保存")
            self.instrument_label.setToolTip("")
            return
        p = self._instrument["params"]
        text = (
            "仪器基线：zero {zero:.4f}°，U {u:.3g}，V {v:.3g}，"
            "W {w:.3g}，X {x:.3g}，Y {y:.3g}（λ {lam:.4f} Å）".format(
                zero=p.get("zero", float("nan")),
                u=p.get("u", float("nan")),
                v=p.get("v", float("nan")),
                w=p.get("w", float("nan")),
                x=p.get("x", float("nan")),
                y=p.get("y", float("nan")),
                lam=self._instrument.get("wavelength", 0.0)))
        if self._instrument_name:
            text += f"（{self._instrument_name}）"
        self.instrument_label.setText(text)
        # 落盘的基线带名称/来源/时间；悬停看全，免得挤在状态行里
        bits = []
        if self._instrument_name:
            bits.append(f"名称：{self._instrument_name}")
        if self._instrument.get("source"):
            bits.append(f"来源：{self._instrument['source']}")
        if self._instrument.get("saved_at"):
            bits.append(f"保存时间：{self._instrument['saved_at']}")
        self.instrument_label.setToolTip("\n".join(bits))

    def _save_instrument_baseline(self):
        """把这次标样精修的仪器峰形参数存成一份命名基线。

        不强制文件名含 lab6：LaB₆/CeO₂/Si 等标样都可以；用户自己
        负责选一张峰形稳定的标样。默认名字按来源/波长起，可改。
        """
        if self.result is None:
            self._set_status("先精修一张标样再存仪器基线")
            return
        cif = self.cif_combo.currentData() or ""
        if not cif:
            self._set_status("先选一张标样 CIF 再存仪器基线")
            return
        names = ("zero", "u", "v", "w", "x", "y")
        params = {name: float(self.result.params[name]) for name in names
                  if name in self.result.params}
        record = {
            "params": params,
            "wavelength": float(self._last_wavelength or 0.0),
            "source": Path(cif).name,
        }
        default = suggested_name(record)
        name, ok = QInputDialog.getText(
            self, "保存仪器基线", "基线名称（多台仪器/多个波长各存一份）：",
            text=default)
        name = str(name or "").strip()
        if not ok or not name:
            return
        if name in baseline_names() and name != self._instrument_name:
            answer = QMessageBox.question(
                self, "覆盖仪器基线",
                f"已存在同名仪器基线「{name}」，是否覆盖？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        try:
            saved_name = save_named_baseline(name, record)
        except (OSError, ValueError) as err:
            # 写失败不影响本次运行，但要在状态行说清楚，不能假装保存成功
            self._instrument = record
            self._instrument_name = name
            self.main.instrument_baseline = record
            self.main.instrument_baseline_name = name
            self._update_instrument_label()
            self.chk_fix_instrument.setEnabled(True)
            self.chk_fix_instrument.setChecked(True)
            self._refresh_baseline_combo(select=name)
            self._set_status(
                f"仪器基线已用于本次运行，但写入失败：{user_error_text(err)}")
            return
        stored = baseline_record(saved_name) or record
        self._instrument = stored
        self._instrument_name = saved_name
        self.main.instrument_baseline = stored
        self.main.instrument_baseline_name = saved_name
        self._update_instrument_label()
        self.chk_fix_instrument.setEnabled(True)
        self.chk_fix_instrument.setChecked(True)
        self._refresh_baseline_combo(select=saved_name)
        self._set_status(f"仪器基线已保存：{saved_name}")

    def _fixed_instrument(self, wavelength):
        """勾了「固定仪器」就返回参数字典；波长不符返回 "mismatch"。"""
        if not self.chk_fix_instrument.isChecked() or self._instrument is None:
            return None
        stored = float(self._instrument["wavelength"])
        if abs(stored - float(wavelength)) > 0.01:
            return "mismatch"
        return dict(self._instrument["params"])

    def _selected_dock(self):
        key = self.curve_combo.currentData()
        if not key:
            return None
        return getattr(self.main, "plot_docks", {}).get(key)

    def _current_source(self):
        key = self.curve_combo.currentData()
        if not key:
            return None
        if str(key).startswith("product:"):
            return self._product_sources.get(key)
        if str(key).startswith("1D|"):
            # 打开的面板也记着自己的来源（plot/view_flow.py 的
            # panel_source）；处理产物做成 1D 面板后仍是 BG，不能只看 key。
            dock = getattr(self.main, "plot_docks", {}).get(key)
            return getattr(dock, "panel_source", None)
        return None

    def _update_curve_mode(self):
        """按来源切换背景/权重口径：处理产物不二次扣背景、等权。"""
        if not self.curve_combo.currentData():
            self._processed_curve = False
            self.source_mode_label.clear()
            if hasattr(self, "qc_label"):
                self.qc_label.clear()
            return
        source = self._current_source()
        processed = bool(source is not None
                         and source.kind == gui_sources.BG)
        self._processed_curve = processed
        if processed:
            idx = self.bg_combo.findData("none")
            if idx >= 0:
                self.bg_combo.setCurrentIndex(idx)
            self.bg_combo.setEnabled(False)
            self.bg_window.setEnabled(False)
            # 处理产物是"红利警告"（不可定量），1D 产物走灰字普通提示
            # （2026-11-18 用户："处理产物拟合太差，而且不弹红字"）。
            theme.tone(self.source_mode_label, "danger")
            self.source_mode_label.setText(
                "处理产物：已扣过背景/可能平滑过。本次不再次扣背景、"
                "用等权；Rwp/esd/wt% 只作相对参考，定量请选 1D 产物。")
        elif source is not None and source.kind == gui_sources.CURVE:
            self.bg_combo.setEnabled(True)
            self.bg_window.setEnabled(True)
            if self.bg_combo.currentData() == "none":
                idx = self.bg_combo.findData("auto")
                if idx >= 0:
                    self.bg_combo.setCurrentIndex(idx)
            theme.tone(self.source_mode_label, "warn")
            self.source_mode_label.setText(
                "外部 1D 曲线：无法确认是否已扣背景/平滑过。若已处理，"
                "Rwp/esd/wt% 只能作相对参考；定量请用原始 1D 产物。")
        else:
            self.bg_combo.setEnabled(True)
            self.bg_window.setEnabled(True)
            if self.bg_combo.currentData() == "none":
                idx = self.bg_combo.findData("auto")
                if idx >= 0:
                    self.bg_combo.setCurrentIndex(idx)
            theme.hint(self.source_mode_label)
            self.source_mode_label.setText(
                "1D 产物/面板积分曲线：原始计数数据，可用 Poisson 权重"
                "和自动背景做全谱定量。")
        self._refresh_curve_qc()

    def _remember_bg_window(self, value=None):
        """记住当前曲线用过的背景窗口，换回来时恢复。"""
        key = self.curve_combo.currentData() if hasattr(
            self, "curve_combo") else None
        if key:
            self._bg_window_by_curve[str(key)] = float(
                self.bg_window.value() if value is None else value)

    def _restore_bg_window(self, key):
        if not key:
            return
        value = self._bg_window_by_curve.get(str(key))
        if value is None:
            return
        self.bg_window.blockSignals(True)
        try:
            self.bg_window.setValue(float(value))
        finally:
            self.bg_window.blockSignals(False)

    def _suggest_bg_window(self):
        """按当前曲线的典型峰宽给背景窗口建议。"""
        curve = self._curve_data()
        if curve is None:
            self._set_status("先选一条 1D 曲线，再按峰宽建议背景窗口")
            return None
        tth, y = curve
        tth = np.asarray(tth, dtype=float)
        y = np.asarray(y, dtype=float)
        good = np.isfinite(tth) & np.isfinite(y)
        tth, y = tth[good], y[good]
        if tth.size < 20:
            self._set_status("曲线点太少，无法按峰宽建议")
            return None
        try:
            from scipy.signal import find_peaks, peak_widths
        except ImportError:
            self._set_status("缺少 scipy，无法按峰宽建议")
            return None
        span = float(np.max(y) - np.min(y))
        peaks, _ = find_peaks(
            y, prominence=max(0.03 * span, 1e-12), distance=3)
        if peaks.size < 2:
            self._set_status("没有识别到足够峰，先检查曲线或手动填窗口")
            return None
        step = float(np.median(np.diff(tth)))
        widths = peak_widths(y, peaks, rel_height=0.5)[0] * step
        widths = widths[np.isfinite(widths) & (widths >= 0.02)
                        & (widths <= 1.0)]
        if widths.size == 0:
            self._set_status("峰宽无法估计，先检查曲线或手动填窗口")
            return None
        typical = float(np.percentile(widths, 75))
        # 宽 2θ 范围 + 极尖峰：8×FWHM 可能只有 0.8°，峰尾/邻近峰会让
        # 自动基线在个别峰位鼓起或下凹；给一个 1.5° 下限。窄范围数据
        # 保留原来的 8×FWHM，避免窗口大到吃掉低角背景。
        tth_span = float(tth.max() - tth.min())
        floor = 1.5 if tth_span >= 30.0 else 0.20
        raw = 8.0 * typical
        suggested = float(np.clip(max(raw, floor), 0.20, 3.0))
        self.bg_window.setValue(round(suggested, 2))
        if tth_span >= 30.0 and raw < floor:
            self._set_status(
                f"按峰宽：典型 FWHM ≈ {typical:.3f}°，8×FWHM ≈ "
                f"{raw:.2f}°；宽角曲线防基线鼓包，窗口下限取 "
                f"{floor:.2f}°（可手动调小，峰位背景异常时再加大）")
        else:
            self._set_status(
                f"按峰宽：典型 FWHM ≈ {typical:.3f}°，建议窗口 "
                f"{suggested:.2f}°（可再手动调；峰位背景异常时加大窗口）")
        return suggested

    def _refine_context(self, wavelength=None) -> dict:
        """采集当前精修选项/基线/背景窗口状态（只读快照，供评估建议使用）。"""
        fixed = False
        if wavelength is not None:
            try:
                fixed = bool(self._fixed_instrument(wavelength))
            except Exception:                          # noqa: BLE001
                fixed = False
        baseline = ""
        if self._instrument is not None:
            baseline = str(self._instrument.get("name") or "")
            combo = getattr(self, "baseline_combo", None)
            if combo is not None:
                txt = combo.currentText().strip()
                if txt:
                    baseline = txt
        return {
            "checked": {
                "cell": bool(self.chk_cell.isChecked()),
                "displacement": bool(self.chk_displacement.isChecked()),
                "instr": bool(self.chk_instr.isChecked()),
                "micro": bool(self.chk_micro.isChecked()),
                "b": bool(self.chk_b.isChecked()),
                "lebail": bool(self.chk_lebail.isChecked()),
                "intensity_poly": bool(
                    self.chk_intensity_poly.isChecked()
                    and not self.chk_lebail.isChecked()),
            },
            "fixed_instrument": fixed,
            "has_baseline": self._instrument is not None,
            "baseline_name": baseline,
            "bg_window": float(self.bg_window.value()),
            "has_cif": bool(self.cif_combo.currentData()),
        }

    def _update_result_diagnosis(self, result):
        """精修诊断卡：只在有结果时显示，内联，不弹模态框。"""
        if result is None:
            self.result_diag_header.setVisible(False)
            self.result_diag_label.clear()
            self.result_diag_label.setVisible(False)
            return
        wavelength = getattr(self, "_last_wavelength", None)
        lines = _result_diag_lines(
            result, self._refine_context(wavelength))
        self.result_diag_label.setText("\n".join(lines))
        self.result_diag_header.setVisible(True)
        self.result_diag_label.setVisible(True)

    def _run_data_check(self):
        """只读数据评估：后台算，右栏显示证据与逐项建议，不改任何勾选/参数。"""
        if self._diag_task is not None:
            self._set_status("数据评估还在跑，请稍候")
            return
        curve = self._curve_data()
        if curve is None:
            self._set_status("先选一条 1D 曲线，再做数据评估")
            return
        tth, y = curve
        wavelength = getattr(self, "_last_wavelength", None)
        if wavelength is None:
            try:
                wavelength = float(
                    _collect_geometry(self.main)["wavelength_m"] * 1e10)
            except (KeyError, TypeError, ValueError):
                wavelength = None
        cif_path = self.cif_combo.currentData()
        context = self._refine_context(wavelength)
        self._diag_seq += 1
        seq = self._diag_seq
        self.diag_btn.setEnabled(False)
        self.diag_label.setText("评估中…（后台计算，不阻塞界面）")
        if hasattr(self, "advice_label"):
            self.advice_label.setText("评估中…")
        task = None

        def done(result):
            self.main._tasks.remove(task)
            if self._diag_task is task:
                self._diag_task = None
                self.diag_btn.setEnabled(True)
            if seq == self._diag_seq:
                try:
                    evidence, advice = result
                except (TypeError, ValueError):
                    evidence, advice = result, []
                self.diag_label.setText("\n".join(evidence))
                if hasattr(self, "advice_label"):
                    self.advice_label.setText(
                        "\n".join(advice) if advice else "暂无逐项建议。")
                self._set_status("数据评估完成（只读建议，选项未改）")

        def error(message):
            self.main._tasks.remove(task)
            if self._diag_task is task:
                self._diag_task = None
                self.diag_btn.setEnabled(True)
            if seq == self._diag_seq:
                self.diag_label.setText(f"评估失败：{message}")
                if hasattr(self, "advice_label"):
                    self.advice_label.setText("评估失败，暂无逐项建议。")
                self._set_status(f"数据评估失败：{message}")

        task = BackgroundTask(
            _data_check_lines, tth, y, cif_path, wavelength, context,
            on_done=done, on_error=error)
        self._diag_task = task
        self.main._tasks.append(task)
        task.start()

    def _refresh_curve_qc(self):
        """输入体检：提示 1D 曲线里疑似未掩膜的孤立热像素尖峰。

        只提示，不改数据——真正的遮罩在掩膜工作台完成（局部坏点）。
        """
        if not hasattr(self, "qc_label"):
            return
        curve = self._curve_data()
        if curve is None:
            self.qc_label.clear()
            return
        tth, y = curve
        _pos, clusters = find_isolated_spikes(tth, y)
        if not clusters:
            theme.hint(self.qc_label)
            self.qc_label.setText("输入体检：未发现明显的孤立尖峰。")
            return
        shown = ", ".join(f"{c[2]:.2f}°" for c in clusters[:6])
        more = "…" if len(clusters) > 6 else ""
        theme.tone(self.qc_label, "warn")
        self.qc_label.setText(
            f"输入体检：{len(clusters)} 处疑似未掩膜坏点/尖峰"
            f"（2θ {shown}{more}）。建议先回掩膜工作台 [孤立坏点]，"
            f"保存掩膜后重新积分 1D；直接精修可能明显抬高 Rwp。")

    def _curve_data(self):
        """下拉里选中的曲线 → (2θ, 强度)；面板或文件栏产物都行。"""
        key = self.curve_combo.currentData()
        if not key:
            return None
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

    def _use_focus_curve(self):
        key = getattr(self.main, "focus_panel", None)
        idx = self.curve_combo.findData(key)
        if idx < 0:
            self._set_status("当前焦点不是 1D 图；先在文件栏双击一张 1D 产物")
            return
        self.curve_combo.setCurrentIndex(idx)

    def select_source(self, source):
        """文件栏双击：把这一条 1D 产物/外部 1D 设为当前曲线。"""
        if source.kind == gui_sources.BG:
            self._set_status(
                "处理产物不能进精修（已扣背景/可能平滑过）；"
                "请选原始 1D 或 1D 产物")
            return False
        self.refresh_curves()
        sid = gui_sources.source_id(source)
        for key in (f"1D|{sid}", f"product:{sid}"):
            idx = self.curve_combo.findData(key)
            if idx >= 0:
                self.curve_combo.setCurrentIndex(idx)
                return True
        self._set_status("这条数据还没有可用的 1D 曲线；先在 1D 页出图")
        return False

    def _on_curve_changed(self):
        self.curve_combo.setToolTip(self.curve_combo.currentText())
        self._diag_seq += 1
        if hasattr(self, "diag_label"):
            self.diag_label.setText(
                "曲线已换，重新点 [开始评估（只读）]。")
            if hasattr(self, "advice_label"):
                self.advice_label.setText(
                    "重新点 [开始评估（只读）] 后刷新逐项建议。")
        # 文件栏蓝点 = 当前曲线这张图开着（2026-11-12）
        set_workbench_open(
            self.main,
            gui_sources.file_bar_id_from_curve_key(
                self.curve_combo.currentData()))
        curve = self._curve_data()
        tth = curve[0] if curve is not None else None
        if tth is None:
            self.range_label.setText("还没有选曲线")
        else:
            tth = np.asarray(tth, dtype=float)
            self.range_label.setText(
                f"2θ {tth.min():.3f}–{tth.max():.3f}°，{tth.size} 点")
        self._refresh_lambda_label()
        key = self.curve_combo.currentData()
        old_key = getattr(self, "_curve_key", None)
        if old_key and old_key != key:
            self._remember_bg_window()
        if key != old_key:
            self._zoom.clear_view()
            # 换曲线：旧拟合结果作废，别让图和表对不上
            self._curve_key = key
            self._restore_bg_window(key)
            self.result = None
            self._fit_meta = None
            self._fit_result_note = ""
            self.rwp_label.setText("Rwp = —")
            self._reset_quality_hint()
            self.report_view.clear()
            self.param_table.setRowCount(0)
            self._fill_summary(None)
            self.save_btn.setEnabled(False)
            self.copy_btn.setEnabled(False)
            self._update_result_diagnosis(None)
        self.appearance_btn.setEnabled(curve is not None)
        if getattr(self, "draw_btn", None) is not None:
            self.draw_btn.setEnabled(curve is not None)
        self._update_curve_mode()
        if self.result is None:
            self._draw_observed()

    # ── 结构参数（原子坐标 / 占位）──────────────────────────
    def _show_site_page(self):
        """左侧入口：打开非模态「结构参数」窗口并分析位点。"""
        self._ensure_sites()
        if self._site_model is not None:
            self._update_site_values()
        self.site_dialog.show()
        self.site_dialog.raise_()
        self.site_dialog.activateWindow()

    def _show_extra_page(self):
        self.extra_dialog.show()
        self.extra_dialog.raise_()
        self.extra_dialog.activateWindow()

    def _refresh_sites(self):
        """换 CIF：丢掉旧位点表；结构参数窗口开着就立刻重列。"""
        self.cif_combo.setToolTip(self.cif_combo.currentText())
        self._diag_seq += 1
        if hasattr(self, "diag_label"):
            self.diag_label.setText(
                "结构已换，重新点 [开始评估（只读）]。")
            if hasattr(self, "advice_label"):
                self.advice_label.setText(
                    "重新点 [开始评估（只读）] 后刷新逐项建议。")
        self._site_model = None
        self._site_cif = None
        self._site_rows = {}
        self._site_info_items = {}
        self.site_table.setRowCount(0)
        if hasattr(self, "site_3d"):
            self.site_3d.set_scene(None)
        if self.site_dialog.isVisible():
            self._ensure_sites()
        self._apply_site_enabled()

    def _site_result_state(self):
        """当前精修结果是否属于这张 CIF：返回 (result 或 None, 提示语)。"""
        if self.result is None:
            return None, ("尚未精修：下表为 CIF 初值，完成精修后显示修后"
                          "位置、Δ 与 esd")
        meta = self._fit_meta or {}
        meta_cif = str(meta.get("cif") or "")
        current = str(self.cif_combo.currentData() or self._site_cif or "")
        if not meta_cif:
            return None, "当前结果未记录对应 CIF，暂不显示修后位置"
        if current and _path_identity(meta_cif) != _path_identity(current):
            return None, ("当前精修结果属于另一张 CIF，暂不显示修后位置；"
                          "请重新精修")
        return self.result, ("下表：CIF 初值 → 本次精修结果（Δ = 精修后 − "
                             "初值，esd 为拟合标准误）；同一轨道等效位点一起移动")

    def _update_site_values(self):
        """按当前结果刷新结构参数弹窗里的初值 → 精修后 / Δ / esd 与 3D。"""
        if self._site_model is None:
            if hasattr(self, "site_3d"):
                self.site_3d.set_scene(None)
            return
        result, _message = self._site_result_state()
        rows = _site_refinement_rows(self._site_model, result)
        coord_tip = (
            "分数坐标 x / y / z：CIF 初值 → 本次精修结果；"
            "Δ = 精修后 − 初值；esd 为拟合标准误；同一轨道等效位点一起移动")
        occ_tip = (
            "位点总占位：CIF 初值 → 本次精修结果；"
            "Δ = 精修后 − 初值；esd 为拟合标准误")
        for row_index, data in enumerate(rows):
            coord_item = self.site_table.item(row_index, 3)
            occ_item = self.site_table.item(row_index, 5)
            if coord_item is not None:
                coord_item.setText(_format_site_coord_text(data))
                coord_item.setToolTip(coord_tip)
            if occ_item is not None:
                occ_item.setText(_format_site_occ_text(data))
                occ_item.setToolTip(occ_tip)
        self.site_table.resizeRowsToContents()
        if hasattr(self, "site_3d"):
            params = (getattr(result, "params", None)
                      if result is not None else None)
            self.site_3d.set_scene(
                build_structure_scene(self._site_model, params))
        self._apply_site_enabled()

    # ── 3D 结构 / 位点数据保存 ───────────────────────────────
    def _make_structure_export_dialog(self):
        if self._site_model is None:
            return None
        cif_path = str(self.cif_combo.currentData() or self._site_cif or "")
        cif_name = Path(cif_path).stem if cif_path else "structure"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        prefix = f"structure_{_safe_filename_part(cif_name)}_{stamp}"
        result, _msg = self._site_result_state()
        return _StructureExportDialog(
            self.site_dialog, cif_name=cif_name,
            has_result=result is not None, view=self.site_3d,
            default_dir=str(dialog_style.last_dir(
                "structure_export", paths.default_outputs_dir())),
            default_prefix=prefix)

    def _show_structure_export_dialog(self):
        if self._site_model is None:
            self._set_status("先打开「结构参数」并选一张可分析的 CIF，再保存 3D")
            return
        dlg = self._make_structure_export_dialog()
        if dlg.exec() != QDialog.Accepted:
            return
        opts = dlg.options()
        try:
            saved = self._export_structure_files(opts)
        except Exception as err:                       # noqa: BLE001
            msg = user_error_text(err)
            QMessageBox.critical(self.site_dialog, "保存失败", msg)
            self._set_status(f"3D 结构保存失败：{msg}")
            _log(self.main, f"3D 结构保存失败：{msg}")
            return
        names = "、".join(path.name for path in saved)
        folder = Path(str(opts.get("folder") or "")).expanduser()
        dialog_style.remember_dir("structure_export", folder)
        self._set_status(
            f"已保存 3D 结构导出（{len(saved)} 个文件）：{names}")
        _log(self.main, f"3D 结构导出：{names} -> {folder}")

    def _export_structure_files(self, opts):
        """按勾选内容写出 3D 图 + 位点表 CSV + 原子坐标 CSV。"""
        folder_text = str(opts.get("folder") or "").strip()
        if not folder_text:
            raise ValueError("保存文件夹不能为空")
        folder = Path(folder_text).expanduser()
        if not str(folder):
            raise ValueError("保存文件夹不能为空")
        prefix = _safe_filename_part(
            str(opts.get("prefix") or ""), "structure")
        folder.mkdir(parents=True, exist_ok=True)
        saved = []
        if opts.get("image"):
            ext = ".svg" if str(opts.get("image_format")) == "svg" else ".png"
            path = _unique_output_path(folder / f"{prefix}{ext}")
            self.site_3d.save_image(
                path, scale=opts.get("scale", 1),
                show_compare=bool(opts.get("show_compare", True)),
                show_bonds=bool(opts.get("show_bonds", True)),
                show_cell=bool(opts.get("show_cell", True)),
                transparent=bool(opts.get("transparent", False)),
                legend=bool(opts.get("legend", True)))
            saved.append(path)
        if opts.get("sites_csv"):
            path = _unique_output_path(folder / f"{prefix}_sites.csv")
            self._write_site_table_csv(path)
            saved.append(path)
        if opts.get("atoms_csv"):
            path = _unique_output_path(folder / f"{prefix}_atoms.csv")
            self._write_atom_coords_csv(path)
            saved.append(path)
        return saved

    def _write_site_table_csv(self, path):
        """把当前位点表写成 CSV：每个位点一行，含初值/精修后/Δ/esd/占位。"""
        if self._site_model is None:
            raise ValueError("还没有可导出的结构位点")
        result, msg = self._site_result_state()
        rows = _site_refinement_rows(self._site_model, result)
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")

        def num(value, digits=6):
            number = _finite_float(value)
            return "" if number is None else f"{number:.{digits}f}"

        cif_path = str(self.cif_combo.currentData() or self._site_cif or "")
        try:
            with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write("# XRD Toolkit structure sites\n")
                fh.write(f"# cif: {cif_path}\n")
                fh.write(
                    f"# space_group: {self._site_model.space_group}\n")
                fh.write(
                    f"# result_applied: "
                    f"{'yes' if result is not None else 'no'}\n")
                fh.write(f"# result_note: {msg}\n")
                fh.write(
                    f"# generated: "
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                writer = csv.writer(fh)
                writer.writerow([
                    "site", "wyckoff", "equivalent_sites",
                    "free_directions", "coord_refined",
                    "x_initial", "y_initial", "z_initial",
                    "x_refined", "y_refined", "z_refined",
                    "dx", "dy", "dz",
                    "esd_x", "esd_y", "esd_z", "esd_note",
                    "delta_angstrom",
                    "occ_refined", "occ_initial", "occ_refined_value",
                    "delta_occ", "occ_esd",
                ])
                for row in rows:
                    base = row.get("base_xyz") or (None, None, None)
                    final = row.get("final_xyz")
                    delta = row.get("delta_xyz")
                    esd_xyz = row.get("coord_esd_xyz")
                    coord_ref = bool(row.get("coord_refined"))
                    occ_ref = bool(row.get("occ_refined"))
                    esd_x = esd_y = esd_z = ""
                    if coord_ref and esd_xyz is not None:
                        esd_x = num(esd_xyz[0])
                        esd_y = num(esd_xyz[1])
                        esd_z = num(esd_xyz[2])
                    writer.writerow([
                        row.get("label", ""), row.get("wyckoff", ""),
                        int(row.get("n_equiv") or 0),
                        " ".join(row.get("params") or ()),
                        "yes" if coord_ref else "no",
                        num(base[0]), num(base[1]), num(base[2]),
                        num(final[0]) if coord_ref and final else "",
                        num(final[1]) if coord_ref and final else "",
                        num(final[2]) if coord_ref and final else "",
                        num(delta[0]) if coord_ref and delta else "",
                        num(delta[1]) if coord_ref and delta else "",
                        num(delta[2]) if coord_ref and delta else "",
                        esd_x, esd_y, esd_z,
                        str(row.get("coord_esd_note") or ""),
                        num(row.get("delta_angstrom"), 5),
                        "yes" if occ_ref else "no",
                        num(row.get("base_occ")),
                        num(row.get("final_occ")) if occ_ref else "",
                        num(row.get("delta_occ")) if occ_ref else "",
                        num(row.get("occ_esd")) if occ_ref else "",
                    ])
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return path

    def _write_atom_coords_csv(self, path):
        """把全部原子的初值/精修后分数坐标与占位写成 CSV。"""
        if self._site_model is None:
            raise ValueError("还没有可导出的原子坐标")
        result, msg = self._site_result_state()
        params = getattr(result, "params", None) \
            if result is not None else None
        scene = build_structure_scene(self._site_model, params)
        if scene is None:
            raise ValueError("没有可导出的结构")
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")

        def num(value, digits=6):
            number = _finite_float(value)
            return "" if number is None else f"{number:.{digits}f}"

        cif_path = str(self.cif_combo.currentData() or self._site_cif or "")
        try:
            with open(tmp, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write("# XRD Toolkit structure atom coordinates\n")
                fh.write(f"# cif: {cif_path}\n")
                fh.write(
                    f"# space_group: {self._site_model.space_group}\n")
                fh.write(
                    f"# result_applied: "
                    f"{'yes' if result is not None else 'no'}\n")
                fh.write(f"# result_note: {msg}\n")
                fh.write("# coordinates: fractional; refined wrapped to [0,1)\n")
                fh.write(f"# generated: "
                         f"{time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                writer = csv.writer(fh)
                writer.writerow([
                    "atom_index", "element",
                    "initial_x", "initial_y", "initial_z",
                    "refined_x", "refined_y", "refined_z",
                    "delta_x", "delta_y", "delta_z",
                    "initial_occupancy", "final_occupancy", "moved",
                ])
                for idx, atom in enumerate(scene.get("atoms") or []):
                    ini = atom.get("initial_frac") or (0, 0, 0)
                    out = atom.get("final_frac") or ini
                    delta = [float(out[k]) - float(ini[k])
                             for k in range(3)]
                    wrapped = [float(out[k]) % 1.0 for k in range(3)]
                    writer.writerow([
                        idx, atom.get("element", ""),
                        num(ini[0]), num(ini[1]), num(ini[2]),
                        num(wrapped[0]), num(wrapped[1]), num(wrapped[2]),
                        num(delta[0]), num(delta[1]), num(delta[2]),
                        num(atom.get("initial_occ")),
                        num(atom.get("final_occ")),
                        "yes" if atom.get("moved") else "no",
                    ])
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return path

    def _ensure_sites(self):
        """按当前 CIF 的空间群列轨道（代表位点 + 允许方向）。

        空间群分析在界面线程做；只在小节展开/换 CIF 时触发一次，
        典型 CIF（几十个原子）眨眼完成。
        """
        path = self.cif_combo.currentData()
        if not path:
            self.site_hint.setText("先在顶部选一张 CIF")
            return
        if self._site_model is not None and self._site_cif == str(path):
            return
        self._site_rows = {}
        self._site_info_items = {}
        self.site_table.setRowCount(0)
        self._site_model = None
        self._site_cif = None
        self.site_hint.setText(f"读取 {Path(path).name} 的位点…")
        try:
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation.site_model import SiteModel
            model = SiteModel(load_structure(str(path)))
        except Exception as err:                       # noqa: BLE001
            self.site_hint.setText(
                f"这张 CIF 不能精修原子位置：{user_error_text(err)}")
            if hasattr(self, "site_3d"):
                self.site_3d.set_scene(None)
            return
        self._site_model = model
        self._site_cif = str(path)
        for orbit in model.orbits.values():
            row = self.site_table.rowCount()
            self.site_table.insertRow(row)
            label = QTableWidgetItem(orbit.label)
            if orbit.params:
                label.setToolTip(
                    "可修方向：" + "、".join(orbit.params)
                    + f"；等效位点 {len(orbit.indices)} 个")
            else:
                label.setToolTip(
                    f"坐标由对称性固定；等效位点 {len(orbit.indices)} 个")
            self.site_table.setItem(row, 0, label)
            wyckoff = QTableWidgetItem(orbit.wyckoff)
            wyckoff.setToolTip(f"CIF 占位 {orbit.base_occ:g}")
            self.site_table.setItem(row, 1, wyckoff)
            coord = QTableWidgetItem()
            if orbit.n_free:
                coord.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                coord.setCheckState(Qt.Unchecked)
                coord.setToolTip("精修 " + "、".join(orbit.params))
            else:
                coord.setText("—")
                # QTableWidgetItem 默认带 ItemIsUserCheckable，必须清掉，
                # 否则"特殊位置不可勾"只是看着像
                coord.setFlags(Qt.ItemIsEnabled)
                coord.setToolTip("特殊位置：坐标由对称性固定")
            self.site_table.setItem(row, 2, coord)
            coord_text = QTableWidgetItem()
            self.site_table.setItem(row, 3, coord_text)
            occ = QTableWidgetItem()
            occ.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            occ.setCheckState(Qt.Unchecked)
            occ.setToolTip(
                f"精修 {orbit.label} 的总占位（CIF 初值 {orbit.base_occ:g}）")
            self.site_table.setItem(row, 4, occ)
            occ_text = QTableWidgetItem()
            self.site_table.setItem(row, 5, occ_text)
            self._site_rows[orbit.label] = (orbit, coord, occ)
            self._site_info_items[orbit.label] = (coord_text, occ_text)
        self._update_site_values()

    def _on_lebail_toggled(self, checked):
        """Le Bail 开关：同步置灰/恢复 B、强度多项式与结构参数，并给状态反馈。"""
        self._apply_site_enabled()
        if checked:
            self._set_status(
                "Le Bail 已勾选：温度因子 B 与强度多项式已暂时关闭并置灰，"
                "取消 Le Bail 会恢复原勾选；其他相可在 [其他相（多相）…] "
                "里逐相选结构因子/Le Bail")
        else:
            self._set_status(
                "已取消 Le Bail：温度因子 B / 强度多项式的原勾选已恢复")

    def _apply_site_enabled(self):
        """Le Bail（强度自由）下坐标/占位/B/强度多项式没有意义：置灰。

        B 与强度多项式勾选后会与 Le Bail 冲突（B 简并、多项式无意义）；
        这里勾上 Le Bail 时自动取消勾选并置灰，取消 Le Bail 再恢复原选择，
        避免配方里带着强度多项式时出现「不能同时用」的报错。
        """
        lebail = self.chk_lebail.isChecked()
        if lebail:
            if not self._lebail_latched:
                self._lebail_saved_b = self.chk_b.isChecked()
                self._lebail_saved_poly = self.chk_intensity_poly.isChecked()
                self._lebail_latched = True
            self.chk_b.setChecked(False)
            self.chk_intensity_poly.setChecked(False)
        elif self._lebail_latched:
            self.chk_b.setChecked(bool(self._lebail_saved_b))
            self.chk_intensity_poly.setChecked(
                bool(self._lebail_saved_poly))
            self._lebail_latched = False
        enabled = not lebail
        self.site_table.setEnabled(enabled)
        self.chk_b.setEnabled(enabled)
        self.chk_intensity_poly.setEnabled(enabled)
        suffix = "（Le Bail 模式下不可用）"
        self.chk_b.setToolTip(
            self._chk_b_tip if enabled else self._chk_b_tip + suffix)
        self.chk_intensity_poly.setToolTip(
            self._chk_poly_tip
            if enabled else self._chk_poly_tip + suffix)
        if not enabled:
            self.site_hint.setText(
                "Le Bail（强度自由）下不精修结构参数；取消勾选才能用"
                "坐标/占位（下表保留 CIF 初值）")
        elif self._site_model is not None:
            _result, message = self._site_result_state()
            self.site_hint.setText(
                f"{self._site_model.space_group}：{message}")
        else:
            self.site_hint.setText("切到本页时列出这张 CIF 可精修的位点")

    # ── 精修 ────────────────────────────────────────────────
    def _cell_angle_warning(self, cif_path, tth, y, wavelength) -> str:
        """低对称晶胞的角度可辨识性提示（2026-12-07）。

        单斜/三斜/菱方的角度靠高角反射约束；2θ 范围太短或可辨认峰
        太少时，角度容易和 zero/样品位移/峰宽相关，修出“好看但不可信”
        的值。这里只提示，不阻止拟合。
        """
        try:
            from xrd_toolkit.services.peak_finding import find_peaks_1d
            from xrd_toolkit.simulation import load_structure
            from xrd_toolkit.simulation.cell_refine import (
                crystal_system, peak_budget)
            structure = load_structure(str(cif_path))
            system = crystal_system(structure.lattice)
            if system not in ("monoclinic", "triclinic", "rhombohedral"):
                return ""
            t = np.asarray(tth, dtype=float)
            counts = np.asarray(y, dtype=float)
            good = np.isfinite(t) & np.isfinite(counts)
            t, counts = t[good], counts[good]
            if t.size < 10:
                return ""
            q_max = (4.0 * np.pi * np.sin(np.radians(float(t.max()) / 2.0))
                     / float(wavelength))
            limit = {"monoclinic": 3.5, "triclinic": 4.0,
                     "rhombohedral": 3.0}[system]
            reasons = []
            if q_max < limit:
                reasons.append(f"最高 q≈{q_max:.1f} Å⁻¹，高角反射不足")
            try:
                n_peaks = len(find_peaks_1d(t, counts, max_peaks=500))
            except (TypeError, ValueError):
                n_peaks = None
            need = peak_budget(structure, refine_zero=True)
            if n_peaks is not None and n_peaks < need:
                reasons.append(
                    f"可辨认峰 {n_peaks} 根，少于晶胞精修所需 {need} 根")
            if not reasons:
                return ""
            name = {"monoclinic": "单斜", "triclinic": "三斜",
                    "rhombohedral": "菱方"}[system]
            return (f"{name}晶胞的角度可能不可辨识（" + "；".join(reasons)
                    + "）。如果角度 esd 很大或 Rwp 不合理，建议先关闭"
                    "「晶胞」只做峰形/背景，或先用物相工作台的 "
                    "[峰位精修晶胞] 确认峰位。")
        except Exception:                            # noqa: BLE001
            return ""

    def _free_params(self):
        free = ["zero"]
        if self.chk_displacement.isChecked():
            free.append("sample_displacement")
        if self.chk_instr.isChecked():
            free += ["u", "v", "w", "x", "y"]
        else:
            # 不修整套仪器峰形时，至少放开常数峰宽 W；完全固定峰形请用
            # 标样基线 + 「固定仪器」。否则窄峰/宽峰数据会因初始 W 估计
            # 不准而出现“晶胞对、Rwp 高”（2026-12-07 手测）。
            free.append("w")
        if self.chk_cell.isChecked():
            # 按当前 CIF 的晶系只放开允许的参数（立方 a；六方 a,c；
            # 单斜 a,b,c,β；三斜六参数……）。读 CIF 只在这一下，开销很小；
            # 失败就退回旧口径，让 _fit_worker 的 _cell_free 再裁。
            names = ["a", "b", "c"]
            cif = self.cif_combo.currentData()
            if cif:
                try:
                    from xrd_toolkit.simulation import load_structure
                    from xrd_toolkit.simulation.cell_refine import (
                        crystal_system)
                    from xrd_toolkit.simulation.fit import cell_free_names
                    lat = load_structure(str(cif)).lattice
                    cell0 = (*[float(v) for v in lat.abc],
                             *[float(v) for v in lat.angles])
                    names = list(cell_free_names(
                        crystal_system(lat), cell0))
                except Exception:                     # noqa: BLE001
                    pass
            free += names
        if self.chk_micro.isChecked():
            free += ["size_um", "mustrain"]
        if self.chk_b.isChecked() and not self.chk_lebail.isChecked():
            free.append("b_iso")
        if not self.chk_lebail.isChecked():
            for orbit, coord, occ in self._site_rows.values():
                if coord.checkState() == Qt.Checked:
                    free.append(f"coord_{orbit.param_key}")
                if occ.checkState() == Qt.Checked:
                    free.append(f"occ_{orbit.param_key}")
        return free

    def _tick_fit_timer(self):
        """给忙碌条加“已跑 N 秒”，避免长精修看起来像死机。"""
        if self._task is None:
            self._fit_timer.stop()
            return
        elapsed = max(0, int(time.monotonic() - self._fit_started))
        if self._cancel_event is not None and self._cancel_event.is_set():
            self.fit_progress.setFormat(f"正在停止… {elapsed}s")
            return
        state = getattr(self, "_fit_progress_state", None)
        done, total, names = state.snapshot() if state is not None else (0, 0, ())
        if total > 0:
            done = max(0, min(int(done), int(total)))
            self.fit_progress.setRange(0, int(total))
            self.fit_progress.setValue(done)
            if done >= total:
                label = "完成"
                shown = total
            else:
                label = _stage_label(names)
                shown = min(done + 1, total)
            self.fit_progress.setFormat(f"{label} {shown}/{total} · {elapsed}s")
        else:
            self.fit_progress.setRange(0, 0)
            self.fit_progress.setFormat(f"精修中… {elapsed}s")

    def _cancel_fit(self):
        """停止当前精修：置取消位，残差入口会抛 FitCancelled。"""
        if self._task is None or self._cancel_event is None:
            return
        self._cancel_event.set()
        self.stop_fit_btn.setEnabled(False)
        self.fit_progress.setFormat("正在停止…")
        self._set_status("正在停止精修…（立即丢弃本轮结果）")

    def _start_fit(self):
        if self._task is not None:
            self._set_status("上一轮精修还在跑，请稍候")
            return
        if getattr(self, "_processed_curve", False):
            self._set_status(
                "处理产物不能进精修：请改用原始 1D 或 1D 产物")
            return
        curve = self._curve_data()
        if curve is None:
            self._set_status("先选一条已经算完的 1D 曲线（面板或文件栏产物）")
            return
        cif_path = self.cif_combo.currentData()
        if not cif_path:
            self._set_status("先选一张 CIF 结构")
            return
        tth = np.asarray(curve[0], dtype=float).copy()
        y = np.asarray(curve[1], dtype=float).copy()
        if tth.size != y.size or tth.size < 20:
            self._set_status("这条曲线点太少或长度不一致，无法精修")
            return
        try:
            wavelength = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError):
            self._set_status("当前几何没有波长：在参数栏顶部「几何」里选一条（普通 Cu 靶选 cu_lab_1d）")
            return
        free = self._free_params()
        lebail = self.chk_lebail.isChecked()
        intensity_poly = (2 if (not lebail
                                and self.chk_intensity_poly.isChecked())
                          else 0)
        bg_mode = str(self.bg_combo.currentData() or "none")
        bg_window = (float(self.bg_window.value())
                     if bg_mode in ("auto", "auto_flat") else 0.0)
        fixed = self._fixed_instrument(wavelength)
        if fixed == "mismatch":
            stored = self._instrument["wavelength"]
            self._set_status(
                f"仪器基线来自 λ {stored:.4f} Å，与当前 λ {wavelength:.4f} Å "
                f"不符；请取消「固定仪器」再精修")
            return
        if fixed:
            free = [name for name in free
                    if name not in ("zero", "u", "v", "w", "x", "y")]
        # 参数过多时提前拒绝：数值 Jacobian 的代价近似按参数个数翻倍，
        # 这是 2026-12-02 卡死现场的直接诱因（U/V/W/X/Y + 晶胞 + 微结构
        # + 原子坐标一起放开）。上限留得足够宽，正常精修不会误伤。
        if len(free) > 14:
            self._set_status(
                f"自由参数 {len(free)} 个太多（上限 14）。先固定仪器、"
                f"减少 size/mustrain 或原子坐标，再开始精修")
            return
        if len(free) >= 12 and not fixed:
            _log(self.main,
                 f"精修提示：自由参数 {len(free)} 个较多，数值 Jacobian "
                 f"会明显变慢；可勾选「固定仪器」或减少参数")
        self._last_wavelength = wavelength
        extra_paths = tuple(self._extra_phase_paths)
        extra_lebail = self.chk_extra_lebail.isChecked()
        extra_options = dict(getattr(self, "_extra_options", {}))
        b_iso_override = getattr(self, "_recipe_b_iso", None)
        processed = bool(getattr(self, "_processed_curve", False))
        cell_warning = (self._cell_angle_warning(
            cif_path, tth, y, wavelength)
            if self.chk_cell.isChecked() else "")
        geometry_key = str(
            self.geometry_combo.currentData()
            or getattr(self.main, "config_name", "") or "")
        geometry_label = (str(self.geometry_combo.currentText() or "").strip()
                          or geometry_key)
        meta = {
            "curve_key": self.curve_combo.currentData(),
            "curve_title": self.curve_combo.currentText(),
            "cif": str(cif_path),
            "free": list(free),
            "lebail": bool(lebail),
            "bg_mode": str(self.bg_combo.currentData()),
            "bg_window": float(bg_window),
            "extra_paths": [str(path) for path in extra_paths],
            "extra_lebail": bool(extra_lebail),
            "intensity_poly": int(intensity_poly),
            "fixed": bool(fixed),
            "baseline": str(self._instrument_name or ""),
            "geometry": geometry_key,
            "geometry_label": geometry_label,
            "processed": processed,
            "cell_warning": cell_warning,
            "wavelength": float(wavelength),
        }

        self.run_btn.setEnabled(False)
        self.geometry_combo.setEnabled(False)
        self._fit_progress_state = _FitProgress()
        self.fit_progress.setRange(0, 1)
        self.fit_progress.setValue(0)
        self.fit_progress.setFormat("准备精修… 0s")
        self.fit_progress.setVisible(True)
        self.stop_fit_btn.setEnabled(True)
        self.stop_fit_btn.setVisible(True)
        self._cancel_event = threading.Event()
        self._fit_started = time.monotonic()
        self._fit_timer.start()
        self._set_status("精修中，请稍候…（可点停止）")
        self._update_result_diagnosis(None)
        _log(self.main, f"精修：{Path(cif_path).name} → "
                        f"{self.curve_combo.currentText()}")

        task = None

        cancel_event = self._cancel_event

        def done(payload):
            self.main._tasks.remove(task)
            self._task = None
            self._cancel_event = None
            self._fit_timer.stop()
            self.stop_fit_btn.setVisible(False)
            self.run_btn.setEnabled(True)
            self.geometry_combo.setEnabled(True)
            self.fit_progress.setVisible(False)
            result, note = payload
            self._on_fit_done(result, note, meta)

        def error(message):
            self.main._tasks.remove(task)
            self._task = None
            self._cancel_event = None
            self._fit_timer.stop()
            self.stop_fit_btn.setVisible(False)
            self.run_btn.setEnabled(True)
            self.geometry_combo.setEnabled(True)
            self.fit_progress.setVisible(False)
            if cancel_event is not None and cancel_event.is_set():
                self._set_status("精修已停止；本轮结果已丢弃")
                _log(self.main, "精修已停止（用户取消）")
                return
            self._set_status(f"精修失败：{message}")
            _log(self.main, f"精修失败：{message}")

        task = BackgroundTask(
            _fit_worker, cif_path, tth, y, wavelength, free, lebail,
            bg_window, 300, extra_paths, extra_lebail, fixed, processed,
            cancel_event, intensity_poly, extra_options, b_iso_override,
            bg_mode, self._fit_progress_state,
            on_done=done, on_error=error)
        self._task = task
        self.main._tasks.append(task)
        task.start()

    def _on_fit_done(self, result, note=None, meta=None, record=True):
        self._zoom.clear_view()
        self.result = result
        if meta is not None:
            self._fit_meta = dict(meta)
            self._fit_result_note = str(note or "")
        if record:
            history_note = (str(note or "") if meta is not None
                            else str(self._fit_result_note or ""))
            self._record_history(result, self._fit_meta or {}, history_note)
        self._draw(result)
        self._fill_params(result)
        self._fill_summary(result)
        self._update_site_values()
        report = result.report()
        if note:
            report += "\n\n【数据来源提示】" + str(note)
        cell_warning = str((meta or {}).get("cell_warning") or "")
        if cell_warning:
            report += "\n\n【晶胞提示】" + cell_warning
        self.report_view.setPlainText(report)
        processed = bool((meta or {}).get("processed"))
        self.rwp_label.setText(_quality_line(result, processed))
        self._update_quality_hint(result, processed)
        if cell_warning:
            _log(self.main, "晶胞提示：" + cell_warning)
            if not self.quality_hint.isVisible():
                self.quality_hint.setText(cell_warning)
                theme.tone(self.quality_hint, "warn")
                self.quality_hint.setVisible(True)
        self.save_btn.setEnabled(True)
        self.copy_btn.setEnabled(True)
        # 用户自己选标样（LaB₆/CeO₂/Si 等）；不按文件名猜。
        self.save_instrument_btn.setEnabled(bool(self.cif_combo.currentData()))
        self.tabs.setCurrentIndex(0)
        self._update_result_diagnosis(result)
        suffix = f"；{note}" if note else ""
        self._set_status(
            f"精修完成：{result.n_obs} 点 / {result.n_params} 参数"
            f"（{result.message}）{suffix}")
        _log(self.main, f"精修完成：Rwp {result.rwp:.3f}%"
                        f"（{self.cif_combo.currentText()}）{suffix}")

    def _reset_quality_hint(self):
        theme.style(self.rwp_label, "font-size: 15px; font-weight: 600;")
        theme.tone(self.quality_hint, "danger")
        self.quality_hint.clear()
        self.quality_hint.setVisible(False)

    def _update_quality_hint(self, result, processed):
        """Rwp 偏高时标红并给下一步建议（2026-11-18 用户：处理产物不弹红字）。"""
        try:
            rwp = float(result.rwp)
        except (AttributeError, TypeError, ValueError):
            rwp = float("nan")
        if not (rwp == rwp) or rwp <= _RWP_WARN_PERCENT:
            self._reset_quality_hint()
            return
        theme.tone(self.rwp_label, "danger",
                   extra="font-size: 15px; font-weight: 600;")
        if processed:
            text = ("Rwp 偏高，且这是处理产物：Rwp 只作相对参考。定量或需要"
                    "低 Rwp 时，请改用同一条数据的 1D 产物（原始计数）重新"
                    "精修；必要时补第二相、检查背景。")
        else:
            text = ("Rwp 偏高：检查背景、其他相（如集流体/基片）和晶胞初值"
                    "是否合适。")
        theme.tone(self.quality_hint, "danger")
        self.quality_hint.setText(text)
        self.quality_hint.setVisible(True)

    # ── 画图与结果表 ────────────────────────────────────────
    def _draw_observed(self):
        """拟合前先把选中的观测曲线画出来。"""
        curve = self._curve_data()
        if curve is None:
            self._draw_placeholder()
            return
        try:
            tth = np.asarray(curve[0], dtype=float)
            y = np.asarray(curve[1], dtype=float)
        except (TypeError, ValueError):
            self._draw_placeholder("Selected curve has no usable data")
            return
        # 空曲线/全 NaN 会画出一张"有坐标轴、没有线"的空图（2026-11-18
        # 用户："还是会弹一个空的坐标图"）：直接换成说明文字。
        if tth.size < 2 or y.size != tth.size or not np.isfinite(y).any():
            self._draw_placeholder("Selected curve has no usable data")
            return
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        ax.plot(tth, y, "-", lw=1.25, color=_OBS_COLOR)
        ax.set_title("Observed", fontsize=10.5)
        ax.set_xlabel("2θ (°)")
        ax.set_ylabel("Intensity (counts)")
        polish_axes(ax)
        apply_figure_appearance(self.fig, self._appearance)
        self.fig.subplots_adjust(left=0.145, right=0.98, top=0.92,
                                 bottom=0.14)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def render_now(self):
        """同步画一次（进入工作台前用，2026-11-18：避免首帧空白）。"""
        if getattr(self, "result", None) is not None:
            self._draw(self.result)
        else:
            self._draw_observed()
        self.canvas.draw()

    def _refresh_geometry_combo(self):
        """精修页几何下拉跟随 window.config_name。"""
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
                "换几何会更新波长；旧精修结果按旧 λ 算，需重新精修")

    def _refresh_lambda_label(self):
        """按当前几何刷新 λ 标签（换曲线、重新显示工作台时都走这里）。"""
        self._refresh_geometry_combo()
        try:
            wavelength = _collect_geometry(self.main)["wavelength_m"] * 1e10
            self.lambda_label.setText(f"λ = {wavelength:.4f} Å")
            self._last_wavelength = float(wavelength)
        except (KeyError, TypeError, ValueError):
            self.lambda_label.setText("λ")

    def _clear_fit_result_for_geometry(self):
        """换几何后旧结果按旧 λ 算，清掉结果区，避免拿旧数字继续看。"""
        self._zoom.clear_view()
        self.result = None
        self._fit_meta = {}
        self._fit_result_note = ""
        self.param_table.setRowCount(0)
        self.report_view.clear()
        self.rwp_label.setText("Rwp = —")
        self._reset_quality_hint()
        self._fill_summary(None)
        self.save_btn.setEnabled(False)
        self.copy_btn.setEnabled(False)
        self.save_instrument_btn.setEnabled(False)
        self.tabs.setCurrentIndex(0)
        self._update_result_diagnosis(None)
        self._update_site_values()
        self._draw_observed()

    def _on_geometry_changed(self, _index=0):
        """精修页里直接换几何：同步 λ、基线和旧结果。"""
        key = str(self.geometry_combo.currentData() or "")
        current = str(getattr(self.main, "config_name", "") or "")
        if not key or key == current:
            self._refresh_lambda_label()
            return
        if self._task is not None:
            self._set_status("精修进行中，先停止再切换几何")
            self._refresh_geometry_combo()
            return
        try:
            old_lambda = float(
                _collect_geometry(self.main)["wavelength_m"] * 1e10)
        except (KeyError, TypeError, ValueError):
            old_lambda = None
        set_geometry(self.main, key)
        self._refresh_lambda_label()
        self._sync_fix_instrument()
        self._diag_seq += 1
        if hasattr(self, "diag_label"):
            self.diag_label.setText(
                "几何已换，重新点 [开始评估（只读）]。")
            if hasattr(self, "advice_label"):
                self.advice_label.setText(
                    "重新点 [开始评估（只读）] 后刷新逐项建议。")
        new_lambda = self._last_wavelength
        changed_lambda = (old_lambda is None or new_lambda is None
                          or abs(old_lambda - new_lambda) > 1e-6)
        lam_text = (f"{new_lambda:.4f}" if new_lambda is not None else "—")
        if self.result is not None and changed_lambda:
            self._clear_fit_result_for_geometry()
            self._set_status(
                f"几何切换为 {key}（λ {lam_text} Å）：旧精修结果已清空，"
                "请重新精修；若这条 1D 来自 2D 积分，请先回 1D 页按新几何"
                "重算（精修页不会自动重积分）")
            _log(self.main,
                 f"精修工作台切换几何：{key}（λ {lam_text} Å），"
                 "旧结果已清空")
        else:
            self._set_status(f"几何切换为 {key}（λ {lam_text} Å）")
            _log(self.main,
                 f"精修工作台切换几何：{key}（λ {lam_text} Å）")

    def _sync_fix_instrument(self):
        """几何变了就重新判断基线 λ；不匹配时自动取消勾选，匹配时恢复。"""
        if self._instrument is None or not self.chk_fix_instrument.isEnabled():
            return
        try:
            lam = float(_collect_geometry(self.main)["wavelength_m"] * 1e10)
            stored = float(self._instrument.get("wavelength") or 0.0)
        except (KeyError, TypeError, ValueError):
            return
        if not stored:
            return
        if abs(stored - lam) > 0.02:
            if self.chk_fix_instrument.isChecked():
                self._fix_auto_unchecked = True
                self.chk_fix_instrument.setChecked(False)
        elif self._fix_auto_unchecked:
            self.chk_fix_instrument.setChecked(True)
            self._fix_auto_unchecked = False

    def showEvent(self, event):
        """重新显示时补一次绘制（MDI 隐藏期间 draw_idle 可能被吞）。"""
        super().showEvent(event)
        # 工作台隐藏期间可能已经换了几何/方案：λ 必须重新读，不能停在
        # 上次打开时的值（2026-12-03 用户手测问题）。
        self._refresh_lambda_label()
        self._sync_fix_instrument()
        if getattr(self, "result", None) is not None:
            self._update_result_diagnosis(self.result)
            self._draw(self.result)
        else:
            self._update_result_diagnosis(None)
            self._draw_observed()

    def hideEvent(self, event):
        """退出/隐藏工作台时收起配置弹窗（2026-11-18 问题 2）。"""
        for dialog in (getattr(self, "site_dialog", None),
                       getattr(self, "extra_dialog", None)):
            if dialog is not None:
                dialog.hide()
        super().hideEvent(event)

    def _draw_placeholder(self, detail=None):
        """空状态说明（没有曲线/曲线没有可用数据时）。

        2026-11-18 用户："第一次点精修会弹一个空的坐标图"——把空状态
        写清楚：标题 + 缺什么 + 下一步，不再给一张让人以为出错的空图。
        """
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        ax.set_axis_off()
        ax.text(0.5, 0.58, "Whole-pattern refinement", ha="center",
                va="center", fontsize=15, color="#666666",
                transform=ax.transAxes)
        ax.text(0.5, 0.47, detail or "No 1D curve selected", ha="center",
                va="center", fontsize=11, color="#555555",
                transform=ax.transAxes)
        ax.text(0.5, 0.38,
                "Open a [1D] panel or pick a 1D / processed product in the "
                "curve list, then press [Run fit]",
                ha="center", va="center", fontsize=9, color="#888888",
                transform=ax.transAxes)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def _fill_summary(self, result):
        """摘要页：Rwp/Rp/χ² + 相分数条；None = 清空/占位。"""
        from xrd_toolkit.simulation.plots import draw_weight_bar

        def _flt(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return float("nan")

        if result is None:
            self.summary_headline.setText("精修完成后这里显示摘要")
            self.summary_detail.setText(
                "先选曲线和 CIF，点 [开始精修]；这里会显示 Rwp / Rp / "
                "reduced χ² 和定量相分数。")
            draw_weight_bar(self.weight_fig, [],
                            title="No refinement result")
            apply_figure_appearance(self.weight_fig,
                                    self._weight_appearance)
            self.weight_canvas.draw_idle()
            return
        rwp = _flt(getattr(result, "rwp", None))
        rp = _flt(getattr(result, "rp", None))
        chi2 = _flt(getattr(result, "reduced_chi2", None))
        pieces = [
            f"Rwp {rwp:.2f}%" if np.isfinite(rwp) else "Rwp —",
            f"Rp {rp:.2f}%" if np.isfinite(rp) else "Rp —",
            (f"reduced χ² {chi2:.3g}" if np.isfinite(chi2)
             else "reduced χ² —"),
        ]
        self.summary_headline.setText(" · ".join(pieces))
        mode = ("Le Bail" if (self._fit_meta or {}).get("lebail")
                else "结构精修")
        n_obs = int(getattr(result, "n_obs", 0) or 0)
        n_par = int(getattr(result, "n_params", 0) or 0)
        weights = []
        for weight in (getattr(result, "phase_weights", None) or []):
            pct = _flt(getattr(weight, "weight_percent", None))
            if np.isfinite(pct):
                weights.append(weight)
        detail = f"{mode} · {n_obs} 点 / {n_par} 参数"
        if weights:
            detail += " · " + "；".join(
                f"{weight.label} {float(weight.weight_percent):.1f}%"
                for weight in weights)
            bar_weights = weights
        else:
            # 单相精修没有多相定量表：画一根 100% 条，并写清口径。
            label = str(getattr(result, "phase_label", "") or "main phase")
            bar_weights = [{"label": label, "weight_percent": 100.0}]
            detail += " · 单相（wt% 只对模型里的晶态相）"
        self.summary_detail.setText(detail)
        draw_weight_bar(self.weight_fig, bar_weights)
        apply_figure_appearance(self.weight_fig, self._weight_appearance)
        self.weight_canvas.draw_idle()

    def _reset_zoom(self):
        if self._zoom.reset_view():
            self._set_status("已复原默认视野")

    def _on_plot_control_changed(self, _index=None):
        if self.result is not None:
            self._draw(self.result)

    def _on_scale_changed(self, _index=None):
        mode = self.yscale_combo.currentData() or "linear"
        if mode == "log":
            self._appearance["ylog"] = True
        else:
            self._appearance.pop("ylog", None)
        if self.result is not None:
            self._draw(self.result)

    def _on_zoom_changed(self, index):
        data = self.zoom_combo.currentData()
        if data == "custom":
            zoom = self._ask_zoom_range()
            if zoom is None:
                self.zoom_combo.blockSignals(True)
                self.zoom_combo.setCurrentIndex(self._last_zoom_index)
                self.zoom_combo.blockSignals(False)
                return
            self._zoom_range = zoom
        else:
            self._last_zoom_index = index
        if self.result is not None:
            self._draw(self.result)

    def _ask_zoom_range(self):
        xlo, xhi = 0.0, 180.0
        if self.result is not None:
            tth = np.asarray(self.result.tth, dtype=float)
            if tth.size:
                xlo, xhi = float(tth.min()), float(tth.max())
        if self._zoom_range:
            lo0, hi0 = self._zoom_range
        else:
            span = max(xhi - xlo, 1e-6)
            lo0, hi0 = xlo + 0.35 * span, xlo + 0.55 * span
        dialog = QDialog(self)
        dialog_style.prepare_dialog(dialog, title="局部放大范围", modal=True,
                                    min_width=280)
        lay = QVBoxLayout(dialog)
        row_lo = QHBoxLayout()
        row_lo.addWidget(QLabel("2θ 下限 (°)"))
        spin_lo = QDoubleSpinBox()
        spin_lo.setRange(min(0.0, xlo), max(180.0, xhi))
        spin_lo.setDecimals(3)
        spin_lo.setSingleStep(0.1)
        spin_lo.setValue(min(max(lo0, xlo), xhi))
        row_lo.addWidget(spin_lo, 1)
        row_hi = QHBoxLayout()
        row_hi.addWidget(QLabel("2θ 上限 (°)"))
        spin_hi = QDoubleSpinBox()
        spin_hi.setRange(min(0.0, xlo), max(180.0, xhi))
        spin_hi.setDecimals(3)
        spin_hi.setSingleStep(0.1)
        spin_hi.setValue(min(max(hi0, xlo), xhi))
        row_hi.addWidget(spin_hi, 1)
        lay.addLayout(row_lo)
        lay.addLayout(row_hi)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        lay.addWidget(buttons)
        dialog_style.style_button_box(buttons, accept_text="确定",
                                      cancel_text="取消")
        if dialog.exec() != QDialog.Accepted:
            return None
        lo, hi = spin_lo.value(), spin_hi.value()
        return (lo, hi) if hi > lo else None

    def _zoom_for(self, result):
        mode = self.zoom_combo.currentData()
        tth = np.asarray(result.tth, dtype=float)
        if tth.size == 0:
            return None
        lo, hi = float(tth.min()), float(tth.max())
        if mode == "low":
            return (lo, lo + 0.20 * (hi - lo))
        if mode == "peak":
            y = np.asarray(result.y_obs, dtype=float)
            background = getattr(result, "background", None)
            if background is not None and len(background) == len(y):
                y = y - np.asarray(background, dtype=float)
            if not np.any(np.isfinite(y)):
                return None
            center = float(tth[int(np.nanargmax(y))])
            half = max(1e-6, 0.04 * (hi - lo))
            return (max(lo, center - half), min(hi, center + half))
        if mode == "custom" and self._zoom_range:
            a, b = self._zoom_range
            a = min(max(float(a), lo), hi)
            b = min(max(float(b), lo), hi)
            if b > a:
                return (a, b)
        return None

    @staticmethod
    def _fit_hkl_text(hkl) -> str:
        try:
            vals = [int(round(float(v))) for v in list(hkl)[:3]]
        except Exception:                          # noqa: BLE001
            return ""
        if len(vals) < 3:
            return ""
        if any(v < 0 for v in vals) or any(abs(v) > 9 for v in vals):
            return "(" + " ".join(str(v) for v in vals) + ")"
        return "(" + "".join(str(v) for v in vals) + ")"

    def _apply_fit_style(self, result):
        """把画图工作台「精修图外观」套到主图/差值/布拉格刻度与 hkl 标注。"""
        try:
            style = (self._appearance or {}).get("figure_style") or {}
            cfg = style.get("fit") if isinstance(style.get("fit"), dict) \
                else {}
            fig = self.fig
            axes = list(getattr(fig, "axes", ()) or ())
            if not axes:
                return

            def _col(key, default):
                v = cfg.get(key)
                return str(v) if v else str(default)

            def _flt(key, default, lo=None, hi=None):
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

            main = axes[0]
            for ln in main.get_lines():
                lab = str(ln.get_label() or "")
                if lab == "Observed":
                    ln.set_color(_col("obs_color", "#1f2933"))
                    ln.set_alpha(_flt("obs_alpha", 0.78, 0.1, 1.0))
                    ln.set_markersize(_flt("obs_ms", 2.6, 0.5, 8.0))
                    try:
                        ln.set_markeredgewidth(0.0)
                    except Exception:              # noqa: BLE001
                        pass
                elif lab == "Calculated":
                    ln.set_color(_col("calc_color", "#1f5fa8"))
                    ln.set_linewidth(_flt("calc_lw", 1.45, 0.3, 6.0))
                elif lab == "Background":
                    ln.set_color(_col("bg_color", "#2a9d8f"))
                    ln.set_linewidth(_flt("bg_lw", 1.0, 0.2, 6.0))
            if len(axes) >= 2:
                axr = axes[1]
                lines = axr.get_lines()
                if len(lines) >= 2:
                    residual = lines[1]
                    residual.set_color(_col("diff_color", "#4c6c9a"))
                    residual.set_linewidth(_flt("diff_lw", 1.0, 0.2, 6.0))
            # 两端范围虚线（参考标准精修图；默认开，可关）
            if bool(cfg.get("range_guides", True)):
                try:
                    for ln in list(main.get_lines()):
                        if str(ln.get_gid() or "") == "fit_range_guide":
                            ln.remove()
                except Exception:              # noqa: BLE001
                    pass
                try:
                    tth_arr = np.asarray(result.tth, dtype=float)
                    good = tth_arr[np.isfinite(tth_arr)]
                    if good.size:
                        xlo, xhi = float(good.min()), float(good.max())
                        main.axvline(xlo, color="#2e7d5b", ls="--",
                                     lw=0.7, alpha=0.55, zorder=1,
                                     gid="fit_range_guide")
                        main.axvline(xhi, color="#8c2f2f", ls="--",
                                     lw=0.7, alpha=0.55, zorder=1,
                                     gid="fit_range_guide")
                except Exception:              # noqa: BLE001
                    pass
            bragg_lw = _flt("bragg_lw", 1.0, 0.2, 6.0)
            if len(axes) >= 3:
                axb = axes[2]
                for coll in axb.collections:
                    try:
                        coll.set_linewidth(bragg_lw)
                    except Exception:              # noqa: BLE001
                        pass
                show_hkl = bool(cfg.get("show_hkl", False))
                if show_hkl:
                    rows = []
                    if (getattr(result, "peak_tth", None) is not None
                            and len(result.peak_tth)):
                        hkl_main = getattr(result, "peak_hkl", None)
                        rows.append((
                            np.asarray(result.peak_tth, dtype=float),
                            (np.asarray(hkl_main) if hkl_main is not None
                             else None),
                            "#1f5fa8"))
                    palette = ("#e08a1e", "#2a9d8f", "#8e5aa8")
                    extra_hkl = getattr(result, "extra_peak_hkl", None) or {}
                    for i, (label, pos) in enumerate(
                            (getattr(result, "extra_peak_tth", None)
                             or {}).items()):
                        harr = extra_hkl.get(label)
                        rows.append((
                            np.asarray(pos, dtype=float),
                            (np.asarray(harr) if harr is not None else None),
                            palette[i % len(palette)]))
                    n = len(rows)
                    if n:
                        axb.set_ylim(0.0, float(n) + 0.62)
                        try:
                            xlo, xhi = main.get_xlim()
                        except Exception:          # noqa: BLE001
                            xlo, xhi = 0.0, 1.0
                        gap = max(0.12, 0.012 * abs(float(xhi) - float(xlo)))
                        hfont = _flt("hkl_font", 6.0, 4.0, 14.0)
                        # 主相强度（若可用）用来挑强峰标注，避免满图挤满 hkl
                        main_int = None
                        try:
                            cand_i = getattr(result, "peak_intensities", None)
                            if cand_i is None or len(cand_i) != len(rows[0][0]):
                                cand_i = getattr(result, "peak_table_intensities",
                                                 None)
                            if cand_i is not None and len(cand_i) == len(rows[0][0]):
                                main_int = np.asarray(cand_i, dtype=float)
                        except Exception:          # noqa: BLE001
                            main_int = None
                        for i, (tarr, harr, color) in enumerate(rows):
                            if harr is None or len(harr) != len(tarr):
                                continue
                            cands = []
                            inten = main_int if i == 0 else None
                            for j in range(len(tarr)):
                                try:
                                    xv = float(tarr[j])
                                except (TypeError, ValueError):
                                    continue
                                if not np.isfinite(xv):
                                    continue
                                if xv < xlo - 1e-9 or xv > xhi + 1e-9:
                                    continue
                                lab = RefineWorkbench._fit_hkl_text(harr[j])
                                if not lab:
                                    continue
                                try:
                                    sv = (float(inten[j]) if inten is not None
                                          and np.isfinite(inten[j]) else 1.0)
                                except Exception:  # noqa: BLE001
                                    sv = 1.0
                                cands.append((xv, lab, sv))
                            # 按强度从大到小挑，且保证最小间距，最多 16 条
                            chosen = []
                            for xv, lab, sv in sorted(cands,
                                                      key=lambda c: -c[2]):
                                if any(abs(xv - cx) < gap
                                       for cx, _l in chosen):
                                    continue
                                chosen.append((xv, lab))
                                if len(chosen) >= 16:
                                    break
                            for xv, lab in sorted(chosen,
                                                  key=lambda c: c[0]):
                                axb.text(xv, float(n - 1 - i) + 0.72, lab,
                                         rotation=90, fontsize=hfont,
                                         color=color, ha="center",
                                         va="bottom", clip_on=True, zorder=5)
            # 统一样式里的字体也同步到差值/布拉格轴，保证整张图一致
            family = str(style.get("font_family") or "")
            try:
                tick_size = float(style.get("tick_size") or 0.0)
                label_size = float(style.get("label_size") or 0.0)
            except (TypeError, ValueError):
                tick_size = label_size = 0.0
            for ax_other in axes[1:]:
                if family:
                    for lab in (ax_other.xaxis.label, ax_other.yaxis.label):
                        try:
                            lab.set_fontfamily(family)
                        except Exception:      # noqa: BLE001
                            pass
                    for tick in (ax_other.get_xticklabels()
                                 + ax_other.get_yticklabels()):
                        try:
                            tick.set_fontfamily(family)
                        except Exception:      # noqa: BLE001
                            pass
                if tick_size > 0:
                    try:
                        ax_other.tick_params(labelsize=max(5.0,
                                                           tick_size * 0.9))
                    except Exception:          # noqa: BLE001
                        pass
                if label_size > 0:
                    try:
                        ax_other.xaxis.label.set_fontsize(label_size)
                        ax_other.yaxis.label.set_fontsize(label_size)
                    except Exception:          # noqa: BLE001
                        pass
        except Exception:                          # noqa: BLE001
            pass

    def _draw(self, result):
        """论文式拟合图：观测/计算/背景 + obs−calc + 布拉格刻度。

        2026-11-17 用户："三大工作台的图默认全用英文，论文标准"——直接
        复用 `simulation.plots.draw_fit`（命令行 `plot_fit` 与原位单帧
        用的同一套布局与英文标注），精修工作台不再维护一份中文重画。
        """
        from xrd_toolkit.simulation.plots import draw_fit
        title = getattr(result, "phase_label", "") or "Whole-pattern fit"
        zoom = self._zoom_for(result)
        resid_scale = float(self.resid_combo.currentData() or 1.0)
        yscale = self.yscale_combo.currentData() or "linear"
        draw_fit(self.fig, result, title, bragg="auto", zoom=zoom,
                 resid_scale=resid_scale, yscale=yscale)
        # 工作台画布比导出的 11.5×7.6 小：把行距加大，别让 Difference
        # 的 y 标签/刻度压到布拉格行（2026-11-17 用户反馈）。
        apply_figure_appearance(self.fig, self._appearance)
        self._apply_fit_style(result)
        # 强度坐标以下拉框为准（图外观里的 Y 轴对数会同步这个下拉）。
        ax = self.fig.axes[0] if self.fig.axes else None
        if ax is not None:
            if yscale in ("sqrt", "log"):
                low = ax.get_ylim()[0]
                ax.set_ylim(bottom=(max(0.0, low) if yscale == "sqrt"
                                    else max(1e-6, low)))
            if yscale == "sqrt":
                ax.set_yscale("function", functions=(np.sqrt, np.square))
            elif yscale == "log":
                ax.set_yscale("log")
            else:
                ax.set_yscale("linear")
        self.fig.subplots_adjust(left=0.14, right=0.98, top=0.865,
                                 bottom=0.135, hspace=0.22)
        self._zoom.after_redraw()
        self.canvas.draw_idle()

    def render_copy_for_workbench(self, style):
        """在独立 Figure 上重画一份当前精修图（供画图工作台副本用）。"""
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

            def _draw_observed(self, *a, **k):
                return type(self._src)._draw_observed(self, *a, **k)

            def _apply_fit_style(self, *a, **k):
                return type(self._src)._apply_fit_style(self, *a, **k)

        fig = Figure(figsize=tuple(self.fig.get_size_inches()),
                     dpi=float(getattr(self.fig, "dpi", 100.0) or 100.0))
        FigureCanvasAgg(fig)
        opts = dict(self._appearance or {})
        fit_cfg = (style or {}).get("fit") if isinstance(style, dict) else None
        opts["figure_style"] = {"fit": _deepcopy(fit_cfg or {})}
        proxy = _RenderProxy(self, fig, opts)
        if getattr(self, "result", None) is not None:
            proxy._draw(self.result)
        else:
            proxy._draw_observed()
        # _draw 先套通用外观（会记下默认曲线属性），再套精修专用颜色/线宽；
        # 画图工作台之后还会再套一次通用样式，这里把"基线"刷成专用样式
        # 后的值，否则 Calculated 等线会被旧基线打回默认线宽/颜色。
        for ax in fig.axes:
            for ln in ax.lines:
                if not hasattr(ln, "_xrd_base_lw"):
                    continue
                try:
                    ln._xrd_base_lw = ln.get_linewidth()
                    ln._xrd_base_ls = ln.get_linestyle()
                    ln._xrd_base_marker = ln.get_marker()
                    ln._xrd_base_color = ln.get_color()
                    ln._xrd_base_text = str(ln.get_label() or "")
                except Exception:                  # noqa: BLE001
                    pass
        return fig

    def _edit_appearance(self):
        """[画图工作台…]：跳到画图工作台编辑这张精修图的外观。"""
        from xrd_toolkit.gui.plot_workbench import open_external_figure

        def _apply(opts):
            self._appearance = dict(opts or {})
            mode = "log" if opts.get("ylog") else "linear"
            index = self.yscale_combo.findData(mode)
            self.yscale_combo.blockSignals(True)
            self.yscale_combo.setCurrentIndex(max(0, index))
            self.yscale_combo.blockSignals(False)
            if self.result is not None:
                self._draw(self.result)
            else:
                self._draw_observed()
            self._set_status("图外观已应用（导出也用这套外观）")

        open_external_figure(
            self.main, "external:refine", "精修图",
            lambda: self.fig, lambda: dict(self._appearance), _apply,
            view_label="精修工作台图",
            render_copy=lambda style: self.render_copy_for_workbench(style))

    def _fill_params(self, result):
        skip = {"scale", "size_mix", "strain_mix"}
        rows = []
        for name, value in result.params.items():
            if name in skip or name.startswith("intensity_a"):
                continue
            rows.append((name, value))
        for row in (getattr(result, "phase_weights", None) or []):
            if np.isfinite(row.weight_percent):
                rows.append((f"wt% {row.label}", row.weight_percent))
        table = self.param_table
        table.setRowCount(len(rows))
        for i, (name, value) in enumerate(rows):
            init = result.initial.get(name)
            esd = result.stderr.get(name)
            for col, text in enumerate(
                    (name, _fmt(init), _fmt(value), _fmt(esd))):
                item = QTableWidgetItem(text)
                if col:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if name.startswith("wt%"):
                    item.setToolTip(
                        "定量相分数：只对拟合模型里的晶态相；"
                        "非晶/未知相不参与分母")
                if col == 3:
                    item.setToolTip("参数 esd（拟合标准误）")
                    try:
                        rel = (abs(float(esd) / float(value))
                               if value else float("inf"))
                    except (TypeError, ValueError, ZeroDivisionError):
                        rel = float("nan")
                    if np.isfinite(rel) and rel > 0.10:
                        theme.tone_item(
                            item, "danger" if rel > 0.25 else "warn")
                        item.setToolTip(
                            f"相对 esd {rel * 100:.0f}%：该参数约束较弱，"
                            "结合拟合图和诊断判断")
                table.setItem(i, col, item)

    def _param_tsv(self, selected_only=False):
        """参数表的 TSV：表头 + 行（右键菜单与测试共用）。"""
        model = self.param_table.selectionModel()
        rows = (sorted({i.row() for i in model.selectedRows()})
                if selected_only and model is not None
                else list(range(self.param_table.rowCount())))
        lines = ["参数\t初值\t拟合值\tesd"]
        for row in rows:
            values = []
            for col in range(self.param_table.columnCount()):
                item = self.param_table.item(row, col)
                values.append(item.text() if item is not None else "")
            lines.append("\t".join(values))
        return "\n".join(lines)

    def _copy_params(self, selected_only=False):
        text = self._param_tsv(selected_only)
        n = max(0, len(text.splitlines()) - 1)
        if n == 0:
            self._set_status("参数表没有可复制的行")
            return 0
        QApplication.clipboard().setText(text)
        _log(self.main, f"已复制参数表 {n} 行")
        return n

    def _param_menu(self, pos):
        menu = QMenu(self.param_table)
        act_sel = menu.addAction("复制选中行")
        act_all = menu.addAction("复制全部")
        chosen = menu.exec(self.param_table.viewport().mapToGlobal(pos))
        if chosen is act_sel:
            self._copy_params(True)
        elif chosen is act_all:
            self._copy_params(False)

    def _save_figure(self):
        if self.result is None:
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        saved = save_figure_with_options(
            self.main, self.fig, f"refine_{stamp}", title="保存精修图",
            on_edit=self._edit_appearance)
        if saved is not None:
            self._set_status(f"已保存 {saved.name}")

    def _copy_report(self):
        if self.result is None:
            return
        QApplication.clipboard().setText(self.report_view.toPlainText())
        self._set_status("报告已复制到剪贴板")

    # ── 历次精修记录与对比 ──────────────────────────────────
    def _record_history(self, result, meta, note=""):
        """每次精修完成追加一条轻量快照（最多 10 条）；失败不影响主流程。"""
        try:
            entry = make_history_entry(result, meta, note)
        except Exception as err:                       # noqa: BLE001
            _log(self.main, f"历次记录保存失败：{user_error_text(err)}")
            return None
        append_history(self._history, entry, HISTORY_LIMIT)
        btn = getattr(self, "history_btn", None)
        if btn is not None:
            btn.setEnabled(bool(self._history))
        return entry

    def _restore_history(self, entries):
        self._history = normalize_history(entries)
        btn = getattr(self, "history_btn", None)
        if btn is not None:
            btn.setEnabled(bool(self._history))

    def _make_history_dialog(self):
        return HistoryDialog(self._history, parent=self)

    def _show_history_dialog(self):
        dialog = self._make_history_dialog()
        dialog.exec()

    def _set_status(self, text):
        self.status.setText(text)
