"""结构参数弹窗里的 3D 结构预览（2026-12-20）。

独立组件，便于以后挂到精修工作台标签/面板：
  * 纯数据函数 `build_structure_scene(model, params=None)`：把 SiteModel +
    精修参数（可选）转成原子/晶胞/键/范围，不依赖 Qt；
  * `Structure3DView(QWidget)`：QPainter 软件 3D 渲染（透视投影、深度排序、
    球体高光/明暗渐变、半透明键、晶胞线框与晶轴），不引入新依赖；保留
    旋转/缩放/重置交互。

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
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QPainter, QPen, QPolygonF, QRadialGradient)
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


# ── 软件 3D 渲染辅助色 ──────────────────────────────────────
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


class Structure3DView(QWidget):
    """可嵌入的 3D 结构视图（QPainter 透视渲染 + 旋转/缩放/重置）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = None
        self._zoom = 1.0
        self._elev = 20.0
        self._azim = -55.0
        self._drag = None
        self._view_ready = False
        self._draw_stats = {"atoms": 0, "bonds": 0, "ghosts": 0,
                            "arrows": 0, "items": 0}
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
        self._canvas = _PainterCanvas(self)
        lay.addWidget(self._canvas, 1)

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
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        painter.fillRect(self.rect(), QColor("white"))
        view = self._view
        scene = view.scene
        width, height = self.width(), self.height()
        if scene is None or not (scene.get("atoms") or []) or width < 20 \
                or height < 20:
            view._draw_stats = {"atoms": 0, "bonds": 0, "ghosts": 0,
                                "arrows": 0, "items": 0}
            painter.setPen(QColor("#888888"))
            painter.setFont(QFont("Sans Serif", 11))
            painter.drawText(self.rect(), Qt.AlignCenter, "No structure")
            painter.end()
            return
        lattice = np.asarray(scene["lattice"], dtype=float)
        atoms = scene["atoms"]
        proj = _Projector(scene, width, height, view._zoom,
                          view._elev, view._azim)
        fracs = np.asarray([atom["final_frac"] for atom in atoms],
                           dtype=float)
        cart = fracs @ lattice
        sx, sy, depths, scales = proj.project(cart)
        centers = [QPointF(float(sx[i]), float(sy[i]))
                   for i in range(len(atoms))]
        items = []
        # 晶胞线框：分段深度排序，远处略淡，干净细线
        if view.chk_cell.isChecked():
            edge_base = QColor("#64748B")
            for a, b in scene.get("cell_edges") or []:
                for t0, t1 in ((0.0, 0.25), (0.25, 0.5),
                               (0.5, 0.75), (0.75, 1.0)):
                    p0 = np.asarray(a) * (1.0 - t0) + np.asarray(b) * t0
                    p1 = np.asarray(a) * (1.0 - t1) + np.asarray(b) * t1
                    q0, d0, _s0 = proj.project_one(p0)
                    q1, d1, _s1 = proj.project_one(p1)
                    depth = 0.5 * (d0 + d1)
                    alpha = 0.48 + 0.34 * proj.nearness(depth)
                    items.append((depth, "cell", (q0, q1, alpha)))
            # 晶轴：白描边 + 彩色箭头（之后在顶层补标签）
            axis_colors = (QColor("#B03A2E"), QColor("#1E8449"),
                           QColor("#1F618D"))
            origin = QPointF(0.0, 0.0)
            q0, d0, _s0 = proj.project_one(np.zeros(3))
            axis_endpoints = []
            for idx, _label in enumerate(("a", "b", "c")):
                vec = lattice[idx]
                q1, d1, _s1 = proj.project_one(vec)
                depth = 0.5 * (d0 + d1)
                items.append((depth, "axis",
                              (q0, q1, axis_colors[idx])))
                axis_endpoints.append((q1, axis_colors[idx], _label))
        else:
            axis_endpoints = []
        # 键：两半按端点元素色 + 深色底描边；分段深度排序
        if view.chk_bonds.isChecked():
            for i, j in scene.get("bonds") or []:
                mid_cart = 0.5 * (cart[i] + cart[j])
                q_mid, d_mid, _s = proj.project_one(mid_cart)
                ci = QColor(atoms[i].get("color", "#888888"))
                cj = QColor(atoms[j].get("color", "#888888"))
                near_i = proj.nearness(float(depths[i]))
                near_j = proj.nearness(float(depths[j]))
                items.append((0.5 * (depths[i] + d_mid), "bond",
                              (q_mid, centers[i],
                               _blend(ci, QColor("white"),
                                      0.28 * (1.0 - near_i)),
                               0.42 + 0.48 * near_i)))
                items.append((0.5 * (depths[j] + d_mid), "bond",
                              (q_mid, centers[j],
                               _blend(cj, QColor("white"),
                                      0.28 * (1.0 - near_j)),
                               0.42 + 0.48 * near_j)))
        # 初值虚影（空心环）与精修原子球
        moved_indices = []
        for i, atom in enumerate(atoms):
            depth = float(depths[i])
            near = proj.nearness(depth)
            color = QColor(atom.get("color", "#888888"))
            world_r = float(atom.get("radius", 0.8)) * 0.45
            radius_px = max(2.2, world_r * float(scales[i]))
            alpha_occ = 0.18 + 0.82 * float(
                np.clip(atom.get("final_occ", 1.0), 0.0, 1.0))
            if view.chk_compare.isChecked() and atom.get("moved"):
                moved_indices.append(i)
                init_cart = np.asarray(atom["initial_frac"],
                                       dtype=float) @ lattice
                q_init, d_init, s_init = proj.project_one(init_cart)
                near_init = proj.nearness(d_init)
                ghost_color = _blend(
                    color, QColor("white"), 0.25 * (1.0 - near_init))
                ghost_r = max(2.0, world_r * s_init)
                items.append((d_init, "ghost",
                              (q_init, ghost_r, ghost_color,
                               0.42 + 0.42 * near_init)))
            items.append((depth, "atom",
                          (centers[i], radius_px, color, alpha_occ, near)))
        # 远处先画（painter's algorithm）：深度越大越先画
        items.sort(key=lambda item: item[0], reverse=True)
        for _depth, kind, data in items:
            if kind == "cell":
                q0, q1, alpha = data
                painter.setPen(QPen(_with_alpha(QColor("#64748B"), alpha),
                                    1.25, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(q0, q1)
            elif kind == "axis":
                q0, q1, color = data
                self._draw_arrow(painter, q0, q1, color, width=2.0,
                                 head_len=9.0, head_w=4.4,
                                 alpha=0.95, halo=True)
            elif kind == "bond":
                q0, q1, color, alpha = data
                under = QPen(_with_alpha(QColor("#1F2937"),
                                         0.28 * alpha),
                             5.4, Qt.SolidLine, Qt.RoundCap)
                painter.setPen(under)
                painter.drawLine(q0, q1)
                painter.setPen(QPen(_with_alpha(color, alpha), 3.1,
                                    Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(q0, q1)
            elif kind == "ghost":
                q, r, color, alpha = data
                painter.setPen(QPen(_with_alpha(color, alpha),
                                    max(1.2, r * 0.13),
                                    Qt.SolidLine))
                painter.setBrush(QBrush(_with_alpha(color, alpha * 0.10)))
                painter.drawEllipse(q, r, r)
                painter.setBrush(Qt.NoBrush)
            elif kind == "atom":
                q, r, color, alpha_occ, near = data
                self._draw_sphere(painter, q, r, color, alpha_occ, near)
        # 位移箭头画在最上层保证可见（初值中心 → 精修中心）
        arrow_count = 0
        if view.chk_compare.isChecked() and moved_indices:
            for i in moved_indices:
                atom = atoms[i]
                init_cart = np.asarray(atom["initial_frac"],
                                       dtype=float) @ lattice
                q0, _d0, _s0 = proj.project_one(init_cart)
                q1 = centers[i]
                if (abs(q1.x() - q0.x()) < 1.0
                        and abs(q1.y() - q0.y()) < 1.0):
                    continue
                self._draw_arrow(painter, q0, q1, QColor("#111827"),
                                 width=1.7, head_len=7.0, head_w=3.2,
                                 alpha=0.92, halo=True)
                arrow_count += 1
        # 晶轴标签置顶（白色柔光底 + 深色字）
        if axis_endpoints:
            font = QFont("Sans Serif", 9)
            font.setBold(True)
            painter.setFont(font)
            for q1, color, label in axis_endpoints:
                dx = q1.x() - proj.cx
                dy = q1.y() - proj.cy
                norm = max(float(np.hypot(dx, dy)), 1.0)
                pos = QPointF(q1.x() + dx / norm * 11.0,
                              q1.y() + dy / norm * 11.0)
                rect = painter.fontMetrics().boundingRect(label)
                box = rect.adjusted(-4, -2, 4, 2)
                box.moveCenter(pos.toPoint())
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(255, 255, 255, 205))
                painter.drawRoundedRect(box, 4.0, 4.0)
                painter.setPen(color)
                painter.drawText(box, Qt.AlignCenter, label)
        view._draw_stats = {
            "atoms": len(atoms),
            "bonds": len(scene.get("bonds") or []),
            "ghosts": len(moved_indices),
            "arrows": arrow_count,
            "items": len(items),
        }
        painter.end()

    @staticmethod
    def _draw_sphere(painter, center: QPointF, radius: float,
                     color: QColor, alpha_occ: float, near: float):
        """带高光/边缘暗部的球体（径向渐变），远处略提亮。"""
        r = max(float(radius), 1.0)
        base = _blend(color, QColor("white"), 0.16 * (1.0 - near))
        light = _blend(base, QColor("white"), 0.68)
        bright = _blend(base, QColor("white"), 0.26)
        dark = _blend(base, QColor("black"), 0.40)
        deep = _blend(base, QColor("black"), 0.62)
        fx = center.x() - r * 0.34
        fy = center.y() - r * 0.36
        grad = QRadialGradient(fx, fy, max(r * 1.65, 1.5))
        grad.setColorAt(0.00, _with_alpha(light, alpha_occ))
        grad.setColorAt(0.22, _with_alpha(bright, alpha_occ))
        grad.setColorAt(0.50, _with_alpha(base, alpha_occ))
        grad.setColorAt(0.80, _with_alpha(dark, alpha_occ))
        grad.setColorAt(1.00, _with_alpha(deep, alpha_occ))
        painter.setBrush(QBrush(grad))
        outline = _blend(base, QColor("black"), 0.55)
        pen_width = max(0.8, r * 0.055)
        painter.setPen(QPen(_with_alpha(outline, 0.75 * alpha_occ),
                            pen_width))
        painter.drawEllipse(center, r, r)
        # 小高光点：增强立体感
        if r >= 4.0:
            glint = QRadialGradient(center.x() - r * 0.34,
                                    center.y() - r * 0.36,
                                    max(r * 0.30, 1.0))
            glint.setColorAt(0.0, QColor(255, 255, 255,
                                         int(210 * alpha_occ)))
            glint.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(glint))
            painter.drawEllipse(QPointF(center.x() - r * 0.34,
                                        center.y() - r * 0.36),
                                r * 0.34, r * 0.34)

    @staticmethod
    def _draw_arrow(painter, p0: QPointF, p1: QPointF, color: QColor,
                    *, width=2.0, head_len=8.0, head_w=4.0,
                    alpha=0.95, halo=False):
        dx = p1.x() - p0.x()
        dy = p1.y() - p0.y()
        length = float(np.hypot(dx, dy))
        if length < 0.5:
            return
        ux, uy = dx / length, dy / length
        px, py = -uy, ux
        head = min(head_len, max(4.0, length * 0.45))
        base = QPointF(p1.x() - ux * head, p1.y() - uy * head)
        poly = QPolygonF([
            p1,
            QPointF(base.x() + px * head_w, base.y() + py * head_w),
            QPointF(base.x() - px * head_w, base.y() - py * head_w),
        ])
        if halo:
            halo_pen = QPen(QColor(255, 255, 255, int(190 * alpha)),
                            width + 2.4, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(halo_pen)
            painter.drawLine(p0, base)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, int(190 * alpha)))
            painter.drawPolygon(poly)
        painter.setPen(QPen(_with_alpha(color, alpha), width,
                            Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(p0, base)
        painter.setPen(Qt.NoPen)
        painter.setBrush(_with_alpha(color, alpha))
        painter.drawPolygon(poly)
