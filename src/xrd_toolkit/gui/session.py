"""工作区续接（2026-12-02 起，2026-12-07 扩到 v2）：关窗存 session.json。

v1 存"能重建界面"的东西，不存像素/缓存：

  * 当前项目配置名 + 当前几何配置；
  * 文件栏里的原始数据 / 外部 1D 曲线（路径、显示名、来源类型、键）+ 勾选；
  * 当前分析页、参数面板各控件值、裁剪清单、锚点、空扫曲线；
  * 已打开的图面板（视图 + 条目身份 + 位置），最多恢复 12 张。

v2 追加工作台结果（2026-12-07）：

  * 物相：当前曲线、相库/元素/手动峰位 + 候选表（PhaseRow）与观测峰；
  * 精修：当前曲线/CIF/额外相/选项 + 完整 FitResult（曲线数组 + 参数表）
    和报告文字，以及最近 10 条历次精修轻量快照（重启后仍可对比）；
  * 序列批处理：PhaseSet（CIF 路径重建）、逐帧结果行、表格列、四视图
    外观；单帧拟合曲线不存（双击某帧仍会提示"没有拟合结果"）。

工作台结果只做**显示恢复**，启动时不重跑任何拟合/筛相；CIF 或曲线文件
不在时跳过对应部分并写日志。产物条目由文件栏按缓存/台账自动重建，不
单独存。session 只由真正的 `main()` 入口写（`window._session_enabled`），
测试/脚本调 create_window 不会碰用户文件。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QInputDialog, QMessageBox)

from xrd_toolkit import paths
from xrd_toolkit.gui import sources as gui_sources
from xrd_toolkit.gui.files.groups import refresh_product_groups
from xrd_toolkit.gui.files.selection import (
    _refresh_file_label, _sync_current_to_checks, _sync_group_states,
    _sync_select_label)

SESSION_VERSION = 2
MAX_RESTORE_PANELS = 12
_RAW_KINDS = (gui_sources.RAW, gui_sources.CURVE)
_WORKBENCH_LABELS = {"phase": "物相", "refine": "精修",
                     "insitu": "序列批处理"}


def session_path() -> Path:
    raw = os.environ.get("XRD_SESSION")
    if raw:
        return Path(raw).expanduser()
    return Path(paths.OUTPUTS_DIR) / "session.json"


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _active_workbench(window) -> str:
    """当前打开的工作台名（phase/refine/insitu）；没有返回空串。"""
    for attr, name in (("_phase_active", "phase"),
                       ("_refine_active", "refine"),
                       ("_insitu_active", "insitu")):
        if getattr(window, attr, False):
            return name
    return ""


# ── 物相工作台快照 ──────────────────────────────────────────
def _phase_row_to_dict(row) -> dict:
    return {
        "path": str(row.path),
        "score": float(row.score),
        "scale": float(row.scale),
        "coverage": float(row.coverage),
        "purity": float(row.purity),
        "tth": _jsonable(row.tth),
        "intensity": _jsonable(row.intensity),
        "zero_deg": row.zero_deg,
        "raw_score": float(row.raw_score),
        "chemistry_factor": float(row.chemistry_factor),
        "required_hit": float(row.required_hit),
        "required_total": int(row.required_total),
        "missing": list(row.missing or ()),
        "refined_tth": (None if row.refined_tth is None
                        else _jsonable(row.refined_tth)),
        "refined_intensity": (None if row.refined_intensity is None
                              else _jsonable(row.refined_intensity)),
        "refined_note": str(row.refined_note or ""),
        "note": str(row.note or ""),
    }


def _phase_row_from_dict(data):
    from xrd_toolkit.gui.phase_workbench import PhaseRow
    return PhaseRow(
        path=Path(str(data.get("path") or "")),
        score=float(data.get("score") or 0.0),
        scale=float(data.get("scale") or 1.0),
        coverage=float(data.get("coverage") or 0.0),
        purity=float(data.get("purity") or 0.0),
        tth=np.asarray(data.get("tth") or [], dtype=float),
        intensity=np.asarray(data.get("intensity") or [], dtype=float),
        zero_deg=data.get("zero_deg"),
        raw_score=float(data.get("raw_score") or 0.0),
        chemistry_factor=float(data.get("chemistry_factor") or 1.0),
        required_hit=float(data.get("required_hit") or 1.0),
        required_total=int(data.get("required_total") or 0),
        missing=tuple(data.get("missing") or ()),
        refined_tth=(None if data.get("refined_tth") is None
                     else np.asarray(data["refined_tth"], dtype=float)),
        refined_intensity=(None if data.get("refined_intensity") is None
                           else np.asarray(data["refined_intensity"],
                                           dtype=float)),
        refined_note=str(data.get("refined_note") or ""),
        note=str(data.get("note") or ""),
    )


def _near_row_to_dict(row) -> dict:
    return {
        "name": str(row.name),
        "score": float(row.score),
        "coverage": float(row.coverage),
        "purity": float(row.purity),
        "extra": list(row.extra or ()),
        "raw_score": float(row.raw_score),
    }


def _near_row_from_dict(data):
    from xrd_toolkit.gui.phase_workbench import NearMissRow
    return NearMissRow(
        name=str(data.get("name") or ""),
        score=float(data.get("score") or 0.0),
        coverage=float(data.get("coverage") or 0.0),
        purity=float(data.get("purity") or 0.0),
        extra=tuple(data.get("extra") or ()),
        raw_score=float(data.get("raw_score") or 0.0),
    )


def _snapshot_phase(window):
    editor = getattr(window, "phase_editor", None)
    if editor is None:
        return None
    return {
        "curve_key": str(editor.curve_combo.currentData() or ""),
        "lib_dir": str(getattr(editor, "lib_dir", "") or ""),
        "elements_required": editor.elements_edit.text(),
        "elements_possible": editor.elements_possible_edit.text(),
        "manual_peaks": editor.manual_peaks_edit.text(),
        "zero": editor._zero_used,
        "last_wavelength": editor._last_wavelength,
        "obs_t": _jsonable(editor.obs_t),
        "rows": [_phase_row_to_dict(row) for row in (editor.rows or [])],
        "near": [_near_row_to_dict(row) for row in (editor.near or [])],
        "selected_row": int(editor.table.currentRow()),
    }


# ── 精修工作台快照 ──────────────────────────────────────────
_FIT_ARRAY_FIELDS = ("tth", "y_obs", "y_calc", "residual", "background",
                     "background_coeffs", "peak_intensities",
                     "peak_table_intensities", "peak_tth", "linear_cov")


def _fit_result_to_dict(result) -> dict:
    out = {}
    for name in result.__dataclass_fields__:
        value = getattr(result, name)
        if name == "phase_weights":
            out[name] = ([dict(weight.__dict__) for weight in value]
                         if value else None)
        else:
            out[name] = _jsonable(value)
    return out


def _fit_result_from_dict(data):
    from xrd_toolkit.simulation.fit import FitResult
    from xrd_toolkit.simulation.quantitative import PhaseWeight
    kwargs = {}
    for name in FitResult.__dataclass_fields__:
        if name not in data:
            continue
        value = data[name]
        if name in _FIT_ARRAY_FIELDS and value is not None:
            value = np.asarray(value, dtype=float)
        elif name == "extra_peak_tth" and isinstance(value, dict):
            value = {str(k): np.asarray(v, dtype=float)
                     for k, v in value.items()}
        elif name == "extra_lebail" and isinstance(value, dict):
            value = {
                str(label): {
                    key: (np.asarray(item, dtype=float)
                          if isinstance(item, list) else item)
                    for key, item in (entry or {}).items()}
                for label, entry in value.items()}
        elif name == "phase_weights" and value:
            value = [PhaseWeight(**item) for item in value]
        elif name == "stages" and value:
            value = tuple(tuple(stage) for stage in value)
        elif name == "site_coords" and isinstance(value, dict):
            value = {str(k): tuple(v) for k, v in value.items()}
        kwargs[name] = value
    return FitResult(**kwargs)


def _snapshot_refine(window):
    editor = getattr(window, "refine_editor", None)
    if editor is None:
        return None
    options = {}
    for name in ("chk_cell", "chk_instr", "chk_micro", "chk_b",
                 "chk_lebail", "chk_intensity_poly", "chk_displacement",
                 "chk_fix_instrument", "chk_extra_lebail"):
        widget = getattr(editor, name, None)
        if widget is not None:
            options[name] = bool(widget.isChecked())
    return {
        "curve_key": str(editor.curve_combo.currentData() or ""),
        "cif": str(editor.cif_combo.currentData() or ""),
        "extra_paths": [str(path) for path in editor._extra_phase_paths],
        "extra_options": _jsonable(
            getattr(editor, "_extra_options", {}) or {}),
        "options": options,
        "bg_mode": str(editor.bg_combo.currentData() or ""),
        "bg_window": float(editor.bg_window.value()),
        "result": (_fit_result_to_dict(editor.result)
                   if editor.result is not None else None),
        "history": _jsonable(getattr(editor, "_history", []) or []),
        "meta": _jsonable(editor._fit_meta),
        "note": str(getattr(editor, "_fit_result_note", "") or ""),
        "report": editor.report_view.toPlainText(),
        "last_wavelength": editor._last_wavelength,
    }


# ── 序列批处理快照 ──────────────────────────────────────────
def _snapshot_insitu(window):
    editor = getattr(window, "insitu_editor", None)
    if editor is None:
        return None
    batch = getattr(editor, "batch", None)
    phase_set = (getattr(batch, "phase_set", None)
                 if batch is not None else
                 getattr(editor, "_preview_phase_set", None))
    state = {
        "phase_set": None,
        "scheme_name": str(getattr(editor, "_scheme_name", "") or ""),
        "scheme_adapter": str(getattr(editor, "_scheme_adapter", "") or ""),
        "views": _jsonable(_asdict(editor._scheme_views)),
        "instrument_spec": _jsonable(_asdict(editor._scheme_instrument)),
        "rows": _jsonable(getattr(batch, "rows", []) or []),
        "instrument": _jsonable(getattr(batch, "instrument", {}) or {}),
        "batch_meta": _jsonable(editor._batch_meta),
        "appearances": _jsonable(getattr(editor, "_appearances", [])),
        "frames": [str(path) for path in (editor.frames or [])],
        "use_checked": bool(editor._use_checked),
        "data_dir": (str(editor.data_dir)
                     if getattr(editor, "_data_dir_set", False) else ""),
        "mask": str(editor.mask_path) if editor.mask_path else "",
        "lab6": str(editor.lab6_path) if editor.lab6_path else "",
        "outdir": str(editor.outdir),
        "limit": int(editor.limit.value()),
    }
    if phase_set is not None:
        try:
            from xrd_toolkit.simulation.phase_set import phase_set_to_dict
            state["phase_set"] = phase_set_to_dict(phase_set)
        except (TypeError, ValueError):
            pass
    return state


def _asdict(value):
    if value is None:
        return None
    from dataclasses import asdict
    return asdict(value)


class _RestoredBatch:
    """只供显示恢复的批处理壳：已有 rows/phase_set，不重新拟合。"""

    def __init__(self, phase_set, rows, instrument):
        from xrd_toolkit.simulation.insitu_generic import GenericBatch
        self._columns = GenericBatch.columns
        self.phase_set = phase_set
        self.phases = list(phase_set.phases) if phase_set else []
        self.policy = phase_set.policy if phase_set else None
        self.views = getattr(phase_set, "views", None)
        self.windows = list(getattr(self.views, "peak_windows", []) or [])
        self.instrument = dict(instrument or {})
        self.rows = list(rows or [])
        self.fitted = []
        self.mask = None
        self.outdir = None

    def columns(self):
        return self._columns(self)


def save_session(window, path=None) -> Path:
    """收集当前工作区并原子写入 session 文件。"""
    files = []
    for src in gui_sources.all_sources(window):
        if src.kind not in _RAW_KINDS:
            continue
        item = getattr(src, "item", None)
        files.append({
            "path": str(src.path),
            "display": src.display,
            "kind": src.kind,
            "key": src.key,
            "checked": bool(item is not None
                            and item.checkState(0) == Qt.Checked),
        })
    checked_ids = [gui_sources.source_id(s)
                   for s in gui_sources.checked_sources(window)]
    panels = []
    for key, dock in list(getattr(window, "plot_docks", {}).items()):
        if "|" not in str(key):
            continue                    # 对比/热图是单槽多文件，v1 不恢复
        view, sid = str(key).split("|", 1)
        rect = dock.geometry().getRect()
        panels.append({"key": str(key), "view": view, "source_id": sid,
                       "title": dock.windowTitle(),
                       "geometry": [int(x) for x in rect],
                       "maximized": bool(dock.isMaximized())})
    workbench = _active_workbench(window)
    data = {
        "schema": SESSION_VERSION,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "preset_name": getattr(window, "preset_name", None),
        "config_name": getattr(window, "config_name", None),
        "page": getattr(window, "_last_entrance", None),
        "files": files,
        "checked_ids": checked_ids,
        "panels": panels,
        "params": _jsonable(_snapshot_params(window)),
        "cut_list": _jsonable(getattr(window, "cut_list", [])),
        "bg_anchors": _jsonable(getattr(window, "bg_anchors", {})),
        "bg_blank": _jsonable(getattr(window, "bg_blank", None)),
        "dock_intent": dict(getattr(window, "_dock_intent", {})),
        "open_workbench": workbench,
        "phase_state": _snapshot_phase(window),
        "refine_state": _snapshot_refine(window),
        "insitu_state": _snapshot_insitu(window),
    }
    target = Path(path or session_path())
    if not files and not panels and not workbench:
        # 空工作区没有续接价值；顺手清掉旧 session，免得下次弹个空任务
        target.unlink(missing_ok=True)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    os.replace(tmp, target)
    return target


def load_session(path=None):
    """读 session；没有/坏了/版本不认识 → None。"""
    target = Path(path or session_path())
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    # v2 兼容旧 v1：v1 没有工作台字段，恢复时按"没有"处理。
    if int(data.get("schema") or 0) not in (1, SESSION_VERSION):
        return None
    if not isinstance(data.get("files"), list):
        return None
    return data


def _snapshot_params(window):
    from xrd_toolkit.gui.state.snapshots import _snapshot_params as snap
    return snap(window)


def _restore_params(window, saved) -> None:
    if not isinstance(saved, dict):
        return
    for name, value in saved.items():
        widget = getattr(window, "params", {}).get(name)
        if widget is None:
            continue
        widget.blockSignals(True)
        try:
            if isinstance(widget, QCheckBox):
                widget.setChecked(bool(value))
            elif isinstance(widget, QComboBox):
                idx = widget.findData(value)
                if idx >= 0:
                    widget.setCurrentIndex(idx)
            elif value is not None:
                widget.setValue(value)
        except (TypeError, ValueError):
            pass
        finally:
            widget.blockSignals(False)


def _restore_bg_blank(window, saved) -> None:
    if not isinstance(saved, dict) or not saved.get("path"):
        window.bg_blank = None
        return
    blank = dict(saved)
    for key in ("tth", "intensity"):
        if isinstance(blank.get(key), list):
            blank[key] = np.asarray(blank[key], dtype=float)
    if isinstance(blank.get("geom_sig"), list):
        blank["geom_sig"] = tuple(blank["geom_sig"])
    window.bg_blank = blank


def _restore_phase(window, state) -> bool:
    """恢复物相工作台：曲线/相库/元素/手动峰 + 候选表，不重跑筛相。"""
    from xrd_toolkit.gui.app import _enter_phase_mode
    _enter_phase_mode(window)
    editor = getattr(window, "phase_editor", None)
    if editor is None:
        return False
    lib = str(state.get("lib_dir") or "")
    if lib and Path(lib).expanduser().is_dir():
        editor.lib_dir = Path(lib).expanduser()
        editor._refresh_lib_label()
    # 先换曲线：下拉信号会清手动峰位/上一条谱的结果，再填回保存值
    key = str(state.get("curve_key") or "")
    if key:
        idx = editor.curve_combo.findData(key)
        if idx >= 0:
            editor.curve_combo.setCurrentIndex(idx)
    editor.elements_edit.setText(str(state.get("elements_required") or ""))
    editor.elements_possible_edit.setText(
        str(state.get("elements_possible") or ""))
    editor.manual_peaks_edit.setText(str(state.get("manual_peaks") or ""))
    editor._last_wavelength = state.get("last_wavelength")
    rows = [_phase_row_from_dict(item) for item in (state.get("rows") or [])]
    near = [_near_row_from_dict(item) for item in (state.get("near") or [])]
    obs_t = np.asarray(state.get("obs_t") or [], dtype=float)
    if not rows:
        return False
    editor._on_screen_done(
        obs_t, rows, float(state.get("zero") or 0.0), near, restored=True)
    row = int(state.get("selected_row") or -1)
    if 0 <= row < editor.table.rowCount():
        editor.table.selectRow(row)
    return True


def _restore_refine(window, state) -> bool:
    """恢复精修工作台：曲线/CIF/额外相/选项 + FitResult 曲线与参数表。"""
    from xrd_toolkit.gui.app import _enter_refine_mode
    _enter_refine_mode(window)
    editor = getattr(window, "refine_editor", None)
    if editor is None:
        return False
    key = str(state.get("curve_key") or "")
    if key:
        idx = editor.curve_combo.findData(key)
        if idx >= 0:
            editor.curve_combo.setCurrentIndex(idx)
    cif = str(state.get("cif") or "")
    if cif:
        from xrd_toolkit.gui.refine_workbench import _combo_cif_index
        idx = _combo_cif_index(editor.cif_combo, cif)
        if idx >= 0:
            editor.cif_combo.setCurrentIndex(idx)
    for path in state.get("extra_paths") or []:
        if Path(str(path)).is_file():
            editor.add_extra_phase(path)
    extra_options = state.get("extra_options") or {}
    if isinstance(extra_options, dict):
        editor._extra_options = {
            str(key): dict(value) for key, value in extra_options.items()
            if isinstance(value, dict)}
    options = state.get("options") or {}
    for name, value in options.items():
        widget = getattr(editor, name, None)
        if isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
    bg_mode = str(state.get("bg_mode") or "")
    if bg_mode:
        idx = editor.bg_combo.findData(bg_mode)
        if idx >= 0:
            editor.bg_combo.setCurrentIndex(idx)
    try:
        editor.bg_window.setValue(float(state.get("bg_window") or 0.0))
    except (TypeError, ValueError):
        pass
    if hasattr(editor, "_restore_history"):
        editor._restore_history(state.get("history") or [])
    result_data = state.get("result")
    if not result_data:
        return False
    result = _fit_result_from_dict(result_data)
    meta = state.get("meta") or {}
    editor._last_wavelength = (state.get("last_wavelength")
                               or meta.get("wavelength"))
    # 恢复当前结果显示不是一次新精修：不要重复追加进历次记录。
    editor._on_fit_done(result, str(state.get("note") or ""), meta,
                        record=False)
    report = str(state.get("report") or "")
    if report:
        editor.report_view.setPlainText(report)
    editor._set_status("已恢复上次精修结果")
    return True


def _restore_insitu(window, state) -> bool:
    """恢复序列批处理：PhaseSet + 逐帧结果行 + 表格列 + 趋势/汇总图。"""
    from xrd_toolkit.gui.app import _enter_insitu_mode
    from xrd_toolkit.gui.panel_state import _log
    _enter_insitu_mode(window)
    editor = getattr(window, "insitu_editor", None)
    if editor is None:
        return False
    from xrd_toolkit.simulation.phase_set import phase_set_from_dict
    from xrd_toolkit.gui.insitu_workbench import compact_table_columns
    phase_set = None
    data = state.get("phase_set")
    if isinstance(data, dict):
        try:
            phase_set = phase_set_from_dict(data)
        except (OSError, ValueError, TypeError) as err:
            _log(window, f"上次批处理的相表恢复失败：{err}")
    if phase_set is None:
        return False
    editor._scheme_name = str(state.get("scheme_name") or phase_set.name)
    editor._scheme_adapter = str(state.get("scheme_adapter")
                                 or phase_set.adapter)
    editor._scheme_views = phase_set.views
    editor._scheme_instrument = phase_set.instrument
    editor._preview_phase_set = phase_set
    editor._sync_fraction_mode_combo()
    rows = list(state.get("rows") or [])
    batch = _RestoredBatch(phase_set, rows, state.get("instrument") or {})
    editor.batch = batch
    editor._batch_meta = state.get("batch_meta")
    try:
        editor.limit.setValue(int(state.get("limit") or 0))
    except (TypeError, ValueError):
        pass
    editor.frames = [Path(str(p)) for p in (state.get("frames") or [])
                     if Path(str(p)).is_file()]
    editor._use_checked = bool(state.get("use_checked"))
    editor._checked_frames = (list(editor.frames)
                              if editor._use_checked else [])
    data_dir = str(state.get("data_dir") or "")
    editor._data_dir_set = bool(data_dir)
    if data_dir:
        editor.data_dir = Path(data_dir).expanduser()
    mask = str(state.get("mask") or "")
    editor.mask_path = (Path(mask).expanduser()
                        if mask and Path(mask).expanduser().is_file()
                        else None)
    lab6 = str(state.get("lab6") or "")
    editor.lab6_path = (Path(lab6).expanduser()
                        if lab6 and Path(lab6).expanduser().is_file()
                        else None)
    outdir = str(state.get("outdir") or "")
    if outdir:
        editor.outdir = Path(outdir).expanduser()
    appearances = state.get("appearances")
    if isinstance(appearances, list) and appearances:
        # 旧 session 只有 4 份外观：补到 5 份（结构页 2026-12-12 起独立）
        restored = list(appearances[:5])
        while len(restored) < 5:
            restored.append({})
        editor._appearances = restored
    else:
        editor._appearances = [{}, {}, {}, {}, {}]
    editor._refresh_data_label()
    all_keys = list(batch.columns())
    wanted = list(getattr(phase_set.views, "table_columns", ()) or ())
    scheme_keys = [key for key in wanted if key in all_keys]
    auto = ([] if scheme_keys
            else compact_table_columns(all_keys, phase_set.phases))
    editor._all_keys = all_keys
    editor._compact_keys = scheme_keys or auto
    editor._auto_compact = bool(auto)
    editor._show_all_columns = False
    editor.table.setRowCount(0)
    editor._set_table_columns(editor._compact_keys or all_keys,
                              compact=editor._auto_compact)
    for row in rows:
        editor._append_row(row)
    editor._mi_rows = None
    editor._mi_len = -1
    editor._refresh_instrument_label()
    editor._draw_trends()
    editor._draw_summary()
    editor._draw_model_independent()
    editor._draw_structure()
    editor.save_btn.setEnabled(bool(rows))
    editor.copy_report_btn.setEnabled(bool(rows))
    editor.view_tabs.setCurrentIndex(0)
    editor._set_status(f"已恢复上次批处理结果（{len(rows)} 帧）")
    return True


def _restore_workbench(window, data) -> str:
    """按 session 里的 open_workbench 重开对应工作台并填结果。"""
    from xrd_toolkit.gui.panel_state import _log
    name = str(data.get("open_workbench") or "")
    if not name:
        return ""
    state = data.get(f"{name}_state")
    if not isinstance(state, dict):
        return ""
    restorers = {"phase": _restore_phase,
                 "refine": _restore_refine,
                 "insitu": _restore_insitu}
    restore = restorers.get(name)
    if restore is None:
        return ""
    try:
        if restore(window, state):
            label = _WORKBENCH_LABELS.get(name, name)
            _log(window, f"已恢复上次{label}工作台结果")
            return name
    except Exception as err:                     # noqa: BLE001
        _log(window, f"恢复上次{_WORKBENCH_LABELS.get(name, name)}工作台"
                     f"失败：{err}")
    return ""


def restore_session(window, data) -> dict:
    """按 session 重建文件栏/参数/页面/面板；返回摘要（也写日志）。"""
    from xrd_toolkit.gui.panel_state import _log, set_geometry

    summary = {"files": 0, "checked": 0, "panels": 0, "missing": 0,
               "page": None, "workbench": ""}
    preset_name = str(data.get("preset_name") or "")
    if preset_name:
        from xrd_toolkit.gui.preset_ops import apply_preset
        from xrd_toolkit.presets import preset_names
        if preset_name in preset_names():
            apply_preset(window, preset_name, persist=False)
        else:
            _log(window, f"上次任务里的项目配置「{preset_name}」已不存在，"
                         "按当前项目配置继续")
    config_name = str(data.get("config_name") or "")
    if config_name and config_name != getattr(window, "config_name", ""):
        try:
            set_geometry(window, config_name)
            from xrd_toolkit.gui.preset_ops import refresh_preset_combo
            refresh_preset_combo(window)
        except Exception:                        # noqa: BLE001
            _log(window, f"上次任务的几何 {config_name} 不可用，保持当前几何")

    wanted = []
    for entry in data.get("files") or []:
        path = Path(str(entry.get("path") or "")).expanduser()
        if not path.is_file():
            summary["missing"] += 1
            continue
        wanted.append({**entry, "path": str(path)})
    if wanted:
        window.add_files([str(e["path"]) for e in wanted],
                         skip_duplicates=True)
        refresh_product_groups(window)
        summary["files"] = len(wanted)

    checked = set(str(x) for x in (data.get("checked_ids") or []))
    by_id = {gui_sources.source_id(src): src
             for src in gui_sources.all_sources(window)}
    tree = window.file_list
    prev = tree.blockSignals(True)
    try:
        for sid, src in by_id.items():
            item = getattr(src, "item", None)
            if item is None:
                continue
            item.setCheckState(
                0, Qt.Checked if sid in checked else Qt.Unchecked)
    finally:
        tree.blockSignals(prev)
    _sync_group_states(window)
    _sync_current_to_checks(window)
    _refresh_file_label(window)
    _sync_select_label(window)
    summary["checked"] = sum(1 for s in gui_sources.all_sources(window)
                             if getattr(s, "item", None) is not None
                             and s.item.checkState(0) == Qt.Checked)

    _restore_params(window, data.get("params"))
    window.cut_list = [tuple(x) for x in (data.get("cut_list") or [])]
    window.bg_anchors = {str(k): [tuple(p) for p in (v or [])]
                         for k, v in (data.get("bg_anchors") or {}).items()}
    _restore_bg_blank(window, data.get("bg_blank"))
    # 处理页的清单/锚点计数标签从 window 属性派生：恢复完要补一次刷新
    from xrd_toolkit.gui.param_dock.pages import _sync_cut_label
    _sync_cut_label(window)
    refresh_anchors = getattr(window, "_bg_count_refresh", None)
    if callable(refresh_anchors):
        refresh_anchors(window)

    page = str(data.get("page") or "")
    if (page and page != "校准"
            and page in getattr(window, "entrance_buttons", {})):
        from xrd_toolkit.gui.app import _switch_entrance
        # 程序调用不是"用户点击"：先把按钮点亮，否则 _switch_entrance
        # 会把"按钮没亮"误判成"再点一次退出"，反而清空入口。
        window.entrance_buttons[page].setChecked(True)
        _switch_entrance(window, page)
        summary["page"] = page

    panels = [p for p in (data.get("panels") or [])
              if isinstance(p, dict) and p.get("source_id")]
    for panel in panels[:MAX_RESTORE_PANELS]:
        src = by_id.get(str(panel["source_id"]))
        if src is None:
            continue
        view = str(panel.get("view") or "1D")
        try:
            key = window.open_view_source(src, view)
        except Exception as err:                 # noqa: BLE001
            _log(window, f"恢复面板失败：{panel.get('title') or view}"
                         f"（{err}）")
            continue
        dock = getattr(window, "plot_docks", {}).get(key)
        if dock is None:
            continue
        rect = panel.get("geometry") or []
        if len(rect) == 4:
            dock.setGeometry(*[int(x) for x in rect])
        if panel.get("maximized"):
            dock.showMaximized()
        summary["panels"] += 1
    if callable(refresh_anchors):
        refresh_anchors(window)    # 面板恢复后有了焦点，锚点范围才有意义

    summary["workbench"] = _restore_workbench(window, data)
    extra = ""
    if summary["workbench"]:
        extra = ("；" + _WORKBENCH_LABELS.get(summary["workbench"],
                                              summary["workbench"])
                 + "工作台已恢复")
    _log(window, f"继续上次任务：{summary['files']} 个文件、"
                 f"{summary['checked']} 条勾选、{summary['panels']} 张图"
                 + (f"；{summary['missing']} 条缺文件已跳过"
                    if summary["missing"] else "")
                 + extra)
    return summary


def _summary_text(data) -> str:
    files = len(data.get("files") or [])
    page = data.get("page") or "未选页"
    workbench = _WORKBENCH_LABELS.get(str(data.get("open_workbench") or ""))
    tail = f"\n工作台：{workbench}（结果会一起恢复）" if workbench else ""
    return (f"上次保存：{data.get('saved_at') or '未知时间'}\n"
            f"项目配置：{data.get('preset_name') or '—'}\n"
            f"文件：{files} 个；页面：{page}{tail}")


def offer_resume(window) -> None:
    """启动时问：继续上次任务 / 选择项目配置 / 新建空白。

    有 session 时三项都给；没有 session 时也给「选择项目配置 / 新建空白」，
    方便新用户直接从已存项目配置开始。只由 `main()` 调用。
    """
    data = load_session()
    has_session = data is not None
    box = QMessageBox(window)
    if has_session:
        box.setWindowTitle("继续上次任务")
        box.setText(_summary_text(data))
        box.setInformativeText("「继续上次任务」会恢复文件栏、勾选、页面、"
                               "上次开着的图（最多 12 张），以及物相/精修/"
                               "批处理工作台的结果（不重跑计算）。")
    else:
        box.setWindowTitle("开始工作")
        box.setText("没有上次任务记录。")
        box.setInformativeText("可从已保存项目配置开始（一并切换几何/相库/目录），"
                               "或新建空白工作区。")
    btn_resume = None
    if has_session:
        btn_resume = box.addButton("继续上次任务", QMessageBox.AcceptRole)
    btn_scheme = box.addButton("选择项目配置…", QMessageBox.ActionRole)
    btn_new = box.addButton("新建空白", QMessageBox.RejectRole)
    box.setDefaultButton(btn_resume or btn_scheme)
    box.exec()
    clicked = box.clickedButton()
    if btn_resume is not None and clicked is btn_resume:
        restore_session(window, data)
        return
    if clicked is btn_scheme:
        from xrd_toolkit.gui.preset_ops import apply_preset
        from xrd_toolkit.presets import preset_names
        names = preset_names()
        if not names:
            return
        name, ok = QInputDialog.getItem(
            window, "选择项目配置", "选择启动后使用的项目配置：", names, 0, False)
        if ok and name:
            apply_preset(window, name, persist=True)
        return
    if clicked is btn_new:
        return
