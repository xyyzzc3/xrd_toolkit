"""结构参数弹窗里的 3D 结构预览（2026-12-20）。

独立组件，便于以后挂到精修工作台标签/面板：
  * 纯数据函数 `build_structure_scene(model, params=None)`：把 SiteModel +
    精修参数（可选）转成原子/晶胞/键/范围，不依赖 Qt；
  * `Structure3DView(QWidget)`：matplotlib mplot3d 画布 + 旋转/缩放/重置，
    白底（与现有图表规范一致），不引入新的第三方依赖。

显示约定：
  * 原子颜色按元素（通用 CPK 风格表 + 未见元素确定性哈希色）；
  * 初值/精修后坐标用最小镜像位移展开（避免 0/1 周期边界跳变）；
  * 占位用透明度表示（实际占位越低越透明）；
  * 「对比初值」= 初值空心虚影 + 初值→精修后的位移箭头；
  * 只画主相单胞；Biso / 多相 / 超胞留待后续。
"""
from __future__ import annotations

import colorsys
import zlib

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from mpl_toolkits.mplot3d.art3d import Line3DCollection
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget)

from xrd_toolkit.gui import theme

# 通用 CPK 风格元素配色；不含任何材料假设，未见元素走稳定哈希色。
_ELEMENT_COLORS = {
    "H": "#E6E6E6", "He": "#D9FFFF", "Li": "#CC80FF", "Be": "#C2FF00",
    "B": "#FFB5B5", "C": "#404040", "N": "#3050F8", "O": "#FF0D0D",
    "F": "#90E050", "Ne": "#B3E3F5", "Na": "#AB5CF2", "Mg": "#8AFF00",
    "Al": "#BFA6A6", "Si": "#F0C8A0", "P": "#FF8000", "S": "#FFD123",
    "Cl": "#1FF01F", "Ar": "#80D1E3", "K": "#8F40D4", "Ca": "#3DFF00",
    "Sc": "#E6E6E6", "Ti": "#BFC2C7", "V": "#A6A6AB", "Cr": "#8A99C7",
    "Mn": "#9C7AC7", "Fe": "#E06633", "Co": "#F090A0", "Ni": "#50D050",
    "Cu": "#C88033", "Zn": "#7D80B0", "Ga": "#C28F8F", "Ge": "#668F8F",
    "As": "#BD80E3", "Se": "#FFA100", "Br": "#A62929", "Kr": "#5CB8D1",
    "Rb": "#702EB0", "Sr": "#00FF00", "Y": "#94FFFF", "Zr": "#94E0E0",
    "Nb": "#73C2C9", "Mo": "#54B5B5", "Tc": "#3B9E9E", "Ru": "#248F8F",
    "Rh": "#0A7D8C", "Pd": "#006985", "Ag": "#C0C0C0", "Cd": "#FFD98F",
    "In": "#A67573", "Sn": "#668080", "Sb": "#9E63B5", "Te": "#D47A00",
    "I": "#940094", "Xe": "#429EB0", "Cs": "#57178F", "Ba": "#00C900",
    "La": "#70D4FF", "Ce": "#FFFFC7", "Pr": "#D9FFC7", "Nd": "#C7FFC7",
    "W": "#2194D6", "Pt": "#D0D0E0", "Au": "#FFD123", "Hg": "#B8B8D0",
    "Pb": "#575961", "Bi": "#9E4FB5", "U": "#008FFF",
}

_RADIUS_CACHE: dict = {}


def element_color(symbol) -> str:
    """元素符号 → 稳定十六进制颜色（通用，不绑定具体材料）。"""
    text = str(symbol or "X").strip()
    if not text:
        return "#888888"
    key = text[:1].upper() + text[1:].lower()
    if key in _ELEMENT_COLORS:
        return _ELEMENT_COLORS[key]
    if text in _ELEMENT_COLORS:
        return _ELEMENT_COLORS[text]
    # 未见元素：按符号 CRC32 稳定映射到色相，深色饱和适中、白底可辨。
    hue = (zlib.crc32(key.encode("utf-8")) % 360) / 360.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.55, 0.72)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def element_radius(symbol) -> float:
    """元素原子半径（Å），用于球大小和成键阈值；pymatgen 查不到时给 0.8。"""
    text = str(symbol or "").strip()
    if not text:
        return 0.8
    key = text[:1].upper() + text[1:].lower()
    if key in _RADIUS_CACHE:
        return _RADIUS_CACHE[key]
    radius = 0.8
    try:
        from pymatgen.core import Element
        raw = getattr(Element(key), "atomic_radius", None)
        if raw is not None and np.isfinite(float(raw)) and float(raw) > 0:
            radius = float(raw)
    except Exception:                                  # noqa: BLE001
        pass
    _RADIUS_CACHE[key] = radius
    return radius


def cell_edges(lattice_matrix) -> list:
    """晶胞 12 条棱（分数 8 个顶点 → 笛卡尔坐标线段）。"""
    mat = np.asarray(lattice_matrix, dtype=float)
    corners = np.array([[i, j, k] for i in (0, 1)
                        for j in (0, 1) for k in (0, 1)], dtype=float)
    cart = corners @ mat
    edges = []
    for i in range(8):
        for bit in (1, 2, 4):
            j = i ^ bit
            if j > i:
                edges.append((cart[i].copy(), cart[j].copy()))
    return edges


def _compute_bonds(fracs, lattice_matrix, elements, radii,
                   *, factor=1.22, max_atoms=400, max_bonds=1500):
    """单胞内直接距离判键（共价半径和 × factor）；大晶胞跳过以防卡。"""
    n = len(fracs)
    if n < 2 or n > int(max_atoms):
        return []
    cart = np.asarray(fracs, dtype=float) @ np.asarray(lattice_matrix,
                                                       dtype=float)
    diff = cart[:, None, :] - cart[None, :, :]
    dist = np.sqrt(np.sum(diff * diff, axis=-1))
    r = np.asarray(radii, dtype=float)
    cutoff = (r[:, None] + r[None, :]) * float(factor)
    mask = (dist > 0.15) & (dist <= cutoff)
    # 只取上三角
    ii, jj = np.triu_indices(n, k=1)
    keep = mask[ii, jj]
    pairs = list(zip(ii[keep].tolist(), jj[keep].tolist()))
    if len(pairs) > int(max_bonds):
        pairs = pairs[:int(max_bonds)]
    return pairs


def build_structure_scene(model, params=None) -> dict | None:
    """SiteModel + 可选精修参数 → 3D 场景数据（纯函数，可单测）。

    params 为 None 时只显示 CIF 初值；给定 result.params 时用模型计算
    精修后坐标/占位，并把精修后坐标按最小镜像位移展开到初值附近，
    避免跨 0/1 边界时画出一整条贯穿晶胞的错误位移。
    """
    structure = getattr(model, "structure", None)
    if structure is None:
        return None
    n_sites = len(structure)
    initial = np.asarray([site.frac_coords for site in structure],
                         dtype=float).reshape(n_sites, 3)
    base_occ = np.asarray(
        [float(sum(site.species.values())) for site in structure],
        dtype=float)
    final = initial.copy()
    final_occ = base_occ.copy()
    if params:
        values = {}
        for orbit in model.orbits.values():
            for name in orbit.params:
                if name in params:
                    values[name] = params[name]
            if orbit.occ_param in params:
                values[orbit.occ_param] = params[orbit.occ_param]
        if values:
            try:
                final = np.asarray(model.positions(values), dtype=float)
            except Exception:                          # noqa: BLE001
                final = initial.copy()
            try:
                scale = np.asarray(model.occupancy_scale(values), dtype=float)
                final_occ = base_occ * scale
            except Exception:                          # noqa: BLE001
                final_occ = base_occ.copy()
    # 最小镜像位移把精修后坐标展开到初值附近（只用于显示）
    delta = ((final - initial + 0.5) % 1.0) - 0.5
    final_display = initial + delta
    lattice = np.asarray(structure.lattice.matrix, dtype=float)
    atoms = []
    for i, site in enumerate(structure):
        species = {sp.symbol: float(occ) for sp, occ in site.species.items()}
        if species:
            element = max(species.items(), key=lambda kv: (kv[1], kv[0]))[0]
        else:
            element = "X"
        disp_cart = (final_display[i] - initial[i]) @ lattice
        moved = bool(np.linalg.norm(disp_cart) > 1e-4)
        atoms.append({
            "element": element,
            "color": element_color(element),
            "radius": element_radius(element),
            "initial_frac": tuple(float(v) for v in initial[i]),
            "final_frac": tuple(float(v) for v in final_display[i]),
            "initial_occ": float(base_occ[i]),
            "final_occ": float(max(0.0, final_occ[i])),
            "moved": moved,
            "disp_cart": tuple(float(v) for v in disp_cart),
        })
    elements = [atom["element"] for atom in atoms]
    radii = [atom["radius"] for atom in atoms]
    bonds = _compute_bonds(final_display, lattice, elements, radii)
    edges = cell_edges(lattice)
    corners = []
    for edge in edges:
        corners.append(edge[0])
        corners.append(edge[1])
    coord_candidates = []
    if corners:
        coord_candidates.append(np.asarray(corners, dtype=float))
    if atoms:
        coord_candidates.append(np.asarray(
            [atom["final_frac"] for atom in atoms], dtype=float) @ lattice)
        coord_candidates.append(np.asarray(
            [atom["initial_frac"] for atom in atoms], dtype=float) @ lattice)
    if coord_candidates:
        all_pts = np.vstack(coord_candidates)
        lo = np.min(all_pts, axis=0)
        hi = np.max(all_pts, axis=0)
    else:
        lo = np.zeros(3)
        hi = np.ones(3)
    return {
        "lattice": lattice,
        "atoms": atoms,
        "bonds": bonds,
        "cell_edges": edges,
        "bounds": (lo, hi),
        "elements": sorted(set(elements)),
        "has_moved": any(atom["moved"] for atom in atoms),
    }


class Structure3DView(QWidget):
    """可嵌入的 3D 结构视图（白底 mplot3d + 旋转/缩放/重置）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = None
        self._zoom = 1.0
        self._elev = 20.0
        self._azim = -55.0
        self._drag = None
        self._view_ready = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.chk_compare = QCheckBox("对比初值（虚影+位移）")
        self.chk_compare.setChecked(True)
        self.chk_compare.setToolTip(
            "精修后画实心原子；有坐标变化的位点额外画初值空心虚影和"
            "初值→精修后的位移箭头")
        self.chk_compare.toggled.connect(self.refresh)
        controls.addWidget(self.chk_compare)
        self.chk_bonds = QCheckBox("显示键")
        self.chk_bonds.setChecked(True)
        self.chk_bonds.setToolTip(
            "按共价半径阈值画单胞内键；原子很多时自动省略以防卡顿")
        self.chk_bonds.toggled.connect(self.refresh)
        controls.addWidget(self.chk_bonds)
        self.chk_cell = QCheckBox("显示单胞")
        self.chk_cell.setChecked(True)
        self.chk_cell.setToolTip("显示晶胞线框与 a / b / c 晶轴")
        self.chk_cell.toggled.connect(self.refresh)
        controls.addWidget(self.chk_cell)
        self.reset_btn = QPushButton("重置视角")
        self.reset_btn.setToolTip("恢复默认视角和缩放（也可拖动旋转、滚轮缩放）")
        self.reset_btn.clicked.connect(self.reset_view)
        controls.addWidget(self.reset_btn)
        hint = QLabel("拖动旋转 · 滚轮缩放")
        theme.hint(hint)
        controls.addWidget(hint)
        controls.addStretch(1)
        lay.addLayout(controls)
        self.legend_label = QLabel("")
        self.legend_label.setWordWrap(True)
        self.legend_label.setTextFormat(Qt.RichText)
        theme.hint(self.legend_label)
        lay.addWidget(self.legend_label)
        self.fig = Figure(figsize=(6.0, 3.0), dpi=100)
        self.fig.patch.set_facecolor("white")
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setMinimumHeight(220)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.canvas, 1)
        self.ax = self.fig.add_axes([0.0, 0.0, 1.0, 1.0], projection="3d")
        self._setup_axes()
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self.refresh()

    def _setup_axes(self):
        ax = self.ax
        ax.set_facecolor("white")
        try:
            ax.disable_mouse_rotation()
        except Exception:                              # noqa: BLE001
            pass
        try:
            ax.set_proj_type("ortho")
        except Exception:                              # noqa: BLE001
            pass
        ax.set_axis_off()

    def set_scene(self, scene, *, reset_view=False):
        """设置场景（None 清空）；同一结构的结果刷新默认保留当前视角。"""
        if scene is None:
            self.scene = None
            self._view_ready = False
            self.legend_label.clear()
            self.refresh()
            return
        self.scene = scene
        if reset_view or not self._view_ready:
            self._elev = 20.0
            self._azim = -55.0
            self._zoom = 1.0
            self._view_ready = True
        self.legend_label.setText(self._legend_html(scene))
        self.refresh()

    def _legend_html(self, scene) -> str:
        seen = []
        for atom in scene.get("atoms") or []:
            el = atom.get("element", "")
            if el and el not in seen:
                seen.append(el)
        parts = []
        for el in seen:
            color = element_color(el)
            parts.append(
                f"<span style=\"color:{color};\">●</span> {el}")
        return "元素：" + "　".join(parts) if parts else ""

    def _apply_limits(self):
        scene = self.scene
        if scene is None:
            return
        lo, hi = scene.get("bounds", (np.zeros(3), np.ones(3)))
        lo = np.asarray(lo, dtype=float)
        hi = np.asarray(hi, dtype=float)
        center = 0.5 * (lo + hi)
        span = np.maximum(hi - lo, 0.5)
        half = span * 0.52 * self._zoom
        self.ax.set_xlim(center[0] - half[0], center[0] + half[0])
        self.ax.set_ylim(center[1] - half[1], center[1] + half[1])
        self.ax.set_zlim(center[2] - half[2], center[2] + half[2])
        max_span = float(np.max(span))
        aspect = [max(float(v) / max_span, 0.05) for v in span]
        try:
            self.ax.set_box_aspect(aspect)
        except Exception:                              # noqa: BLE001
            pass

    def refresh(self, *_args):
        """按当前场景和开关重画（只读显示，不改任何精修数据）。"""
        ax = self.ax
        ax.clear()
        self._setup_axes()
        scene = self.scene
        if scene is None or not (scene.get("atoms") or []):
            ax.set_axis_off()
            ax.text2D(0.5, 0.5, "No structure", ha="center", va="center",
                      color="#888888", fontsize=11, transform=ax.transAxes)
            self.canvas.draw_idle()
            return
        lattice = np.asarray(scene["lattice"], dtype=float)
        atoms = scene["atoms"]
        fracs = np.asarray([atom["final_frac"] for atom in atoms],
                           dtype=float)
        cart = fracs @ lattice
        colors = [atom.get("color", "#888888") for atom in atoms]
        radii = np.asarray([atom.get("radius", 0.8) for atom in atoms])
        # 占位越低越透明（0.15–1.0）
        occ = np.asarray([atom.get("final_occ", 1.0) for atom in atoms])
        rgba = []
        for color, value in zip(colors, occ):
            alpha = 0.15 + 0.85 * float(np.clip(value, 0.0, 1.0))
            rgba.append(to_rgba(color, alpha))
        # 单胞线框 + 晶轴
        if self.chk_cell.isChecked():
            edges = scene.get("cell_edges") or []
            segs = [[tuple(e[0]), tuple(e[1])] for e in edges]
            if segs:
                ax.add_collection3d(Line3DCollection(
                    segs, colors="#555555", linewidths=0.8, alpha=0.75))
            origin = np.zeros(3)
            axis_colors = ("#B03A2E", "#1E8449", "#1F618D")
            for idx, label in enumerate(("a", "b", "c")):
                vec = lattice[idx]
                ax.plot([origin[0], vec[0]], [origin[1], vec[1]],
                        [origin[2], vec[2]], color=axis_colors[idx],
                        lw=1.2, alpha=0.9)
                ax.text(vec[0] * 1.05, vec[1] * 1.05, vec[2] * 1.05,
                        label, color=axis_colors[idx], fontsize=9)
        # 键
        if self.chk_bonds.isChecked():
            bonds = scene.get("bonds") or []
            if bonds:
                segs = []
                for i, j in bonds:
                    segs.append([tuple(cart[i]), tuple(cart[j])])
                ax.add_collection3d(Line3DCollection(
                    segs, colors="#707070", linewidths=1.1, alpha=0.8))
        # 初值虚影 + 位移箭头
        if self.chk_compare.isChecked() and scene.get("has_moved"):
            moved = [i for i, atom in enumerate(atoms) if atom.get("moved")]
            if moved:
                initial_xyz = np.asarray(
                    [atoms[i]["initial_frac"] for i in moved],
                    dtype=float) @ lattice
                ghost_colors = [colors[i] for i in moved]
                ghost_sizes = (radii[moved] * 14.0) ** 2
                try:
                    ax.scatter(
                        initial_xyz[:, 0], initial_xyz[:, 1],
                        initial_xyz[:, 2], s=ghost_sizes,
                        facecolors="none", edgecolors=ghost_colors,
                        linewidths=1.3, alpha=0.55, depthshade=False)
                except Exception:                      # noqa: BLE001
                    pass
                for i in moved:
                    start = np.asarray(atoms[i]["initial_frac"],
                                       dtype=float) @ lattice
                    end = cart[i]
                    vec = end - start
                    try:
                        ax.quiver(start[0], start[1], start[2],
                                  vec[0], vec[1], vec[2],
                                  color="#222222", arrow_length_ratio=0.3,
                                  linewidth=1.5)
                    except Exception:                  # noqa: BLE001
                        ax.plot([start[0], end[0]], [start[1], end[1]],
                                [start[2], end[2]], color="#222222",
                                lw=1.5)
        # 原子球（边缘深色描边，保证 H 等浅色球在白底可见）
        sizes = (radii * 14.0) ** 2
        try:
            ax.scatter(cart[:, 0], cart[:, 1], cart[:, 2], s=sizes,
                       c=rgba, edgecolors="#2b2b2b", linewidths=0.4,
                       depthshade=True)
        except Exception:                              # noqa: BLE001
            ax.scatter(cart[:, 0], cart[:, 1], cart[:, 2], s=sizes,
                       c="#555555", depthshade=True)
        ax.view_init(elev=self._elev, azim=self._azim)
        self._apply_limits()
        self.canvas.draw_idle()

    def rotate_by(self, azim_delta, elev_delta):
        """程序化旋转（也用于无鼠标的单测）。"""
        self._azim = float(self._azim + float(azim_delta))
        self._elev = float(np.clip(self._elev + float(elev_delta),
                                   -89.0, 89.0))
        try:
            self.ax.view_init(elev=self._elev, azim=self._azim)
        except Exception:                              # noqa: BLE001
            pass
        self.canvas.draw_idle()

    def zoom_by(self, factor):
        """按倍率缩放（<1 放大，>1 缩小）；夹在 0.35–4.0。"""
        try:
            factor = float(factor)
        except (TypeError, ValueError):
            return
        if not np.isfinite(factor) or factor <= 0:
            return
        self._zoom = float(np.clip(self._zoom * factor, 0.35, 4.0))
        self._apply_limits()
        self.canvas.draw_idle()

    def reset_view(self, *_args):
        """恢复默认视角和缩放。"""
        self._elev = 20.0
        self._azim = -55.0
        self._zoom = 1.0
        try:
            self.ax.view_init(elev=self._elev, azim=self._azim)
        except Exception:                              # noqa: BLE001
            pass
        self._apply_limits()
        self.canvas.draw_idle()

    def _on_press(self, event):
        if event.inaxes is self.ax and event.button == 1:
            self._drag = (event.x, event.y)

    def _on_motion(self, event):
        if self._drag is None:
            return
        last_x, last_y = self._drag
        dx = event.x - last_x
        dy = event.y - last_y
        self._drag = (event.x, event.y)
        if dx == 0 and dy == 0:
            return
        self.rotate_by(dx * 0.7, dy * 0.5)

    def _on_release(self, _event):
        self._drag = None

    def _on_scroll(self, event):
        if event.inaxes is not None and event.inaxes is not self.ax:
            return
        self.zoom_by(0.9 if getattr(event, "button", "") == "up" else 1.1)
