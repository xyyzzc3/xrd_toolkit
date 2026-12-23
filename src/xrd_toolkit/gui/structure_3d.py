"""结构参数弹窗里的 3D 结构预览（2026-12-20）。

独立组件，便于以后挂到精修工作台标签/面板：
  * 纯数据函数 `build_structure_scene(model, params=None)`：把 SiteModel +
    精修参数（可选）转成原子/晶胞/键/范围，不依赖 Qt；
  * `Structure3DView(QWidget)`：QPainter 软件 3D 渲染（透视投影、深度排序、
    球体高光/明暗渐变、半透明键、晶胞线框与晶轴，被遮挡的线段画虚线），
    不引入新依赖；保留旋转/缩放/重置交互。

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
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPen,
    QPolygonF, QRadialGradient)
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget)

from xrd_toolkit.gui import theme
from xrd_toolkit.gui.figure_zoom import CanvasNavOverlay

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


def _compute_bonds(fracs, lattice_matrix, radii,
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
        disp_ang = float(np.linalg.norm(disp_cart))
        # 位移太小（<0.01 Å）不画虚影/箭头，避免数值抖动造成满屏虚影
        moved = bool(disp_ang > 0.01)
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
            "disp_angstrom": disp_ang,
        })
    radii = [atom["radius"] for atom in atoms]
    bonds = _compute_bonds(final_display, lattice, radii)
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
    elements = sorted({atom["element"] for atom in atoms})
    return {
        "lattice": lattice,
        "atoms": atoms,
        "bonds": bonds,
        "cell_edges": edges,
        "bounds": (lo, hi),
        "elements": elements,
        "has_moved": any(atom["moved"] for atom in atoms),
    }


# ── 软件 3D 渲染辅助 ────────────────────────────────────────
def _blend(a: QColor, b: QColor, t: float) -> QColor:
    t = float(np.clip(t, 0.0, 1.0))
    return QColor(
        int(round(a.red() * (1.0 - t) + b.red() * t)),
        int(round(a.green() * (1.0 - t) + b.green() * t)),
        int(round(a.blue() * (1.0 - t) + b.blue() * t)),
        int(round(a.alpha() * (1.0 - t) + b.alpha() * t)))


def _with_alpha(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlpha(int(round(float(np.clip(alpha, 0.0, 1.0)) * 255)))
    return out


def _dash_pen(color: QColor, width: float, *, pattern=(4.0, 3.0)):
    pen = QPen(color, width, Qt.CustomDashLine)
    pen.setDashPattern(list(pattern))
    pen.setCapStyle(Qt.FlatCap)
    return pen


def _atom_world_radius(atom) -> float:
    """VESTA 风格球棍模型的视觉球半径（比原子半径略收小）。"""
    r = max(float(atom.get("radius", 0.8)), 0.2)
    return 0.40 * (r ** 0.85)


def _scene_palette() -> dict:
    """3D 视口配色：背景跟随当前界面主题，原子仍用标准元素色。"""
    tokens = theme.tokens()
    dark = theme.effective_mode() == "dark"
    if dark:
        axis = (QColor("#DE8F87"), QColor("#82C7A0"), QColor("#91BBE8"))
        cell = QColor("#A6ADB8")
        hidden_cell = QColor("#C4CAD2")
        halo = QColor("#1B1D20")
        far_tint = QColor(tokens["BG"])
    else:
        axis = (QColor("#B03A2E"), QColor("#1E8449"), QColor("#1F618D"))
        cell = QColor("#7F8A98")
        hidden_cell = QColor("#64748B")
        halo = QColor("#FFFFFF")
        far_tint = QColor("#FFFFFF")
    return {
        "dark": dark,
        "bg_top": QColor(tokens["SURFACE"]),
        "bg_bottom": QColor(tokens["BG"]),
        "cell": cell,
        "hidden_cell": hidden_cell,
        "axis": axis,
        "text": QColor(tokens["TEXT"]),
        "muted": QColor(tokens["MUTED"]),
        "halo": halo,
        "far_tint": far_tint,
        "arrow": QColor(tokens["ACCENT_TEXT"]),
    }


class _Projector:
    """透视相机：世界坐标 → 屏幕像素 + 深度（离相机越远越大）。"""

    def __init__(self, scene, width, height, zoom, elev_deg, azim_deg):
        lattice = np.asarray(scene["lattice"], dtype=float)
        pts = []
        edges = scene.get("cell_edges") or []
        for a, b in edges:
            pts.extend([a, b])
        atoms = scene.get("atoms") or []
        if atoms:
            pts.extend(np.asarray(
                [atom["initial_frac"] for atom in atoms], dtype=float) @ lattice)
            pts.extend(np.asarray(
                [atom["final_frac"] for atom in atoms], dtype=float) @ lattice)
        if pts:
            arr = np.asarray(pts, dtype=float)
            lo = np.min(arr, axis=0)
            hi = np.max(arr, axis=0)
        else:
            lo, hi = np.asarray(scene["bounds"][0]), np.asarray(
                scene["bounds"][1])
        self.center = 0.5 * (lo + hi)
        corners = np.asarray([[lo[0] if i & 1 else hi[0],
                               lo[1] if i & 2 else hi[1],
                               lo[2] if i & 4 else hi[2]]
                              for i in range(8)], dtype=float)
        radius = float(np.max(np.linalg.norm(corners - self.center, axis=1)))
        if atoms:
            for key in ("initial_frac", "final_frac"):
                cart = np.asarray(
                    [atom[key] for atom in atoms], dtype=float) @ lattice
                radius = max(radius, float(np.max(np.linalg.norm(
                    cart - self.center, axis=1))))
        self.radius = max(radius, 0.5)
        self.dist = 3.15 * self.radius
        el = np.radians(float(elev_deg))
        az = np.radians(float(azim_deg))
        cam_dir = np.array([
            np.cos(el) * np.cos(az), np.cos(el) * np.sin(az), np.sin(el)],
            dtype=float)
        fwd = -cam_dir
        up_world = np.array([0.0, 0.0, 1.0])
        if abs(float(np.dot(fwd, up_world))) > 0.97:
            up_world = np.array([0.0, 1.0, 0.0])
        right = np.cross(fwd, up_world)
        right_norm = float(np.linalg.norm(right))
        if right_norm < 1e-9:
            right = np.array([1.0, 0.0, 0.0])
        else:
            right = right / right_norm
        up_cam = np.cross(right, fwd)
        self.right = right
        self.up = up_cam
        self.fwd = fwd
        self.width = max(int(width), 1)
        self.height = max(int(height), 1)
        self.cx = 0.5 * self.width
        self.cy = 0.5 * self.height
        target_radius = 0.43 * max(min(self.width, self.height), 1.0) \
            / max(float(zoom), 0.1)
        self.focal = target_radius * self.dist / self.radius

    def project(self, points):
        """返回 (sx, sy, depth, scale_px) 数组。"""
        arr = np.asarray(points, dtype=float).reshape(-1, 3)
        rel = arr - self.center
        x_cam = rel @ self.right
        y_cam = rel @ self.up
        z_cam = rel @ self.fwd
        depth = np.maximum(self.dist + z_cam, 0.08 * self.radius)
        scale = self.focal / depth
        sx = self.cx + x_cam * scale
        sy = self.cy - y_cam * scale
        return sx, sy, depth, scale

    def project_one(self, point):
        sx, sy, depth, scale = self.project([point])
        return QPointF(float(sx[0]), float(sy[0])), float(depth[0]), \
            float(scale[0])

    def nearness(self, depth: float) -> float:
        """0 = 最远，1 = 最近（用于深度暗示：远处略浅/透明）。"""
        return float(np.clip(
            (self.dist + self.radius - float(depth))
            / max(2.0 * self.radius, 1e-9), 0.0, 1.0))


def _points_hidden(mx, my, md, occluders, exclude=()):
    """点是否被原子球挡住：屏幕落在球内且深度在球前表面之后。"""
    cx, cy, depth_c, r_world, focal = occluders
    n_atoms = len(cx)
    if n_atoms == 0 or len(mx) == 0:
        return np.zeros(len(mx), dtype=bool)
    dx = np.asarray(mx, dtype=float)[:, None] - cx[None, :]
    dy = np.asarray(my, dtype=float)[:, None] - cy[None, :]
    lat_px = np.sqrt(dx * dx + dy * dy)
    # 屏幕同一射线在球心深度处的横向距离（世界单位）
    lateral = lat_px * depth_c[None, :] / max(float(focal), 1e-9)
    r = r_world[None, :] * 0.98
    inside = lateral < r
    half_chord = np.sqrt(np.maximum(r * r - lateral * lateral, 0.0))
    near_depth = depth_c[None, :] - half_chord
    hidden = inside & (np.asarray(md, dtype=float)[:, None]
                       > near_depth + 1e-3)
    for idx in exclude:
        if 0 <= int(idx) < n_atoms:
            hidden[:, int(idx)] = False
    return np.any(hidden, axis=1)


def _polyline_runs(points3d, proj, occluders, exclude=()):
    """3D 折线 → [(hidden, [QPointF...])]，可见/被遮挡段分组。"""
    pts = np.asarray(points3d, dtype=float)
    if len(pts) < 2:
        return []
    sx, sy, _depths, _scale = proj.project(pts)
    mids = 0.5 * (pts[:-1] + pts[1:])
    mx, my, md, _ms = proj.project(mids)
    hidden = _points_hidden(mx, my, md, occluders, exclude)
    runs = []
    start = 0
    cur = bool(hidden[0]) if len(hidden) else False
    for k in range(1, len(hidden) + 1):
        if k == len(hidden) or bool(hidden[k]) != cur:
            qpts = [QPointF(float(sx[j]), float(sy[j]))
                    for j in range(start, k + 1)]
            runs.append((cur, qpts))
            if k < len(hidden):
                cur = bool(hidden[k])
                start = k
    return runs


def _line_runs(p0, p1, proj, occluders, exclude=(), *, step_px=4.5):
    """直线段细分后按遮挡状态分组（返回 [(hidden, [QPointF...])]）。"""
    p0 = np.asarray(p0, dtype=float)
    p1 = np.asarray(p1, dtype=float)
    q0, _d0, _s0 = proj.project_one(p0)
    q1, _d1, _s1 = proj.project_one(p1)
    screen_len = float(np.hypot(q1.x() - q0.x(), q1.y() - q0.y()))
    if screen_len < 0.6:
        return []
    n = int(np.clip(np.ceil(screen_len / float(step_px)), 4, 96))
    ts = np.linspace(0.0, 1.0, n + 1)
    pts = p0[None, :] + ts[:, None] * (p1 - p0)[None, :]
    return _polyline_runs(pts, proj, occluders, exclude)


def _draw_polyline(painter, qpts, pen):
    if len(qpts) < 2:
        return
    painter.setPen(pen)
    if len(qpts) == 2:
        painter.drawLine(qpts[0], qpts[1])
    else:
        painter.drawPolyline(QPolygonF(qpts))


class Structure3DView(QWidget):
    """可嵌入的 3D 结构视图（QPainter 透视渲染 + 旋转/缩放/重置）。"""

    export_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = None
        self._zoom = 1.0
        self._elev = 20.0
        self._azim = -55.0
        self._drag = None
        self._view_ready = False
        self._draw_stats = {"atoms": 0, "bonds": 0, "ghosts": 0,
                            "arrows": 0, "hidden": 0, "items": 0}
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(False)
        self.setCursor(Qt.OpenHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.chk_compare = QCheckBox("对比初值（虚影+位移）")
        self.chk_compare.setChecked(True)
        self.chk_compare.setToolTip(
            "精修后画实心原子；有坐标变化（位移 >0.01 Å）的位点额外画"
            "半透明初值虚影小球和初值→精修后的位移箭头")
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
        self.save_btn = QPushButton("保存…")
        theme.style_save_button(self.save_btn)
        self.save_btn.setToolTip(
            "选择要保存的内容：当前视角 3D 图（PNG/SVG，可选分辨率/透明"
            "背景/显示项）和/或位点表、原子坐标 CSV")
        self.save_btn.clicked.connect(self.export_requested.emit)
        controls.addWidget(self.save_btn)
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
        self._canvas = _PainterCanvas(self)
        lay.addWidget(self._canvas, 1)
        nav = CanvasNavOverlay(self._canvas)
        self.reset_btn = nav.home_btn
        self.reset_btn.setObjectName("structure3d_reset_btn")
        self.reset_btn.setToolTip(
            "复原默认视角和缩放（也可拖动旋转、滚轮缩放）")
        self.reset_btn.clicked.connect(self.reset_view)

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

    def refresh(self, *_args):
        """重画（只读显示，不改任何精修数据）。"""
        self._canvas.update()

    def rotate_by(self, azim_delta, elev_delta):
        """程序化旋转（也用于无鼠标的单测）。"""
        self._azim = float(self._azim + float(azim_delta))
        self._elev = float(np.clip(self._elev + float(elev_delta),
                                   -85.0, 85.0))
        self._canvas.update()

    def zoom_by(self, factor):
        """按倍率缩放（<1 放大，>1 缩小）；夹在 0.35–4.0。"""
        try:
            factor = float(factor)
        except (TypeError, ValueError):
            return
        if not np.isfinite(factor) or factor <= 0:
            return
        self._zoom = float(np.clip(self._zoom * factor, 0.35, 4.0))
        self._canvas.update()

    def reset_view(self, *_args):
        """恢复默认视角和缩放。"""
        self._elev = 20.0
        self._azim = -55.0
        self._zoom = 1.0
        self._canvas.update()

    def save_image(self, path, *, scale=1, show_compare=None,
                   show_bonds=None, show_cell=None, transparent=False,
                   legend=True):
        """把当前视角渲染成 PNG 或 SVG（按扩展名），不影响当前显示开关。"""
        path = Path(str(path)).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            scale = 1.0
        scale = max(0.25, min(scale, 4.0))
        base_w = max(int(self._canvas.width()), 1)
        base_h = max(int(self._canvas.height()), 1)
        if base_w < 200 or base_h < 120:
            base_w, base_h = 1000, 420
        width = max(120, int(round(base_w * scale)))
        height = max(80, int(round(base_h * scale)))
        if show_compare is None:
            show_compare = self.chk_compare.isChecked()
        if show_bonds is None:
            show_bonds = self.chk_bonds.isChecked()
        if show_cell is None:
            show_cell = self.chk_cell.isChecked()
        suffix = path.suffix.lower()
        if suffix == ".svg":
            from PySide6.QtSvg import QSvgGenerator
            gen = QSvgGenerator()
            gen.setFileName(str(path))
            gen.setSize(QSize(width, height))
            gen.setViewBox(QRect(0, 0, width, height))
            gen.setTitle("3D structure")
            gen.setDescription("XRD Toolkit 3D structure preview")
            painter = QPainter(gen)
            self._canvas._render_scene(
                painter, width, height, scene=self.scene, zoom=self._zoom,
                elev=self._elev, azim=self._azim,
                show_compare=bool(show_compare),
                show_bonds=bool(show_bonds),
                show_cell=bool(show_cell),
                background=not bool(transparent), legend=bool(legend))
            painter.end()
        else:
            image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent if transparent else QColor("white"))
            painter = QPainter(image)
            self._canvas._render_scene(
                painter, width, height, scene=self.scene, zoom=self._zoom,
                elev=self._elev, azim=self._azim,
                show_compare=bool(show_compare),
                show_bonds=bool(show_bonds),
                show_cell=bool(show_cell),
                background=not bool(transparent), legend=bool(legend))
            painter.end()
            if not image.save(str(path), "PNG"):
                raise OSError(f"无法写入图片：{path}")
        return path

    def mousePressEvent(self, event):               # noqa: N802
        if event.button() == Qt.LeftButton:
            pos = event.position()
            self._drag = (float(pos.x()), float(pos.y()))
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):                # noqa: N802
        if self._drag is None:
            return
        pos = event.position()
        x, y = float(pos.x()), float(pos.y())
        dx = x - self._drag[0]
        dy = y - self._drag[1]
        self._drag = (x, y)
        if dx == 0 and dy == 0:
            return
        self.rotate_by(dx * 0.7, dy * 0.5)

    def mouseReleaseEvent(self, event):             # noqa: N802
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def wheelEvent(self, event):                    # noqa: N802
        delta = event.angleDelta().y()
        if delta > 0:
            self.zoom_by(0.9)
        elif delta < 0:
            self.zoom_by(1.1)
        event.accept()


class _PainterCanvas(QWidget):
    """实际绘制 3D 场景的子控件（Structure3DView 内部使用）。"""

    def __init__(self, view):
        super().__init__(view)
        self._view = view
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(220)
        self.setAutoFillBackground(False)

    def paintEvent(self, _event):                   # noqa: N802
        view = self._view
        painter = QPainter(self)
        view._draw_stats = self._render_scene(
            painter, self.width(), self.height(), scene=view.scene,
            zoom=view._zoom, elev=view._elev, azim=view._azim,
            show_compare=view.chk_compare.isChecked(),
            show_bonds=view.chk_bonds.isChecked(),
            show_cell=view.chk_cell.isChecked(),
            background=True, legend=False)
        painter.end()

    def _render_scene(self, painter, width, height, *, scene, zoom,
                      elev, azim, show_compare, show_bonds, show_cell,
                      background=True, legend=False) -> dict:
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        palette = _scene_palette()
        if background:
            bg_grad = QLinearGradient(0.0, 0.0, 0.0, float(height))
            bg_grad.setColorAt(0.0, palette["bg_top"])
            bg_grad.setColorAt(1.0, palette["bg_bottom"])
            painter.fillRect(0, 0, int(width), int(height),
                             QBrush(bg_grad))
        width, height = int(width), int(height)
        if scene is None or not (scene.get("atoms") or []) or width < 20 \
                or height < 20:
            empty_stats = {"atoms": 0, "bonds": 0, "ghosts": 0,
                           "arrows": 0, "hidden": 0, "items": 0}
            if scene is not None or background:
                painter.setPen(palette["muted"])
                painter.setFont(QFont("Sans Serif", 11))
                painter.drawText(QRect(0, 0, width, height),
                                 Qt.AlignCenter, "No structure")
            return empty_stats
        lattice = np.asarray(scene["lattice"], dtype=float)
        atoms = scene["atoms"]
        proj = _Projector(scene, width, height, zoom, elev, azim)
        fracs = np.asarray([atom["final_frac"] for atom in atoms],
                           dtype=float)
        cart = fracs @ lattice
        sx, sy, depths, scales = proj.project(cart)
        centers = [QPointF(float(sx[i]), float(sy[i]))
                   for i in range(len(atoms))]
        world_radii = np.asarray(
            [_atom_world_radius(atom) for atom in atoms], dtype=float)
        occluders = (sx.astype(float), sy.astype(float),
                     depths.astype(float), world_radii,
                     float(proj.focal))
        # 先收齐线段：可见段实线、被原子挡住的段虚线（画在球之后）
        solid_runs = []
        hidden_runs = []
        run_count = 0
        hidden_count = 0

        def add_runs(runs, kind, color, width, alpha, *,
                     hidden_color=None, hidden_alpha=0.40,
                     hidden_width=None):
            nonlocal run_count, hidden_count
            for is_hidden, qpts in runs:
                run_count += 1
                if is_hidden:
                    hidden_count += 1
                    hc = hidden_color if hidden_color is not None \
                        else _blend(color, QColor("white"), 0.25)
                    hidden_runs.append(
                        (kind, qpts, _with_alpha(hc, hidden_alpha),
                         hidden_width if hidden_width is not None
                         else max(1.0, width * 0.55)))
                else:
                    solid_runs.append(
                        (kind, qpts, _with_alpha(color, alpha), width))

        # 晶胞线框 + 晶轴
        axis_endpoints = []
        if show_cell:
            edge_color = palette["cell"]
            for a, b in scene.get("cell_edges") or []:
                runs = _line_runs(a, b, proj, occluders)
                add_runs(runs, "cell", edge_color, 1.05,
                         0.62 if not palette["dark"] else 0.58,
                         hidden_color=palette["hidden_cell"],
                         hidden_alpha=0.38,
                         hidden_width=1.0)
            axis_colors = palette["axis"]
            origin = np.zeros(3)
            for idx, label in enumerate(("a", "b", "c")):
                vec = lattice[idx]
                runs = _line_runs(origin, vec, proj, occluders)
                add_runs(runs, "axis", axis_colors[idx], 1.6, 0.88,
                         hidden_color=axis_colors[idx], hidden_alpha=0.55,
                         hidden_width=1.35)
                q1, _d1, _s1 = proj.project_one(vec)
                axis_endpoints.append((q1, axis_colors[idx], label))
        # 键：两端从球表面出发到中点，按端点元素分两半
        if show_bonds:
            for i, j in scene.get("bonds") or []:
                pi = cart[i]
                pj = cart[j]
                vec = pj - pi
                length = float(np.linalg.norm(vec))
                if length < 1e-6:
                    continue
                unit = vec / length
                mid = 0.5 * (pi + pj)
                ri = min(float(world_radii[i]) * 0.92, 0.45 * length)
                rj = min(float(world_radii[j]) * 0.92, 0.45 * length)
                start_i = pi + unit * ri
                start_j = pj - unit * rj
                ci = QColor(atoms[i].get("color", "#888888"))
                cj = QColor(atoms[j].get("color", "#888888"))
                near_i = proj.nearness(float(depths[i]))
                near_j = proj.nearness(float(depths[j]))
                col_i = _blend(ci, QColor("black"), 0.10)
                col_i = _blend(col_i, palette["far_tint"],
                               0.20 * (1.0 - near_i))
                col_j = _blend(cj, QColor("black"), 0.10)
                col_j = _blend(col_j, palette["far_tint"],
                               0.20 * (1.0 - near_j))
                runs_i = _line_runs(start_i, mid, proj, occluders,
                                    exclude=(i,))
                runs_j = _line_runs(start_j, mid, proj, occluders,
                                    exclude=(j,))
                add_runs(runs_i, "bond", col_i, 2.7,
                         0.90 * (0.64 + 0.36 * near_i),
                         hidden_color=col_i, hidden_alpha=0.58,
                         hidden_width=1.55)
                add_runs(runs_j, "bond", col_j, 2.7,
                         0.90 * (0.64 + 0.36 * near_j),
                         hidden_color=col_j, hidden_alpha=0.58,
                         hidden_width=1.55)
        # 初值虚影：半透明淡色小球（不是大圆环），与实心球一起按深度排序
        moved_indices = []
        ghost_items = []
        if show_compare:
            for i, atom in enumerate(atoms):
                if not atom.get("moved"):
                    continue
                moved_indices.append(i)
                init_cart = np.asarray(atom["initial_frac"],
                                       dtype=float) @ lattice
                q_init, d_init, s_init = proj.project_one(init_cart)
                ghost_r = max(1.8, float(world_radii[i]) * s_init * 0.94)
                raw = QColor(atom.get("color", "#888888"))
                ghost_color = _blend(
                    raw, palette["far_tint"],
                    0.42 if not palette["dark"] else 0.18)
                ghost_items.append({
                    "depth": float(d_init),
                    "center": q_init,
                    "radius": ghost_r,
                    "color": ghost_color,
                    "near": proj.nearness(float(d_init)),
                })

        # 1) 原子球与初值虚影球按深度从远到近绘制（近球遮住远球）
        draw_items = [(float(depths[i]), 0, i)
                      for i in range(len(atoms))]
        draw_items += [(float(item["depth"]), 1, idx)
                       for idx, item in enumerate(ghost_items)]
        draw_items.sort(key=lambda item: item[0], reverse=True)
        for _depth, kind, idx in draw_items:
            if kind == 1:
                item = ghost_items[idx]
                self._draw_ghost_sphere(
                    painter, item["center"], item["radius"],
                    item["color"], item["near"], palette)
                continue
            i = idx
            atom = atoms[i]
            near = proj.nearness(float(depths[i]))
            color = QColor(atom.get("color", "#888888"))
            radius_px = max(2.2, float(world_radii[i]) * float(scales[i]))
            alpha_occ = 0.18 + 0.82 * float(
                np.clip(atom.get("final_occ", 1.0), 0.0, 1.0))
            self._draw_sphere(painter, centers[i], radius_px, color,
                              alpha_occ, near, palette)
        # 2) 可见线段（实线）：在球表面之外或位于球前方的线要盖在球上
        for kind, qpts, color, line_width in solid_runs:
            if kind == "bond":
                _draw_polyline(
                    painter, qpts,
                    self._cylinder_pen(color, qpts,
                                       max(2.2, line_width)))
            else:
                _draw_polyline(painter, qpts,
                               QPen(color, line_width, Qt.SolidLine,
                                    Qt.RoundCap))
        # 3) 被原子遮挡的线段：虚线透出（弱化），不画实心
        for kind, qpts, color, line_width in hidden_runs:
            if kind in ("bond", "axis"):
                halo = _dash_pen(
                    QColor(255, 255, 255, 128),
                    max(1.0, line_width + 1.25),
                    pattern=(3.4, 2.8))
                _draw_polyline(painter, qpts, halo)
            _draw_polyline(painter, qpts,
                           _dash_pen(color, line_width,
                                     pattern=(3.4, 2.8)))
        # 4) 晶轴箭头（在球/线之上，保证方向清楚）
        for q1, color, _label in axis_endpoints:
            origin_q, _d0, _s0 = proj.project_one(np.zeros(3))
            self._draw_arrow_head_only(painter, origin_q, q1, color,
                                       head_len=7.5, head_w=3.7)
        # 5) 位移箭头画在最上层（初值中心 → 精修中心）
        arrow_count = 0
        if show_compare and moved_indices:
            for i in moved_indices:
                atom = atoms[i]
                init_cart = np.asarray(atom["initial_frac"],
                                       dtype=float) @ lattice
                q0, _d0, _s0 = proj.project_one(init_cart)
                q1 = centers[i]
                if (abs(q1.x() - q0.x()) < 1.0
                        and abs(q1.y() - q0.y()) < 1.0):
                    continue
                self._draw_arrow(painter, q0, q1, palette["arrow"],
                                 width=1.45, head_len=6.0, head_w=2.7,
                                 alpha=0.88, halo=True,
                                 halo_color=palette["halo"])
                arrow_count += 1
        # 6) 晶轴标签置顶（细描边，不用白底方块）
        if axis_endpoints:
            font = QFont("Sans Serif", 9)
            font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            halo_color = palette["halo"]
            for q1, color, label in axis_endpoints:
                dx = q1.x() - proj.cx
                dy = q1.y() - proj.cy
                norm = max(float(np.hypot(dx, dy)), 1.0)
                pos = QPointF(q1.x() + dx / norm * 10.0,
                              q1.y() + dy / norm * 10.0)
                rect = painter.fontMetrics().boundingRect(label)
                box = rect.adjusted(-3, -2, 3, 2)
                box.moveCenter(pos.toPoint())
                painter.setPen(_with_alpha(halo_color, 0.80))
                for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    painter.drawText(box.translated(ox, oy),
                                     Qt.AlignCenter, label)
                painter.setPen(color)
                painter.drawText(box, Qt.AlignCenter, label)
        if legend:
            self._draw_legend_overlay(painter, scene, palette, width,
                                      transparent=not background)
        return {
            "atoms": len(atoms),
            "bonds": len(scene.get("bonds") or []) if show_bonds else 0,
            "ghosts": len(ghost_items),
            "arrows": arrow_count,
            "hidden": hidden_count,
            "items": len(atoms) + len(ghost_items) + run_count + arrow_count,
        }

    @staticmethod
    def _draw_legend_overlay(painter, scene, palette, width, *,
                             transparent=False):
        """导出图内的元素图例（小圆点 + 元素符号，按宽度自动换行）。"""
        elements = list(scene.get("elements") or [])
        if not elements:
            seen = []
            for atom in scene.get("atoms") or []:
                el = atom.get("element", "")
                if el and el not in seen:
                    seen.append(el)
            elements = seen
        if not elements:
            return
        font = QFont("Sans Serif", 9)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        entries = []
        x = 14.0
        y = 12.0
        row_h = max(fm.height() + 5, 20)
        max_x = max(float(width) - 14.0, 120.0)
        for el in elements:
            text_w = fm.horizontalAdvance(str(el))
            cell_w = 9.0 + 4.0 + text_w + 12.0
            if entries and x + cell_w > max_x:
                x = 14.0
                y += row_h
            entries.append((x, y, str(el), text_w))
            x += cell_w
        if not transparent:
            card = QRect(6, 6, int(max(x, max_x) - max_x + (max_x - 6)),
                         int(y + row_h - 2))
            # 只覆盖实际用到的行宽
            line_end = max((px + 9 + 4 + tw for px, _py, _el, tw in entries),
                           default=20.0)
            card = QRect(6, 6, int(line_end - 6 + 10),
                         int(y + row_h - 2))
            bg = QColor(palette["halo"])
            bg.setAlpha(190)
            painter.setPen(Qt.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(card, 7.0, 7.0)
        painter.setPen(Qt.NoPen)
        for px, py, el, _tw in entries:
            painter.setBrush(QColor(element_color(el)))
            painter.drawEllipse(QPointF(px + 5.0, py + row_h * 0.45),
                                4.2, 4.2)
        painter.setPen(palette["text"])
        for px, py, el, _tw in entries:
            box = QRect(int(px + 13), int(py), 120, int(row_h))
            painter.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, el)

    @staticmethod
    def _cylinder_pen(color: QColor, qpts, width):
        """键的圆柱形明暗：沿线段垂直方向做「暗边-亮中-暗边」渐变。"""
        if len(qpts) < 2:
            return QPen(color, width, Qt.SolidLine, Qt.RoundCap)
        q0, q1 = qpts[0], qpts[-1]
        dx = q1.x() - q0.x()
        dy = q1.y() - q0.y()
        length = max(float(np.hypot(dx, dy)), 1e-6)
        nx, ny = -dy / length, dx / length
        mx = 0.5 * (q0.x() + q1.x())
        my = 0.5 * (q0.y() + q1.y())
        half = max(width * 0.62, 1.0)
        grad = QLinearGradient(mx - nx * half, my - ny * half,
                               mx + nx * half, my + ny * half)
        alpha = color.alphaF()
        edge = _with_alpha(_blend(color, QColor("black"), 0.28), alpha)
        mid = _with_alpha(color, alpha)
        hi = _with_alpha(_blend(color, QColor("white"), 0.26), alpha)
        grad.setColorAt(0.00, edge)
        grad.setColorAt(0.26, mid)
        grad.setColorAt(0.55, hi)
        grad.setColorAt(0.80, mid)
        grad.setColorAt(1.00, edge)
        return QPen(QBrush(grad), width, Qt.SolidLine, Qt.RoundCap)

    @staticmethod
    def _draw_ghost_sphere(painter, center: QPointF, radius: float,
                           color: QColor, near: float, palette=None):
        """初值位置的半透明淡色小球（比圆环自然，仍能透出后方结构）。"""
        palette = palette or {}
        r = max(float(radius), 1.5)
        far_tint = palette.get("far_tint", QColor("#FFFFFF"))
        base = _blend(color, far_tint, 0.18 * (1.0 - near))
        lift = 1.15 if palette.get("dark") else 1.0
        alpha_scale = 0.32 * lift
        light = _blend(base, QColor("white"), 0.42)
        dark = _blend(base, QColor("black"), 0.18)
        fx = center.x() - r * 0.30
        fy = center.y() - r * 0.32
        grad = QRadialGradient(fx, fy, max(r * 1.60, 1.5))
        grad.setColorAt(0.00, _with_alpha(light, alpha_scale * 1.15))
        grad.setColorAt(0.28, _with_alpha(base, alpha_scale))
        grad.setColorAt(0.65, _with_alpha(base, alpha_scale * 0.78))
        grad.setColorAt(1.00, _with_alpha(dark, alpha_scale * 0.50))
        painter.setBrush(QBrush(grad))
        outline = _blend(base, QColor("black"), 0.16)
        painter.setPen(QPen(_with_alpha(outline, 0.24 * lift),
                            max(0.7, r * 0.03)))
        painter.drawEllipse(center, r, r)
        if r >= 5.0:
            glint = QRadialGradient(fx, fy, max(r * 0.24, 1.0))
            glint.setColorAt(0.0, QColor(255, 255, 255,
                                         int(90 * lift)))
            glint.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(glint))
            painter.drawEllipse(QPointF(fx, fy), r * 0.24, r * 0.24)

    @staticmethod
    def _draw_sphere(painter, center: QPointF, radius: float,
                     color: QColor, alpha_occ: float, near: float,
                     palette=None):
        """VESTA 风格柔和球体：径向渐变高光 + 轻边缘，不用粗黑描边。"""
        palette = palette or {}
        far_tint = palette.get("far_tint", QColor("#FFFFFF"))
        r = max(float(radius), 1.0)
        base = _blend(color, far_tint, 0.14 * (1.0 - near))
        light = _blend(base, QColor("white"), 0.58)
        bright = _blend(base, QColor("white"), 0.20)
        dark = _blend(base, QColor("black"), 0.30)
        deep = _blend(base, QColor("black"), 0.46)
        fx = center.x() - r * 0.32
        fy = center.y() - r * 0.34
        grad = QRadialGradient(fx, fy, max(r * 1.62, 1.5))
        grad.setColorAt(0.00, _with_alpha(light, alpha_occ))
        grad.setColorAt(0.20, _with_alpha(bright, alpha_occ))
        grad.setColorAt(0.48, _with_alpha(base, alpha_occ))
        grad.setColorAt(0.80, _with_alpha(dark, alpha_occ))
        grad.setColorAt(1.00, _with_alpha(deep, alpha_occ))
        painter.setBrush(QBrush(grad))
        # 只用同色系很淡的边，避免“贴纸/卡通黑边”
        outline = _blend(base, QColor("black"), 0.34)
        pen_width = max(0.6, r * 0.03)
        painter.setPen(QPen(_with_alpha(outline, 0.28 * alpha_occ),
                            pen_width))
        painter.drawEllipse(center, r, r)
        if r >= 4.0:
            glint = QRadialGradient(center.x() - r * 0.31,
                                    center.y() - r * 0.33,
                                    max(r * 0.26, 1.0))
            glint.setColorAt(0.0, QColor(255, 255, 255,
                                         int(150 * alpha_occ)))
            glint.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(glint))
            painter.drawEllipse(QPointF(center.x() - r * 0.31,
                                        center.y() - r * 0.33),
                                r * 0.26, r * 0.26)

    @staticmethod
    def _arrow_geometry(p0: QPointF, p1: QPointF, *, head_len=8.0,
                        head_w=4.0):
        dx = p1.x() - p0.x()
        dy = p1.y() - p0.y()
        length = float(np.hypot(dx, dy))
        if length < 0.5:
            return None
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        head = min(head_len, max(4.0, length * 0.45))
        base = QPointF(p1.x() - ux * head, p1.y() - uy * head)
        poly = QPolygonF([
            p1,
            QPointF(base.x() + px * head_w, base.y() + py * head_w),
            QPointF(base.x() - px * head_w, base.y() - py * head_w),
        ])
        return base, poly

    @classmethod
    def _draw_arrow_head_only(cls, painter, p0: QPointF, p1: QPointF,
                              color: QColor, *, head_len=9.0,
                              head_w=4.4):
        geom = cls._arrow_geometry(p0, p1, head_len=head_len, head_w=head_w)
        if geom is None:
            return
        _base, poly = geom
        painter.setPen(Qt.NoPen)
        painter.setBrush(_with_alpha(color, 0.90))
        painter.drawPolygon(poly)

    @classmethod
    def _draw_arrow(cls, painter, p0: QPointF, p1: QPointF, color: QColor,
                    *, width=2.0, head_len=8.0, head_w=4.0,
                    alpha=0.95, halo=False, halo_color=None):
        geom = cls._arrow_geometry(p0, p1, head_len=head_len, head_w=head_w)
        if geom is None:
            return
        base, poly = geom
        if halo:
            hc = QColor(halo_color) if halo_color is not None \
                else QColor(255, 255, 255)
            hc.setAlpha(int(150 * alpha))
            painter.setPen(QPen(hc, width + 2.2, Qt.SolidLine,
                                Qt.RoundCap))
            painter.drawLine(p0, base)
            painter.setPen(Qt.NoPen)
            painter.setBrush(hc)
            painter.drawPolygon(poly)
        painter.setPen(QPen(_with_alpha(color, alpha), width,
                            Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(p0, base)
        painter.setPen(Qt.NoPen)
        painter.setBrush(_with_alpha(color, alpha))
        painter.drawPolygon(poly)
