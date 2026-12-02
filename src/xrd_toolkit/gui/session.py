"""工作区续接（2026-12-02）：关窗存一份 session.json，下次启动可继续。

v1 存"能重建界面"的东西，不存像素/缓存：

  * 当前方案名 + 当前几何配置；
  * 文件栏里的原始数据 / 外部 1D 曲线（路径、显示名、来源类型、键）+ 勾选；
  * 当前分析页、参数面板各控件值、裁剪清单、锚点、空扫曲线；
  * 已打开的图面板（视图 + 条目身份 + 位置），最多恢复 12 张。

产物条目由文件栏按缓存/台账自动重建，不单独存；物相/精修/批处理工作台
的相表和运行状态 v1 不恢复（避免启动时重跑/半状态）。session 只由真正
的 `main()` 入口写（`window._session_enabled`），测试/脚本调 create_window
不会碰用户文件。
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

SESSION_VERSION = 1
MAX_RESTORE_PANELS = 12
_RAW_KINDS = (gui_sources.RAW, gui_sources.CURVE)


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
    }
    target = Path(path or session_path())
    if not files and not panels:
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
    if int(data.get("schema") or 0) != SESSION_VERSION:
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


def restore_session(window, data) -> dict:
    """按 session 重建文件栏/参数/页面/面板；返回摘要（也写日志）。"""
    from xrd_toolkit.gui.panel_state import _log, set_geometry

    summary = {"files": 0, "checked": 0, "panels": 0, "missing": 0,
               "page": None}
    preset_name = str(data.get("preset_name") or "")
    if preset_name:
        from xrd_toolkit.gui.preset_ops import apply_preset
        from xrd_toolkit.presets import preset_names
        if preset_name in preset_names():
            apply_preset(window, preset_name, persist=False)
        else:
            _log(window, f"上次任务里的方案「{preset_name}」已不存在，"
                         "按当前方案继续")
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

    _log(window, f"继续上次任务：{summary['files']} 个文件、"
                 f"{summary['checked']} 条勾选、{summary['panels']} 张图"
                 + (f"；{summary['missing']} 条缺文件已跳过"
                    if summary["missing"] else ""))
    return summary


def _summary_text(data) -> str:
    files = len(data.get("files") or [])
    page = data.get("page") or "未选页"
    return (f"上次保存：{data.get('saved_at') or '未知时间'}\n"
            f"方案：{data.get('preset_name') or '—'}\n"
            f"文件：{files} 个；页面：{page}")


def offer_resume(window) -> None:
    """启动时问：继续上次任务 / 选择方案 / 新建空白。

    有 session 时三项都给；没有 session 时也给「选择方案 / 新建空白」，
    方便新用户直接从已存方案开始。只由 `main()` 调用。
    """
    data = load_session()
    has_session = data is not None
    box = QMessageBox(window)
    if has_session:
        box.setWindowTitle("继续上次任务？")
        box.setText(_summary_text(data))
        box.setInformativeText("「继续上次任务」会恢复文件栏、勾选、页面和"
                               "上次开着的图（最多 12 张）。")
    else:
        box.setWindowTitle("开始工作")
        box.setText("没有上次任务记录。")
        box.setInformativeText("可以从一份已保存方案开始（几何/相库/目录"
                               "一起切好），或先新建空白工作区。")
    btn_resume = None
    if has_session:
        btn_resume = box.addButton("继续上次任务", QMessageBox.AcceptRole)
    btn_scheme = box.addButton("选择方案…", QMessageBox.ActionRole)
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
            window, "选择方案", "启动后使用哪份方案？", names, 0, False)
        if ok and name:
            apply_preset(window, name, persist=True)
        return
    if clicked is btn_new:
        return
