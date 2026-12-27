"""窗口几何与场景默认记忆（2026-12-16）。

用户目录里的 `ui_state.json`（与 config_user.json 同目录；测试用
`XRD_UI_STATE` 指到临时文件）：

  * `window`：主窗口 saveGeometry、文件/参数/日志三个坞的尺寸、
    物相/精修/序列批处理的分栏尺寸与左栏折叠状态；
  * `scenes`：每个场景（lab_1d / synchrotron_2d）上次用的默认参数
    （2θ 范围/点数、背景、平滑、寻峰、拟合线型等）；
  * `theme`：主题模式、背景照片等外观设置；
  * `dialog_dirs`：各类文件对话框上次选的目录（保存图片/导出 1D/
    掩膜/方案等，2026-12-20 起）；
  * `plot_templates`：画图工作台保存的图样式模板（名称 → 样式字典）。

原则：
  * 只有真正的 main() 入口（window._session_enabled=True）在关窗时写盘；
    测试/脚本调 create_window 只读/不写（运行器把 XRD_UI_STATE 指向临时）；
  * 文件损坏/字段类型不对时整份忽略，回退内置默认；
  * 写盘先写临时文件再 os.replace，避免半截文件。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from xrd_toolkit import config


def _default_path() -> Path:
    return Path(config.USER_CONFIG_PATH).with_name("ui_state.json")


STATE_PATH = Path(os.environ.get("XRD_UI_STATE", _default_path()))


def _empty_state() -> dict:
    # theme：外观设置（主题模式、背景照片等，2026-12-17 起）
    return {"version": 1, "window": {}, "scenes": {}, "theme": {},
            "dialog_dirs": {}, "plot_templates": {}}


def _clean_state(raw) -> dict:
    out = _empty_state()
    if not isinstance(raw, dict):
        return out
    window = raw.get("window")
    if isinstance(window, dict):
        out["window"] = {
            str(k): v for k, v in window.items()
            if isinstance(k, str)
            and isinstance(v, (str, int, float, bool, list, dict))
        }
    scenes = raw.get("scenes")
    if isinstance(scenes, dict):
        out["scenes"] = {
            str(name): dict(values)
            for name, values in scenes.items()
            if isinstance(name, str) and isinstance(values, dict)
        }
    theme = raw.get("theme")
    if isinstance(theme, dict):
        out["theme"] = {
            str(k): v for k, v in theme.items()
            if isinstance(k, str)
            and isinstance(v, (str, int, float, bool, list, dict))
        }
    dirs = raw.get("dialog_dirs")
    if isinstance(dirs, dict):
        out["dialog_dirs"] = {
            str(k): str(v) for k, v in dirs.items()
            if isinstance(k, str) and str(k).strip()
            and isinstance(v, str) and str(v).strip()
        }
    templates = raw.get("plot_templates")
    if isinstance(templates, dict):
        out["plot_templates"] = {
            str(k): v for k, v in templates.items()
            if isinstance(k, str) and str(k).strip() and isinstance(v, dict)
        }
    return out


def load_state(path=None) -> dict:
    """读取 ui_state.json；不存在/损坏 → 空状态（不抛错）。"""
    p = Path(path) if path is not None else STATE_PATH
    if not p.is_file():
        return _empty_state()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_state()
    return _clean_state(raw)


def save_state(state: dict, path=None) -> None:
    """原子写盘（失败向上抛给调用方记日志）。"""
    p = Path(path) if path is not None else STATE_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = _clean_state(state)
    tmp = p.with_suffix(p.suffix + ".tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def update_section(section: str, values: dict, *, merge=True,
                   path=None) -> None:
    """更新 window / scenes 的一节并写盘；scenes 的键是场景名。"""
    state = load_state(path)
    if merge and isinstance(state.get(section), dict):
        state[section].update(values)
    else:
        state[section] = values
    save_state(state, path)


def scene_memory(scene: str, path=None) -> dict:
    """某场景上次保存的默认参数副本（没有 → 空 dict）。"""
    scenes = load_state(path).get("scenes") or {}
    values = scenes.get(str(scene or ""))
    return dict(values) if isinstance(values, dict) else {}


def save_scene_memory(scene: str, values: dict, path=None) -> None:
    """覆盖写某场景的参数记忆（值只保留 JSON 基础类型）。"""
    clean = {}
    for key, value in (values or {}).items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[str(key)] = value
        elif isinstance(value, (list, tuple)):
            clean[str(key)] = [v for v in value
                               if isinstance(v, (str, int, float, bool))]
    state = load_state(path)
    scenes = state.setdefault("scenes", {})
    scenes[str(scene or "")] = clean
    save_state(state, path)


def clear_scene_memory(scene: str, path=None) -> None:
    state = load_state(path)
    scenes = state.setdefault("scenes", {})
    if str(scene or "") in scenes:
        del scenes[str(scene or "")]
        save_state(state, path)


def dialog_dir(key: str, fallback=None) -> Path:
    """某类文件框上次目录（存在时用记录，否则用 fallback）。"""
    key = str(key or "")
    dirs = load_state().get("dialog_dirs") or {}
    raw = dirs.get(key) if isinstance(dirs, dict) else None
    if isinstance(raw, str) and raw.strip():
        saved = Path(raw).expanduser()
        if saved.is_dir():
            return saved
    if fallback is not None:
        return Path(fallback).expanduser()
    return Path.home()


def remember_dialog_dir(key: str, folder) -> None:
    """记住上次目录；写盘失败不抛错（记忆丢了不该打断当前操作）。"""
    key = str(key or "")
    if not key:
        return
    try:
        folder_path = str(Path(folder).expanduser())
    except (TypeError, ValueError):
        return
    state = load_state()
    dirs = state.setdefault("dialog_dirs", {})
    if not isinstance(dirs, dict):
        dirs = {}
        state["dialog_dirs"] = dirs
    if dirs.get(key) == folder_path:
        return
    dirs[key] = folder_path
    try:
        save_state(state)
    except OSError:
        pass


def initial_window_size(avail_w: int, avail_h: int, *,
                        legacy: bool = False) -> tuple[int, int]:
    """窗口化初始尺寸：目标 1200×800，按屏幕可用区留边，最小 960×620。

    - 1366×768（可用高约 728）→ 1200×648，不会比屏幕高；
    - 1440×900 → 1200×780；
    - 1024×768 → 960×648；
    - 离屏测试 legacy=True → 保持旧 1200×800（不改变测试布局前提）。
    """
    if legacy or avail_w <= 0 or avail_h <= 0:
        return 1200, 800
    width = min(1200, max(960, int(avail_w) - 80))
    height = min(800, max(620, int(avail_h) - 80))
    width = max(320, min(width, int(avail_w)))
    height = max(240, min(height, int(avail_h)))
    return int(width), int(height)


# ── 窗口几何 / 坞尺寸 / 工作台分栏（Qt 相关函数按需 import）──────────

def window_state() -> dict:
    data = load_state().get("window") or {}
    return dict(data) if isinstance(data, dict) else {}


def restore_initial_geometry(window) -> None:
    """启动时恢复/决定主窗口尺寸和位置。

    - 有保存的 saveGeometry 且与当前屏幕有足够交集 → 恢复；
    - 否则按屏幕可用区算窗口化尺寸（1200×800 为上限，留 80 px 边距），
      居中；离屏测试（legacy）保持旧 1200×800。
    """
    from PySide6.QtCore import QByteArray
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    screen = (window.screen() if window is not None else None) or (
        app.primaryScreen() if app is not None else None)
    avail = screen.availableGeometry() if screen is not None else None
    legacy = (app is not None and app.platformName() == "offscreen")
    saved = str(window_state().get("geometry") or "")
    screens = list(app.screens()) if app is not None else []
    if screen is not None and screen not in screens:
        screens.insert(0, screen)
    if saved and screens:
        try:
            raw = QByteArray.fromBase64(saved.encode("ascii"))
            if window.restoreGeometry(raw):
                rect = window.frameGeometry()
                for scr in screens:
                    area = scr.availableGeometry()
                    inter = rect.intersected(area)
                    if inter.width() < 240 or inter.height() < 160:
                        continue
                    # 屏幕分辨率变小后不要留一个比屏幕还大的窗口
                    if (rect.width() > area.width()
                            or rect.height() > area.height()):
                        window.resize(min(rect.width(), area.width()),
                                      min(rect.height(), area.height()))
                        window.move(area.x(), area.y())
                    return
        except Exception:                              # noqa: BLE001
            pass
    if avail is None:
        w, h = 1200, 800
    else:
        w, h = initial_window_size(avail.width(), avail.height(),
                                   legacy=legacy)
    window.resize(w, h)
    if not legacy and avail is not None:
        x = avail.x() + max(0, (avail.width() - w) // 2)
        y = avail.y() + max(0, (avail.height() - h) // 2)
        window.move(x, y)


def apply_pending_dock_widths(window) -> None:
    """参数坞第一次露出来时补上保存的文件/参数栏宽度。

    QDockWidget 隐藏时 resizeDocks 不生效（项目里早有同样注释）；启动时
    参数坞按用户 2026-09-25 的口径是收起的，所以要把宽度留到它真正
    显示那一刻再套。
    """
    from PySide6.QtCore import Qt
    pending = getattr(window, "_pending_dock_widths", None)
    if not pending:
        return
    file_dock = getattr(window, "file_dock", None)
    param_dock = getattr(window, "param_dock", None)
    if file_dock is None or param_dock is None:
        return
    if not (file_dock.isVisible() and param_dock.isVisible()):
        return
    fw, pw = int(pending[0]), int(pending[1])
    max_total = max(320, window.width() - 360)
    if fw + pw > max_total:
        scale = max_total / float(fw + pw)
        fw = max(file_dock.minimumSizeHint().width(), int(fw * scale))
        pw = max(param_dock.minimumSizeHint().width(), int(pw * scale))
    window.resizeDocks([file_dock, param_dock], [fw, pw], Qt.Horizontal)
    window._pending_dock_widths = None


def apply_saved_dock_sizes(window) -> None:
    """按 ui_state.json 恢复文件/参数/日志坞尺寸（没有记录就不动）。"""
    from PySide6.QtCore import Qt
    saved = window_state()
    try:
        fw = int(saved.get("file_w") or 0)
        pw = int(saved.get("param_w") or 0)
    except (TypeError, ValueError):
        fw = pw = 0
    file_dock = getattr(window, "file_dock", None)
    param_dock = getattr(window, "param_dock", None)
    if (fw > 0 and pw > 0 and file_dock is not None and param_dock is not None):
        fw = max(fw, file_dock.minimumSizeHint().width())
        pw = max(pw, param_dock.minimumSizeHint().width())
        window._pending_dock_widths = (fw, pw)
        if file_dock.isVisible() and param_dock.isVisible():
            apply_pending_dock_widths(window)
    try:
        lh = int(saved.get("log_h") or 0)
    except (TypeError, ValueError):
        lh = 0
    log_dock = getattr(window, "log_dock", None)
    if lh > 0 and log_dock is not None:
        lh = max(log_dock.minimumSizeHint().height(), lh)
        lh = min(lh, max(140, int(window.height() * 0.45)))
        window.resizeDocks([log_dock], [lh], Qt.Vertical)


def restore_workbench_splitter(editor, name: str) -> bool:
    """恢复物相/精修/序列批处理主分栏宽度（没有记录/不合法则 False）。"""
    split = getattr(editor, "main_split", None)
    saved = (window_state().get("splitters") or {}).get(name)
    if split is None or not isinstance(saved, (list, tuple)) or len(saved) < 2:
        return False
    try:
        sizes = [max(0, int(x)) for x in saved[:split.count()]]
    except (TypeError, ValueError):
        return False
    if len(sizes) < 2 or sum(sizes) < 100:
        return False
    split.setSizes(sizes)
    return True


def restore_workbench_layout(editor, name: str) -> None:
    """恢复工作台主分栏 + 侧栏宽度/折叠状态（编辑器刚建好时调用）。"""
    state = window_state()
    saved_w = (state.get("side_widths") or {}).get(name)
    try:
        saved_w = int(saved_w or 0)
    except (TypeError, ValueError):
        saved_w = 0
    if saved_w > 0 and hasattr(editor, "_side_w_before"):
        editor._side_w_before = saved_w
    else:
        sizes = (state.get("splitters") or {}).get(name)
        if isinstance(sizes, (list, tuple)) and len(sizes) >= 2:
            try:
                if int(sizes[1]) > 0 and hasattr(editor, "_side_w_before"):
                    editor._side_w_before = int(sizes[1])
            except (TypeError, ValueError):
                pass
    restore_workbench_splitter(editor, name)
    collapsed = (state.get("side_collapsed") or {}).get(name)
    if collapsed and hasattr(editor, "set_side_visible"):
        editor.set_side_visible(False)


def capture_window_state(window) -> dict:
    """记下当前窗口几何、坞尺寸与三个工作台的 splitter 尺寸。"""
    data = {}
    try:
        data["geometry"] = bytes(window.saveGeometry().toBase64()).decode(
            "ascii")
    except Exception:                                  # noqa: BLE001
        pass
    if hasattr(window, "_welcome_dismissed"):
        data["welcome_hidden"] = bool(window._welcome_dismissed)
    for key, attr in (("file_w", "file_dock"),
                      ("param_w", "param_dock"),
                      ("log_h", "log_dock")):
        dock = getattr(window, attr, None)
        if dock is not None:
            value = dock.height() if key == "log_h" else dock.width()
            if value > 0:
                data[key] = int(value)
    previous = window_state()
    splitters = dict(previous.get("splitters") or {})
    collapsed = dict(previous.get("side_collapsed") or {})
    side_widths = dict(previous.get("side_widths") or {})
    for name, attr in (("phase", "phase_editor"),
                       ("refine", "refine_editor"),
                       ("insitu", "insitu_editor")):
        editor = getattr(window, attr, None)
        if editor is None:
            continue
        split = getattr(editor, "main_split", None)
        if split is not None:
            sizes = [int(x) for x in split.sizes()]
            if len(sizes) >= 2 and sum(sizes) > 0:
                splitters[name] = sizes
        if hasattr(editor, "_side_collapsed"):
            is_collapsed = bool(editor._side_collapsed)
            collapsed[name] = is_collapsed
            scroll = getattr(editor, "left_scroll", None)
            if scroll is not None:
                width = (int(getattr(editor, "_side_w_before", 0))
                         if is_collapsed else int(scroll.width()))
                if width > 0:
                    side_widths[name] = width
    if splitters:
        data["splitters"] = splitters
    if collapsed:
        data["side_collapsed"] = collapsed
    if side_widths:
        data["side_widths"] = side_widths
    return data


def save_window_state(window) -> None:
    """关窗时写 window 一节（只有真实主入口会话调用）。"""
    if not getattr(window, "_session_enabled", False):
        return
    update_section("window", capture_window_state(window), merge=False)


def clamp_dialog_to_screen(dialog, *, max_w_fraction=0.94,
                           max_h_fraction=0.90) -> None:
    """把大弹窗夹到当前屏幕可用区的比例内（小屏/窗口化不超出屏幕）。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    screen = dialog.screen() if dialog is not None else None
    if screen is None and app is not None:
        screen = app.primaryScreen()
    if screen is None:
        return
    avail = screen.availableGeometry()
    max_w = max(320, int(avail.width() * max_w_fraction))
    max_h = max(240, int(avail.height() * max_h_fraction))
    if dialog.minimumWidth() > max_w:
        dialog.setMinimumWidth(max_w)
    if dialog.minimumHeight() > max_h:
        dialog.setMinimumHeight(max_h)
    hint = dialog.sizeHint()
    w = max(dialog.width(), dialog.minimumWidth(), hint.width())
    h = max(dialog.height(), dialog.minimumHeight(), hint.height())
    dialog.resize(min(w, max_w), min(h, max_h))
