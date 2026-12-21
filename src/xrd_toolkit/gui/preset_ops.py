"""几何管理与旧项目方案迁移（2026-12-21 C 方案）。

旧版「项目配置（方案）」把几何、相库、样品元素、第二相、处理设置、
批处理目录、掩膜工程、精修配方捆在一起，并支持一键切换；现在改为
各页各管各的，主界面只保留几何（含管理几何 / 导入 .poni）。

本模块只留两件事：
  * `GeometryManagerDialog`：管理几何条目（编辑 / 加载 .poni / 保存
    .poni / 删除 / 设为当前）；
  * `import_legacy_preset_dialog` / `apply_preset`：把旧
    `presets_user.json`（或内置示例）里的值一次性分发到各页自己的设置，
    供老用户迁移；不再保留常驻的项目配置入口或一键切换。
"""
import hashlib
import json
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
    QMessageBox, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from xrd_toolkit import config, paths
from xrd_toolkit.config import CONFIGS, entry_display
from xrd_toolkit.gui import dialog_style, theme
from xrd_toolkit.gui.config_ops import (
    _delete_config, _edit_entry, _import_poni, _save_poni,
    _sync_del_config_btn)
from xrd_toolkit.gui.panel_state import _log
from xrd_toolkit.gui.tasks import user_error_text


class GeometryManagerDialog(QDialog):
    """[管理几何…]：管理几何条目（编辑/导入 .poni/导出/删除/设为当前）。"""

    def __init__(self, window):
        super().__init__(window)
        dialog_style.prepare_dialog(self, title="管理几何", modal=True)
        self.setMinimumSize(520, 250)
        self.window = window
        window._geom_manager = self
        self._loading = False

        root = QVBoxLayout(self)
        hint = QLabel(
            "管理当前几何条目：选择条目后可编辑参数、加载或导出 .poni、"
            "删除用户条目。切换到某条几何请用「设为当前」或关闭后在外层"
            "「几何」下拉选择。\n"
            "旧版「项目配置」已拆分为各页自己的设置；如以前保存过项目"
            "方案，可用下方 [导入旧项目方案…] 把其中的值导进各页。")
        hint.setWordWrap(True)
        theme.hint(hint)
        root.addWidget(hint)

        geom_box = QGroupBox("几何条目")
        gl = QVBoxLayout(geom_box)
        geom_row = QHBoxLayout()
        geom_row.addWidget(QLabel("条目"))
        self.geom_combo = QComboBox()
        self.geom_combo.setObjectName("geom_manager_combo")
        self.geom_combo.setSizePolicy(QSizePolicy.Ignored,
                                      QSizePolicy.Preferred)
        self.geom_combo.currentIndexChanged.connect(self._on_geom_changed)
        geom_row.addWidget(self.geom_combo, 1)
        gl.addLayout(geom_row)
        geom_btns = QHBoxLayout()
        self.geom_edit_btn = QPushButton("编辑…")
        self.geom_edit_btn.clicked.connect(self._edit_geometry)
        self.geom_load_btn = QPushButton("加载 .poni…")
        self.geom_load_btn.clicked.connect(self._load_geometry)
        self.geom_save_btn = QPushButton("保存 .poni…")
        theme.style_save_button(self.geom_save_btn)
        self.geom_save_btn.clicked.connect(self._save_geometry)
        self.geom_del_btn = QPushButton("删除")
        self.geom_del_btn.setObjectName("del_config_btn")
        self.geom_del_btn.clicked.connect(self._delete_geometry)
        window.del_config_btn = self.geom_del_btn   # _sync_del_config_btn 共用
        for btn in (self.geom_edit_btn, self.geom_load_btn,
                    self.geom_save_btn, self.geom_del_btn):
            geom_btns.addWidget(btn, 1)
        gl.addLayout(geom_btns)
        root.addWidget(geom_box)

        self.legacy_btn = QPushButton("导入旧项目方案…")
        self.legacy_btn.setToolTip(
            "从旧版项目配置（方案）读取一份并导入到当前各页的设置；"
            "旧版的一键切换不会再保留")
        self.legacy_btn.clicked.connect(
            lambda: import_legacy_preset_dialog(self.window, parent=self))
        self.use_btn, self.close_btn = dialog_style.footer(
            self, root, accept_text="设为当前", cancel_text="关闭",
            on_accept=self._use_selected, extra_buttons=(self.legacy_btn,))

        self.refresh_geometry_combo(
            str(getattr(window, "config_name", "") or ""))

    # ── 几何条目 ────────────────────────────────────────────
    def refresh_geometry_combo(self, select_key=None) -> None:
        """重建几何下拉（注册表变化后刷新）。"""
        combo = getattr(self, "geom_combo", None)
        if combo is None:
            return
        if select_key is None:
            select_key = combo.currentData()
        self._loading = True
        combo.blockSignals(True)
        combo.clear()
        for name, entry in CONFIGS.items():
            combo.addItem(entry_display(name, entry), name)
            tip = entry["label"]
            if "residual_deg" in entry:
                tip += f"（残差 {entry['residual_deg']:.4f}°）"
            combo.setItemData(combo.count() - 1, tip, Qt.ToolTipRole)
        idx = combo.findData(select_key) if select_key else 0
        if idx < 0:
            idx = 0
        combo.setCurrentIndex(idx)
        combo.blockSignals(False)
        self._loading = False
        self._on_geom_changed()

    def _geom_key(self):
        combo = getattr(self, "geom_combo", None)
        return combo.currentData() if combo is not None else None

    def _on_geom_changed(self, *_a) -> None:
        if self._loading:
            return
        key = self._geom_key()
        _sync_del_config_btn(self.window, key=key)
        self.geom_save_btn.setToolTip(f"把「{key}」的几何导出成 .poni")

    def _edit_geometry(self) -> None:
        key = self._geom_key()
        if key and _edit_entry(self.window, key):
            self.refresh_geometry_combo(key)

    def _load_geometry(self) -> None:
        _import_poni(self.window, apply_now=False)

    def _save_geometry(self) -> None:
        key = self._geom_key()
        if key:
            _save_poni(self.window, key=key)

    def _delete_geometry(self) -> None:
        key = self._geom_key()
        if key:
            _delete_config(self.window, key=key)
            if key in CONFIGS:
                # 用户取消确认 / 没删成：保持管理页当前选中的条目不变
                self.refresh_geometry_combo(key)
            else:
                # 删除后回到当前实际几何（删的是当前条目时 _delete_config
                # 已切回默认；删的是别的条目时保持当前几何）
                self.refresh_geometry_combo(
                    str(getattr(self.window, "config_name", "") or ""))

    def _use_selected(self) -> None:
        key = self._geom_key()
        if key:
            from xrd_toolkit.gui.panel_state import set_geometry
            set_geometry(self.window, key)
        self.accept()

    def closeEvent(self, event):
        self._detach()
        super().closeEvent(event)

    def done(self, result):
        self._detach()
        super().done(result)

    def _detach(self):
        if getattr(self.window, "_geom_manager", None) is self:
            self.window._geom_manager = None
        if getattr(self.window, "del_config_btn", None) is self.geom_del_btn:
            self.window.del_config_btn = None


def open_geometry_manager(window) -> None:
    """[管理几何…] 入口。"""
    GeometryManagerDialog(window).exec()


# ── 旧项目方案导入（迁移） ───────────────────────────────────
def _legacy_phase_defaults(preset: dict) -> dict:
    required = preset.get("sample_elements_required")
    possible = preset.get("sample_elements_possible")
    if required is None and possible is None:
        required = preset.get("sample_elements") or ""
        possible = ""
    return {
        "phase_library": str(preset.get("phase_library") or ""),
        "required": str(required or ""),
        "possible": str(possible or ""),
        "second_phase_cif": str(preset.get("second_phase_cif") or ""),
    }


def _legacy_refine_defaults(preset: dict) -> dict:
    return {
        "phase_library": str(preset.get("phase_library") or ""),
        "recipe": preset.get("refine_recipe")
        if isinstance(preset.get("refine_recipe"), dict) else None,
    }


def _legacy_insitu_defaults(preset: dict) -> dict:
    return {
        "insitu_dir": str(preset.get("insitu_dir") or ""),
        "mask": str(preset.get("insitu_mask_name") or ""),
        "geometry": str(preset.get("geometry") or ""),
    }


def _store_legacy_processing(window, recipe, name: str) -> str:
    """旧方案的处理设置：有编辑对象就当场套用，否则存成 JSON 让用户载入。"""
    try:
        from xrd_toolkit.services import recipes
        snap = recipes.normalize(recipe)
        if not recipes.is_meaningful(snap):
            return ""
    except Exception:                             # noqa: BLE001
        return ""
    dock = window.plot_docks.get(getattr(window, "focus_panel", None))
    path = getattr(dock, "panel_file", None)
    if dock is not None and path is not None:
        try:
            from xrd_toolkit.gui.param_dock.helpers import (
                apply_processing_recipe_to_focus)
            if apply_processing_recipe_to_focus(window, snap):
                return "已套用到当前图"
        except Exception:                         # noqa: BLE001
            pass
    safe = re.sub(r"[^0-9A-Za-z_]+", "_", name).strip("_") or "old"
    # 旧方案名可能是中文/符号：只留 ASCII 会撞成同一个 safe（如都变 old），
    # 拼上名字的稳定短哈希，保证不同旧方案的导出文件不互相覆盖。
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    out = paths.OUTPUTS_DIR / f"legacy_processing_{safe}_{digest}.json"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"processing": snap}, ensure_ascii=False,
                                  indent=2), encoding="utf-8")
    except OSError as err:                         # noqa: BLE001
        return f"保存失败（{user_error_text(err)}）"
    # 让处理页底部那行直接显示刚导出的文件，用户不需要翻日志找路径
    window._processing_recipe_path = out
    sync = getattr(window, "_proc_recipe_rows_sync", None)
    if callable(sync):
        try:
            sync()
        except Exception:                         # noqa: BLE001
            pass
    return str(out)


def apply_preset(window, name, *, persist=True) -> bool:
    """把一份旧版项目方案的值分发到各页自己的设置（迁移用，无 UI 入口）。

    不再保留 window.preset / 一键切换；每个字段只导入它所属的页面：
    几何 → 当前几何；相库/元素/第二相 → 物相页；精修配方/相库 → 精修页；
    帧目录/掩膜 → 序列批处理页；掩膜工程 → 掩膜工作台；处理设置 →
    当前编辑对象或存成 JSON 文件。
    """
    from xrd_toolkit.presets import get_preset, raw_preset
    name = str(name)
    if not name or raw_preset(name) is None:
        # get_preset 对未知名字会退回内置实验室方案；迁移入口必须拒绝，
        # 否则一个写错/已删的旧方案名会被当成成功导入并悄悄换掉几何。
        return False
    try:
        preset = get_preset(name)
    except Exception:                             # noqa: BLE001
        return False
    if not isinstance(preset, dict):
        return False
    for warning in preset.get("warnings") or []:
        _log(window, f"旧项目方案提示：{warning}")
    geom_key = str(preset.get("geometry") or "")
    if geom_key:
        if geom_key in CONFIGS:
            from xrd_toolkit.gui.panel_state import set_geometry
            set_geometry(window, geom_key)
        else:
            _log(window, f"旧方案「{name}」的几何 {geom_key} 不存在，保持当前几何")

    phase_defaults = _legacy_phase_defaults(preset)
    phase = getattr(window, "phase_editor", None)
    if phase is not None:
        phase.apply_legacy_defaults(phase_defaults)
    else:
        window._legacy_phase_defaults = phase_defaults

    refine_defaults = _legacy_refine_defaults(preset)
    refine = getattr(window, "refine_editor", None)
    if refine is not None:
        refine.apply_legacy_defaults(refine_defaults)
    else:
        window._legacy_refine_defaults = refine_defaults

    insitu_defaults = _legacy_insitu_defaults(preset)
    insitu = getattr(window, "insitu_editor", None)
    if insitu is not None:
        insitu.apply_legacy_defaults(insitu_defaults)
    else:
        window._legacy_insitu_defaults = insitu_defaults

    mask = getattr(window, "mask_editor", None)
    if mask is not None and hasattr(mask, "apply_legacy_mask_recipe"):
        mask.apply_legacy_mask_recipe(preset)
    else:
        window._legacy_mask_preset = preset

    notes = []
    proc = preset.get("processing")
    if isinstance(proc, dict):
        got = _store_legacy_processing(window, proc, str(name))
        if got:
            notes.append(f"处理设置：{got}")
    raw_mask = str(preset.get("mask_recipe") or "").strip()
    if raw_mask:
        notes.append(f"掩膜工程：{raw_mask}")
    tail = ("；" + "；".join(notes)) if notes else ""
    _log(window, f"已导入旧项目方案「{name}」到各页设置{tail}")
    return True


def import_legacy_preset_dialog(window, parent=None) -> None:
    """[导入旧项目方案…]：从旧 presets_user.json / 内置示例选一份导入。"""
    from xrd_toolkit.presets import is_builtin, preset_names
    names = list(preset_names())
    if not names:
        QMessageBox.information(parent or window, "导入旧项目方案",
                                "没有可导入的旧项目方案。")
        return
    labels = [f"{n}（内置示例）" if is_builtin(n) else n for n in names]
    label, ok = QInputDialog.getItem(
        parent or window, "导入旧项目方案",
        "选择旧版项目方案（只导入其值到各页设置，不保留一键切换）：",
        labels, 0, False)
    if not ok or label not in labels:
        return
    name = names[labels.index(label)]
    if apply_preset(window, name, persist=False):
        # 旧方案可能带了别的几何并已切换当前几何；管理窗口的下拉跟着
        # 同步到当前几何，避免关闭前还显示旧选中、再点 [设为当前] 又切回去。
        manager = getattr(window, "_geom_manager", None)
        refresh = getattr(manager, "refresh_geometry_combo", None)
        if callable(refresh):
            refresh(str(getattr(window, "config_name", "") or ""))
        QMessageBox.information(
            parent or window, "导入旧项目方案",
            f"已把旧方案「{name}」的值导入到几何与各页设置。")
