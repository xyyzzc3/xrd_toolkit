"""场景默认值与“记住上次选择”（2026-12-16）。

场景和方案合在一起（presets.SCENES）：
  * lab_1d（默认）：实验室普通 XRD（Cu Kα）——2θ 5–90°、Kα2 开、
    物相 0.10°/修位移 k、批处理 2θ 5–90°；
  * synchrotron_2d：同步辐射 / 2D——保留原 1–8°、Kα2 关、0.04° 等。

每个场景上次在参数坞改过的处理/寻峰/拟合/数据参数存到 ui_state.json；
切换场景时先存旧场景、再载入新场景（无记忆用场景默认）。
应用时挂 `_param_replaying` 旗标，不触发“用户改了参数”的回调。
"""
from __future__ import annotations

from xrd_toolkit.gui import ui_state
from xrd_toolkit.gui.state.base import _set_widget_value, _widget_value
from xrd_toolkit.gui.state.snapshots import _DISPLAY_DEFAULTS
from xrd_toolkit.presets import scene_defaults, scene_of

# 记住/按场景复位的参数坞控件（键名必须是 window.params 的键）
SCENE_PARAM_KEYS = (
    # 2θ 积分范围与点数（2D / 批处理用）
    "2θ 下限 (°)", "2θ 上限 (°)", "输出点数",
    # 处理页（会改数据的默认关；记住用户上次选择）
    "背景扣除模式", "背景窗口 (°)", "背景显示原始", "负值截断为 0",
    "平滑曲线", "平滑窗口 (°)", "平滑方法", "平滑阶数",
    # 寻峰
    "寻峰显著度", "寻峰最小峰距 (°)", "寻峰最小 FWHM (°)",
    "寻峰最多根数", "显示峰位",
    # 单峰拟合
    "拟合线型", "拟合半窗 (°)", "拟合背景", "拟合Kα2", "拟合全部叠加",
)

# 场景无关的“安全默认”：处理/寻峰/拟合的出厂值
_STATIC_DEFAULTS = {
    key: _DISPLAY_DEFAULTS[key]
    for key in SCENE_PARAM_KEYS if key in _DISPLAY_DEFAULTS
}


def scene_base_values(scene: str) -> dict:
    """场景的出厂默认参数（未叠加用户记忆）。"""
    d = scene_defaults(scene)
    values = dict(_STATIC_DEFAULTS)
    values.update({
        "2θ 下限 (°)": float(d["angle_lo"]),
        "2θ 上限 (°)": float(d["angle_hi"]),
        "输出点数": int(d["points"]),
        "拟合Kα2": bool(d["ka2_default"]),
    })
    return values


def scene_values(scene: str) -> dict:
    """场景生效值 = 场景出厂默认 ← 用户上次记忆。"""
    values = scene_base_values(scene)
    memory = ui_state.scene_memory(scene)
    for key, value in memory.items():
        if key in values:
            values[key] = value
    return values


def scene_data_defaults(scene: str) -> dict:
    """2θ 范围 / 点数默认（给 1D 页 [恢复默认] 与启动初始化用）。"""
    values = scene_values(scene)
    return {
        "2θ 下限 (°)": float(values["2θ 下限 (°)"]),
        "2θ 上限 (°)": float(values["2θ 上限 (°)"]),
        "输出点数": int(values["输出点数"]),
    }


def scene_of_window(window) -> str:
    return scene_of(getattr(window, "preset", None)
                    or getattr(window, "preset_name", "")
                    or "")


def capture_scene_values(window) -> dict:
    """把参数坞当前的场景相关控件值读成可存盘的 dict。"""
    out = {}
    params = getattr(window, "params", {}) or {}
    for key in SCENE_PARAM_KEYS:
        widget = params.get(key)
        if widget is not None:
            value = _widget_value(widget)
            if isinstance(value, (str, int, float, bool)) or value is None:
                out[key] = value
    editor = getattr(window, "insitu_editor", None)
    if editor is not None:
        for key, attr, kind in (
                ("insitu_2θ_下限", "tth_min", float),
                ("insitu_2θ_上限", "tth_max", float),
                ("insitu_输出点数", "npt", int),
                ("insitu_背景模型", "bg_model", str),
                ("insitu_背景窗口", "bg_window", float),
                ("insitu_分数显示", "fraction_mode", str)):
            widget = getattr(editor, attr, None)
            if widget is not None:
                try:
                    out[key] = kind(_widget_value(widget))
                except (TypeError, ValueError):
                    pass
    return out


def save_current_scene(window) -> None:
    """把当前窗口场景相关值写入 ui_state（仅真实 main() 会话）。"""
    if not getattr(window, "_session_enabled", False):
        return
    scene = scene_of_window(window)
    if not scene:
        return
    try:
        ui_state.save_scene_memory(scene, capture_scene_values(window))
    except Exception:                                  # noqa: BLE001
        pass


def apply_to_params(window, scene: str) -> None:
    """把场景生效值写进参数坞控件（不触发用户改动回调）。"""
    values = scene_values(scene)
    prev = getattr(window, "_param_replaying", False)
    window._param_replaying = True
    try:
        for key, value in values.items():
            widget = (getattr(window, "params", {}) or {}).get(key)
            if widget is None:
                continue
            _set_widget_value(widget, value)
    finally:
        window._param_replaying = prev


def apply_to_insitu(editor, scene: str) -> None:
    """序列批处理工作台的场景默认（2θ/点数/背景/分数显示）。"""
    if editor is None:
        return
    d = scene_defaults(scene)
    memory = ui_state.scene_memory(scene)
    def _get(key, default):
        value = memory.get(key, default)
        return value
    pairs = (
        ("tth_min", _get("insitu_2θ_下限", d["insitu_angle_lo"]), float),
        ("tth_max", _get("insitu_2θ_上限", d["insitu_angle_hi"]), float),
        ("npt", _get("insitu_输出点数", d["points"]), int),
        ("bg_window", _get("insitu_背景窗口", 0.2), float),
    )
    for attr, value, kind in pairs:
        widget = getattr(editor, attr, None)
        if widget is None:
            continue
        try:
            widget.setValue(kind(value))
        except (TypeError, ValueError):
            pass
    try:
        from xrd_toolkit.gui.state.base import _set_widget_value
        for attr, key in (("bg_model", "insitu_背景模型"),
                          ("fraction_mode", "insitu_分数显示")):
            widget = getattr(editor, attr, None)
            if widget is not None and key in memory:
                _set_widget_value(widget, memory[key])
    except Exception:                                  # noqa: BLE001
        pass


def apply_scene_defaults(window, scene: str | None = None) -> None:
    """方案/场景切换或启动时：存旧场景（真实会话）→ 写入新场景默认值。"""
    new_scene = scene_of(scene or scene_of_window(window))
    old_scene = getattr(window, "_ui_scene", None)
    if old_scene and old_scene != new_scene and getattr(
            window, "_session_enabled", False):
        try:
            ui_state.save_scene_memory(old_scene, capture_scene_values(window))
        except Exception:                              # noqa: BLE001
            pass
    scene_changed = bool(old_scene and old_scene != new_scene)
    window.scene = new_scene
    window._ui_scene = new_scene
    if scene_changed:
        # 切场景 = 回场景默认：物相工作台“用户手改过容差/位移 k 就
        # 不再自动”的旗标清掉，让 0.10/0.04 与位移 k 跟着场景走。
        phase = getattr(window, "phase_editor", None)
        reset = getattr(phase, "reset_scene_overrides", None)
        if callable(reset):
            try:
                reset()
            except Exception:                          # noqa: BLE001
                pass
    # 数据参数兜底默认（plot/runners/curves 从 panel_state.DATA_PARAM_DEFAULTS 读）
    # 跟着当前场景走，原地更新同一 dict 对象
    try:
        from xrd_toolkit.gui.state.config import DATA_PARAM_DEFAULTS
        DATA_PARAM_DEFAULTS.update(scene_data_defaults(new_scene))
    except Exception:                                  # noqa: BLE001
        pass
    apply_to_params(window, new_scene)
    editor = getattr(window, "insitu_editor", None)
    if editor is not None:
        apply_to_insitu(editor, new_scene)
    # 2θ 范围/点数改了：1D 页的“未应用”提示同步（不自动计算）
    refresh = getattr(window, "_sync_data_row", None)
    if callable(refresh):
        try:
            refresh()
        except Exception:                              # noqa: BLE001
            pass


def reset_scene_defaults(window) -> None:
    """清掉当前场景记忆并恢复场景出厂默认（[恢复默认设置]）。"""
    scene = scene_of_window(window)
    ui_state.clear_scene_memory(scene)
    phase = getattr(window, "phase_editor", None)
    reset = getattr(phase, "reset_scene_overrides", None)
    if callable(reset):
        try:
            reset()
        except Exception:                              # noqa: BLE001
            pass
    apply_to_params(window, scene)
    editor = getattr(window, "insitu_editor", None)
    if editor is not None:
        apply_to_insitu(editor, scene)
    apply_scene_defaults(window, scene)
