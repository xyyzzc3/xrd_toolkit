"""仪器基线的落盘：多份命名基线 + 当前选择（2026-12-07 扩展）。

2026-11-05 的第一版只有一个 `instrument_baseline.json`，存一份参数；
再存就覆盖前一份。现在同一个文件里存多份命名基线：

    {
      "version": 2,
      "active": "LaB6_NIST660c",
      "baselines": {
        "LaB6_NIST660c": {
          "saved_at": "...",
          "source": "LaB6_NIST660c.cif",
          "params": {"zero": ..., "u": ..., ...},
          "wavelength": 0.1223
        }
      }
    }

旧版单条记录文件（顶层直接是 params/source/wavelength）读进来会自动
当成一份基线（只读迁移；第一次保存时写成 v2）。`load_baseline()` /
`save_baseline()` 保留为兼容包装：读/写"当前基线"。

文件默认放在 `config_user.json` 旁边（开发模式 = `src/xrd_toolkit/`，
打包后 = 用户数据目录）；测试/脚本可用 `XRD_INSTRUMENT_BASELINE`
整体指到临时文件（与 `XRD_OUTPUTS` / `XRD_USER_CONFIG` 同一套规矩）。

只认六个参数（zero/U/V/W/X/Y）；缺的/非有限的丢掉——一条坏数据
不该让整份基线失效。读不出来时返回 None/空表，调用方按"没有基线"处理。
"""
import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

from xrd_toolkit import config

PARAM_NAMES = ("zero", "u", "v", "w", "x", "y")
_VERSION = 2
LEGACY_NAME = "默认基线"


def baseline_path() -> Path:
    """基线的默认落盘位置（测试可用环境变量整体覆盖）。"""
    override = os.environ.get("XRD_INSTRUMENT_BASELINE")
    if override:
        return Path(override).expanduser()
    return config.USER_CONFIG_PATH.with_name("instrument_baseline.json")


def _clean_params(raw) -> dict:
    """只留六个有限浮点数；缺项/坏项直接丢掉。"""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name in PARAM_NAMES:
        try:
            value = float(raw.get(name))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            out[name] = value
    return out


def _clean_record(raw) -> dict:
    """一份基线记录 → 规范 dict；没有可用参数时抛 ValueError。"""
    record = raw or {}
    params = _clean_params(record.get("params"))
    if not params:
        raise ValueError("仪器基线没有可用的峰形参数")
    try:
        wavelength = float(record.get("wavelength", 0.0) or 0.0)
    except (TypeError, ValueError):
        wavelength = 0.0
    if not math.isfinite(wavelength):
        wavelength = 0.0
    return {
        "saved_at": str(record.get("saved_at") or ""),
        "source": str(record.get("source") or ""),
        "params": params,
        "wavelength": wavelength,
    }


def _empty_state() -> dict:
    return {"version": _VERSION, "active": "", "baselines": {}}


def suggested_name(record) -> str:
    """按来源/波长起一个可读的名字（GUI 保存对话框的预填）。"""
    source = Path(str((record or {}).get("source") or "")).stem
    try:
        wavelength = float((record or {}).get("wavelength", 0.0) or 0.0)
    except (TypeError, ValueError):
        wavelength = 0.0
    if source and math.isfinite(wavelength) and wavelength > 0:
        return f"{source} (λ {wavelength:.4f} Å)"
    if source:
        return source
    if math.isfinite(wavelength) and wavelength > 0:
        return f"λ {wavelength:.4f} Å"
    return LEGACY_NAME


def _read_state(path=None) -> dict:
    """读基线文件 → v2 state；旧版单条记录自动包成一份基线。"""
    path = Path(path) if path is not None else baseline_path()
    state = _empty_state()
    if not path.is_file():
        return state
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print(f"警告：仪器基线 {path} 读取失败，已忽略（{err}）",
              file=sys.stderr)
        return state
    if not isinstance(raw, dict):
        return state
    baselines_raw = raw.get("baselines")
    if isinstance(baselines_raw, dict):
        for name, item in baselines_raw.items():
            key = str(name).strip()
            if not key:
                continue
            try:
                state["baselines"][key] = _clean_record(item)
            except ValueError:
                continue
        active = str(raw.get("active") or "").strip()
        if active and active not in state["baselines"]:
            # 失效/改名的非空选择退回第一份；显式 ""（用户选过
            # 「不使用已保存基线」）必须保留为“不选”，不能又自动选回
            # 第一份（否则每次启动精修页都默认 LaB₆——2026-12-31 用户）。
            active = next(iter(state["baselines"]), "")
        state["active"] = active
        return state
    # 旧版：顶层直接是 {params, wavelength, source, saved_at}
    try:
        record = _clean_record(raw)
    except ValueError:
        return state
    name = suggested_name(record)
    state["baselines"][name] = record
    state["active"] = name
    return state


def _write_state(state, path=None) -> None:
    """原子写入基线文件（先写临时文件再替换，断电不留半截）。"""
    path = Path(path) if path is not None else baseline_path()
    payload = {
        "version": _VERSION,
        "active": str(state.get("active") or ""),
        "baselines": {
            str(name): _clean_record(record)
            for name, record in (state.get("baselines") or {}).items()
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def load_baselines(path=None) -> dict:
    """读全部命名基线 → {"version", "active", "baselines"}。"""
    return _read_state(path)


def baseline_names(path=None) -> list:
    """已保存的基线名（按名字排序，GUI 下拉用）。"""
    return sorted(_read_state(path)["baselines"])


def active_baseline_name(path=None) -> str:
    """当前选中的基线名；没有/失效时返回空串。"""
    return _read_state(path)["active"]


def baseline_record(name, path=None):
    """按名字取一份基线记录；不存在返回 None。"""
    return _read_state(path)["baselines"].get(str(name or "").strip())


def load_baseline(path=None):
    """兼容包装：读当前选中的基线；没有返回 None。"""
    state = _read_state(path)
    return state["baselines"].get(state["active"])


def set_active_baseline(name, path=None) -> None:
    """设置当前基线；空串 = 清空选择。名字不存在时抛 ValueError。"""
    name = str(name or "").strip()
    state = _read_state(path)
    if name and name not in state["baselines"]:
        raise ValueError(f"仪器基线 {name!r} 不存在")
    state["active"] = name
    _write_state(state, path)


def save_named_baseline(name, record, path=None) -> str:
    """保存/覆盖一份命名基线并设为当前；返回规范名。"""
    name = str(name or "").strip()
    if not name:
        raise ValueError("仪器基线名称不能为空")
    clean = _clean_record(record)
    clean["saved_at"] = clean["saved_at"] or datetime.now().isoformat(
        timespec="seconds")
    state = _read_state(path)
    state["baselines"][name] = clean
    state["active"] = name
    _write_state(state, path)
    return name


def remove_named_baseline(name, path=None) -> bool:
    """删除一份命名基线；删的是当前基线时自动选第一份/清空。"""
    name = str(name or "").strip()
    state = _read_state(path)
    if name not in state["baselines"]:
        return False
    del state["baselines"][name]
    if state["active"] == name:
        state["active"] = next(iter(state["baselines"]), "")
    _write_state(state, path)
    return True


def save_baseline(record, path: Path = None) -> Path:
    """兼容包装：按来源/波长自动命名保存，并设为当前；返回文件路径。

    2026-12-07 起 GUI 改用 `save_named_baseline`（可自己起名）；
    这个包装保留给脚本/旧测试，行为是"同来源同波长覆盖同一份"。
    """
    path = Path(path) if path is not None else baseline_path()
    name = suggested_name(record)
    save_named_baseline(name, record, path=path)
    return path
