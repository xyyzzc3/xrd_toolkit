"""项目预设（2026-11-02 起步，2026-11-10 扩成可命名预设层）。

v0.2.0 的定位是"实验室项目工具"：默认几何、第二相、原位三相模型和默认
目录都是 LMFP 这一套数据的配置。以前这些字面量散落在 GUI / simulation
里，看起来像"软件只会做 LMFP"；现在集中到这里。

v0.2.1 B1（2026-11-10）起，预设不再只有内置的一份：
  * 内置预设（LMFP 三相）写在本文件，不可删/不可覆盖；
  * 用户预设写在 `presets_user.json`（默认与 config_user.json 同目录；
    测试/脚本可用 XRD_USER_PRESETS 整体覆盖），可新增/覆盖/删除；
  * 文件里同时记住最后使用的预设名（`active`），下次启动自动接上。

2026-11-11 起预设还可带两项可选配置（缺省 = 不改这一项）：
  * `processing`：内嵌一份处理设置（背景 / 平滑 / 裁剪，结构同
    services.recipes）；切换预设只更新「处理」页的说明，点
    [套用当前预设] 才生效，不重跑任何计算；调好新设置后用
    [存进预设…] 写回预设；
  * `mask_recipe`：`.mask.npz` 掩膜工程路径（引用，不内嵌二进制）；
    Mask 工作台在该图没有自己的掩膜工程时用它兜底。

2026-11-17 起：
  * 「样品元素」分两态：`sample_elements_required`（一定有）与
    `sample_elements_possible`（可能有）；筛相资格取并集，required
    只用于结果标注。旧的单表 `sample_elements` 仍读写（= 并集）。
  * 掩膜引用（`insitu_mask_name`）可以是文件名（去 outputs/masks 找）
    或完整路径；`resolve_mask_ref` / `mask_ref` 是解析与反写的一对口。
    应用内以 `.mask.npz` 掩膜工程为准，通用 `.npy/.edf` 也收（给外部
    软件的那份），原位工作台两种都能读。

2026-11-11 起「配方」不再是独立概念：旧 `recipes.json` 里的命名配方由
`migrate_legacy_recipes` 一次性迁成用户预设（只迁设置，原文件留作备份）。

预设只覆盖"换项目时要改的输入"：几何配置、第二相 CIF、原位帧目录、
原位 mask 文件名、相库目录（+ 上述两项可选）。它**不改变**原位三相
引擎的物理模型（仍假定 rich/poor/Al），也不做任意 N 相批量。
"""
import json
import os
import re
import sys
from pathlib import Path

from xrd_toolkit import paths
from xrd_toolkit.services import recipes

DEFAULT_PRESET_NAME = "LMFP 三相"          # 同步辐射内置方案（旧名保留兼容）
LAB_PRESET_NAME = "实验室 1D · Cu Kα"       # 实验室内置方案（默认）
DEFAULT_ACTIVE_PRESET = LAB_PRESET_NAME

# 场景：2026-12-16 起和方案结合——每份方案带一个 scene 字段；
# 内置两份：实验室 1D（Cu Kα，默认）与同步辐射 / 2D（LMFP 三相）。
# 场景决定一组“普通数据常见默认值”（几何、2θ/点数、Kα2、容差等）。
SCENE_LAB_1D = "lab_1d"
SCENE_SYNCHROTRON_2D = "synchrotron_2d"
SCENE_ORDER = (SCENE_LAB_1D, SCENE_SYNCHROTRON_2D)
SCENES = {
    SCENE_LAB_1D: {
        "label": "实验室普通 XRD（1D · Cu Kα）",
        "short": "实验室 1D",
        "geometry": "cu_lab_1d",
        # 普通 Cu Kα 粉末扫描常用 5–90°；Jade/HighScore 等默认显示
        # 多在 10–80°，这里取 5–90° 兼顾低角黏土/矿物峰，用户可改并记住。
        "angle_lo": 5.0,
        "angle_hi": 90.0,
        "points": 3000,
        "phase_tolerance": 0.10,
        "ka2_default": True,
        "insitu_angle_lo": 5.0,
        "insitu_angle_hi": 90.0,
    },
    SCENE_SYNCHROTRON_2D: {
        "label": "同步辐射 / 2D",
        "short": "同步辐射",
        "geometry": "lmfp1_lab6",
        "angle_lo": 1.0,
        "angle_hi": 8.0,
        "points": 3000,
        "phase_tolerance": 0.04,
        "ka2_default": False,
        "insitu_angle_lo": 1.0,
        "insitu_angle_hi": 8.0,
    },
}

# 预设字段的默认值：**空就是空**，不再给缺字段补 LMFP 专用值。
# 新建/手写方案没写某项 = 未设置；应用空几何时保持当前几何不变。
DEFAULTS = {
    # 场景（lab_1d / synchrotron_2d）；缺省或未知时按几何推断
    "scene": SCENE_LAB_1D,
    # 几何配置 key（config.CONFIGS 的条目）；空 = 本方案不指定几何
    "geometry": "",
    # 物相筛选时视为"第二相"、不参与主相候选的 CIF 文件名
    "second_phase_cif": "",
    # 原位工作台的帧目录与 mask 文件名；空 = 未设置
    "insitu_dir": "",
    "insitu_mask_name": "",
    # 相库目录；空字符串 = 用内置精选相库（paths.phase_library_dir()）
    "phase_library": "",
}
_FIELDS = tuple(DEFAULTS)
# 可选字段：缺省 = 不改这一项（旧文件/旧预设不会被补成 LMFP 默认值）
OPTIONAL_DEFAULTS = {
    "processing": None,       # 内嵌处理设置 dict，或 None
    # 精修配方：与具体材料解耦，任何方案都可以带一份；没有就 None。
    "refine_recipe": None,
    "mask_recipe": "",        # .mask.npz 路径（可写 ~/…），或空
    # 物相筛选的「样品元素」，两种状态（空格分隔；空 = 不筛）：
    #   required = 一定有（样品里确定的元素）
    #   possible = 可能有（杂质/衬底里可能出现的元素）
    # 筛选资格取两组的**并集**（相的元素必须全在并集内）；required 只用于
    # 结果标注（含 none of required = 可能是衬底/杂质；用到 possible 里的
    # 元素 = 标出"含 X"）。2026-11-17 前的单表 `sample_elements` 仍保留，
    # 读写时自动同步成并集，旧文件/旧脚本照常可用。
    "sample_elements": "",            # 兼容字段 = required ∪ possible
    "sample_elements_required": "",
    "sample_elements_possible": "",
}

BUILTIN_PRESETS = {
    # 默认内置方案：实验室普通 1D 粉末（Cu Kα），只读。
    LAB_PRESET_NAME: {
        "name": LAB_PRESET_NAME,
        "scene": SCENE_LAB_1D,
        "geometry": "cu_lab_1d",
        "second_phase_cif": "",
        "insitu_dir": "",
        "insitu_mask_name": "",
        "phase_library": "",
        **OPTIONAL_DEFAULTS,
        "refine_recipe": None,
        "sample_elements": "",
        "sample_elements_required": "",
        "sample_elements_possible": "",
    },
    # 同步辐射 / 2D 内置方案（原「LMFP 三相」示例，只读）。
    DEFAULT_PRESET_NAME: {
        "name": DEFAULT_PRESET_NAME,
        "scene": SCENE_SYNCHROTRON_2D,
        "geometry": "lmfp1_lab6",
        "second_phase_cif": "",
        "insitu_dir": "~/Data/XRD/lmfpdata",
        "insitu_mask_name": "lmfp1_lab6_mask.npy",
        "phase_library": "",
        **OPTIONAL_DEFAULTS,
        # 配方是方案数据，不是核心代码里的材料分支；
        # 这里只放通用精修选项，额外相/晶胞由用户加。
        "refine_recipe": {
            "intensity_poly": 2,
            "b_iso": 0.5,
            "fixed_instrument": True,
            "free": {"cell": True, "micro": True, "b": True},
            "bg_mode": "auto",
        },
        "sample_elements": "Li Mn Fe P O",
        "sample_elements_required": "Li Mn Fe P O",
        "sample_elements_possible": "",
    },
}
# 旧代码直接读 PROJECT_PRESET；保留为内置预设的副本（不随用户选择变化）
PROJECT_PRESET = dict(BUILTIN_PRESETS[DEFAULT_PRESET_NAME])


def scene_of(value) -> str:
    """从方案 dict 或场景名得到合法场景；旧方案按几何推断。

    实验室 1D 占位几何（`*_lab_1d`）或无几何 → lab_1d；其余非空
    几何（同步辐射/2D 自定义）→ synchrotron_2d。
    """
    if isinstance(value, dict):
        scene = str(value.get("scene") or "").strip()
        if scene in SCENES:
            return scene
        geom = str(value.get("geometry") or "").strip()
    else:
        scene = str(value or "").strip()
        if scene in SCENES:
            return scene
        geom = scene  # 也接受直接传几何 key
    if not geom or geom.endswith("_lab_1d"):
        return SCENE_LAB_1D
    return SCENE_SYNCHROTRON_2D


def scene_defaults(value) -> dict:
    """场景的默认值副本（value 可以是场景名或方案 dict）。"""
    return dict(SCENES[scene_of(value)])


def _default_user_presets_path() -> Path:
    """用户预设文件的默认位置（拆成函数便于测试/打包判断）。

    开发模式 = 本文件同目录（与 config_user.json 并排）；
    打包后   = 用户数据目录（包目录只读，升级即换）。
    """
    if paths.FROZEN:
        return paths.OUTPUTS_DIR / "presets_user.json"
    return Path(__file__).with_name("presets_user.json")


# 环境变量 XRD_USER_PRESETS 可整体覆盖（测试/脚本隔离用）
USER_PRESETS_PATH = Path(os.environ.get(
    "XRD_USER_PRESETS", _default_user_presets_path()))


def _clean_processing(raw):
    """预设里的处理设置：合法且真的会改变曲线才留，否则 None。

    全关 / 空扫相减（空扫图不在配方里）按"未设置"处理；手写文件里
    一个坏配方只丢这一项，不影响整份预设。
    """
    if not isinstance(raw, dict):
        return None
    try:
        norm = recipes.normalize(raw)
    except (TypeError, ValueError):
        return None
    return norm if recipes.is_meaningful(norm) else None


def _clean_elements(text) -> str:
    """空格分隔的元素串 → 去重、按首次出现顺序排好的规范串。"""
    if not isinstance(text, str):
        return ""
    seen = []
    for symbol in re.split(r"[,\s]+", text.strip()):
        symbol = symbol.strip().capitalize()
        if symbol and symbol not in seen:
            seen.append(symbol)
    return " ".join(seen)


def _elements_union(required, possible) -> str:
    """两组元素的并集（顺序 = 一定有在前、可能有在后，去重）。"""
    out = []
    for chunk in (_clean_elements(required), _clean_elements(possible)):
        for symbol in chunk.split():
            if symbol not in out:
                out.append(symbol)
    return " ".join(out)


def _preset_elements(preset) -> tuple:
    """预设里的 (一定有, 可能有)；旧文件只有 single-table 时全算"一定有"。"""
    required = preset.get("sample_elements_required")
    possible = preset.get("sample_elements_possible")
    if required is None and possible is None:
        return str(preset.get("sample_elements") or ""), ""
    return str(required or ""), str(possible or "")


def _clean_refine_recipe(raw):
    """规范化一份精修配方；非法/空 → None。

    配方只放“怎么精修”的选项，不放具体材料判断：
    extra_cifs 是相库里的 CIF 文件名，extra_options 按同名键给
    size/mustrain/b_iso/md；free 决定 GUI 的晶胞/微结构/B 勾选。
    """
    if not isinstance(raw, dict):
        return None
    out = {}
    cifs = raw.get("extra_cifs")
    if isinstance(cifs, (list, tuple)):
        out["extra_cifs"] = [str(x).strip() for x in cifs
                             if isinstance(x, str) and str(x).strip()]
    options = raw.get("extra_options")
    if isinstance(options, dict):
        cleaned = {}
        for name, opt in options.items():
            if isinstance(name, str) and isinstance(opt, dict):
                cleaned[name] = dict(opt)
        if cleaned:
            out["extra_options"] = cleaned
    for key in ("intensity_poly", "b_iso"):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = value
    if isinstance(raw.get("fixed_instrument"), bool):
        out["fixed_instrument"] = raw["fixed_instrument"]
    free = raw.get("free")
    if isinstance(free, dict):
        out["free"] = {str(k): bool(v) for k, v in free.items()}
    if raw.get("bg_mode") in ("auto", "auto_flat", "none"):
        out["bg_mode"] = raw["bg_mode"]
    return out or None


def _clean_preset(raw, fallback_name="") -> dict:
    """校验并规范化一份预设：核心五项补默认、可选字段保持"未设置"。

    非法结构抛 ValueError；字段类型不对时用默认值（不因为一个手写
    JSON 的笔误把整份预设丢掉）。名称从 raw["name"] 或 fallback_name
    取；两者都没有时抛错。
    """
    if not isinstance(raw, dict):
        raise ValueError("预设必须是 JSON 对象")
    name = str(raw.get("name") or fallback_name or "").strip()
    if not name:
        raise ValueError("预设缺名称")
    out = {"name": name}
    for key in _FIELDS:
        value = raw.get(key, DEFAULTS[key])
        out[key] = value.strip() if isinstance(value, str) else DEFAULTS[key]
    raw_scene = str(raw.get("scene") or "").strip()
    if raw_scene in SCENES:
        out["scene"] = raw_scene
    else:
        out["scene"] = scene_of({"scene": "", "geometry": out.get("geometry", "")})
    out["processing"] = _clean_processing(raw.get("processing"))
    out["refine_recipe"] = _clean_refine_recipe(raw.get("refine_recipe"))
    mask = raw.get("mask_recipe", "")
    out["mask_recipe"] = mask.strip() if isinstance(mask, str) else ""
    # 样品元素：新文件带 required/possible 两组；旧文件只有 sample_elements，
    # 按"一定有"读入（并集不变，筛选结果不会因为升级而变化）。
    raw_required = raw.get("sample_elements_required")
    raw_possible = raw.get("sample_elements_possible")
    if raw_required is None and raw_possible is None:
        raw_required = raw.get("sample_elements", "")
        raw_possible = ""
    out["sample_elements_required"] = _clean_elements(raw_required)
    out["sample_elements_possible"] = _clean_elements(raw_possible)
    # 兼容字段：永远是两组的并集（显示/旧脚本/旧测试都读它）
    out["sample_elements"] = _elements_union(
        out["sample_elements_required"], out["sample_elements_possible"])
    return out


def _read_state(path=None) -> dict:
    """读预设文件 → {"active": 名字, "presets": {名字: 预设}}。

    文件不存在 = 空用户层（active 用内置默认）；JSON 损坏/顶层类型不对
    = 警告并忽略整个文件；单条预设无效 = 警告并跳过该条。同时兼容
    旧式"顶层直接是 {名字: 预设}"的文件（没有 active，按内置默认）。
    """
    path = Path(path) if path is not None else USER_PRESETS_PATH
    empty = {"active": "", "presets": {},
             "legacy_recipes_imported": False}
    if not path.is_file():
        return empty
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print(f"警告：预设文件 {path} 读取失败，已忽略（{err}）",
              file=sys.stderr)
        return empty
    if not isinstance(raw, dict):
        print(f"警告：预设文件 {path} 顶层不是对象，已忽略",
              file=sys.stderr)
        return empty

    if isinstance(raw.get("presets"), dict):
        presets_raw = raw["presets"]
        active = str(raw.get("active") or "").strip()
    else:
        # 旧式/手写格式：顶层就是名字 → 预设；没有"上次使用"记录
        presets_raw = raw
        active = ""

    presets = {}
    for name, item in presets_raw.items():
        key = str(name).strip()
        try:
            preset = _clean_preset(item, fallback_name=key)
        except ValueError as err:
            print(f"警告：预设 {key!r} 无效，已跳过（{err}）",
                  file=sys.stderr)
            continue
        if not key:
            continue
        preset["name"] = key
        if key in BUILTIN_PRESETS:
            print(f"警告：用户预设 {key!r} 与内置预设重名，已跳过",
                  file=sys.stderr)
            continue
        presets[key] = preset
    if active not in presets and active not in BUILTIN_PRESETS:
        # 没有"上次使用"或它已被删掉 = 不自动选任何方案（内置示例也不算）
        active = ""
    return {"active": active, "presets": presets,
            "legacy_recipes_imported": bool(
                raw.get("legacy_recipes_imported"))}


def _write_state(state, path=None) -> None:
    """原子写入预设文件（与 config / 仪器基线同一套先写临时文件再替换）。"""
    path = Path(path) if path is not None else USER_PRESETS_PATH
    payload = {
        "version": 2,
        "active": str(state.get("active") or ""),
        "legacy_recipes_imported": bool(
            state.get("legacy_recipes_imported")),
        "presets": {
            name: {
                **{key: preset.get(key, DEFAULTS[key]) for key in _FIELDS},
                "processing": preset.get("processing"),
                "refine_recipe": preset.get("refine_recipe"),
                "mask_recipe": str(preset.get("mask_recipe") or ""),
                "sample_elements": _elements_union(
                    *(_preset_elements(preset))),
                "sample_elements_required": _clean_elements(
                    _preset_elements(preset)[0]),
                "sample_elements_possible": _clean_elements(
                    _preset_elements(preset)[1]),
            }
            for name, preset in (state.get("presets") or {}).items()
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


def preset_names(path=None) -> list:
    """全部预设名：内置在前，用户预设按名字排序。"""
    state = _read_state(path)
    return list(BUILTIN_PRESETS) + sorted(state["presets"])


def is_builtin(name) -> bool:
    return str(name) in BUILTIN_PRESETS


def raw_preset(name, path=None):
    """按名字取原始预设 dict；不存在返回 None。"""
    name = str(name)
    if name in BUILTIN_PRESETS:
        return dict(BUILTIN_PRESETS[name])
    return _read_state(path)["presets"].get(name)


def blank_preset() -> dict:
    """未选择方案时的空预设：所有字段都是"未设置"，不借用材料默认值。"""
    return {
        "name": "",
        **{key: DEFAULTS[key] for key in _FIELDS},
        "processing": None,
        "refine_recipe": None,
        "mask_recipe": "",
        "sample_elements": "",
        "sample_elements_required": "",
        "sample_elements_possible": "",
        "warnings": [],
    }


def resolve_preset(raw) -> dict:
    """补齐默认值并把几何 key 校验成 CONFIGS 里存在的条目。

    返回的 dict 带 `warnings`（运行时提示，不写回文件）。几何为空 =
    本方案不指定几何（保持当前几何）；非空但不存在时退回 DEFAULT_CONFIG，
    避免一个删掉的配置条目让预设整体不可用。
    """
    from xrd_toolkit.config import CONFIGS, DEFAULT_CONFIG
    preset = _clean_preset(raw)
    warnings = []
    if preset["geometry"] and preset["geometry"] not in CONFIGS:
        scene_geom = SCENES.get(preset.get("scene"), {}).get("geometry", "")
        fallback = (scene_geom if scene_geom in CONFIGS else
                    DEFAULT_CONFIG if DEFAULT_CONFIG in CONFIGS
                    else next(iter(CONFIGS), DEFAULT_CONFIG))
        warnings.append(
            f"几何配置 {preset['geometry']!r} 不存在，已改用 {fallback}")
        preset["geometry"] = fallback
    preset["warnings"] = warnings
    return preset


def mask_refs_dir() -> Path:
    """方案里"只写文件名"的掩膜默认目录（与掩膜工作台保存默认一致）。"""
    return paths.default_outputs_dir() / "masks"


def resolve_mask_ref(ref):
    """方案里的掩膜引用 → Path：名字按 outputs/masks 解析，路径原样。

    2026-11-17 起方案同时接受两种写法：只写文件名（内置方案的老写法，
    放在 outputs/masks 下）或写完整路径（~/… 可搬）。原位工作台与掩膜
    工作台的兜底都走这一个口，免得两处各解各的。
    """
    text = str(ref or "").strip()
    if not text:
        return None
    path = Path(text).expanduser()
    if path.is_absolute() or "/" in text or "\\" in text:
        return path
    return mask_refs_dir() / path


def mask_ref(path) -> str:
    """Path → 方案里的掩膜引用：outputs/masks **直属**的只存文件名，其它存 ~/…。

    只把"直接躺在 masks 目录下"的文件写成裸名字；子目录里的文件写完整
    路径——裸名字会被 `resolve_mask_ref` 当成 masks 下的名字，子目录写
    成相对路径又会跟当前工作目录纠缠。
    """
    p = Path(path).expanduser()
    try:
        rel = p.resolve().relative_to(mask_refs_dir().resolve())
        if rel.parent == Path("."):
            return rel.name
    except (OSError, ValueError):
        pass
    try:
        rel = p.resolve().relative_to(Path.home().resolve())
        return "~" if str(rel) == "." else "~/" + str(rel)
    except (OSError, ValueError):
        return str(p)


def preset_phase_library(preset) -> Path:
    """预设的相库目录；空/不存在时退回内置精选相库。"""
    raw = str((preset or {}).get("phase_library") or "").strip()
    fallback = paths.phase_library_dir()
    path = Path(raw).expanduser() if raw else fallback
    return path if path.is_dir() else fallback


def get_preset(name=None, path=None) -> dict:
    """按名字取规范化后的预设。

    空名字 = 没有选择方案 → 返回空预设（所有字段未设置）；名字存在但
    找不到（被删/手写错）时退回内置示例，保持旧调用的兜底行为。
    """
    target = str(name or "").strip()
    if not target:
        return blank_preset()
    raw = raw_preset(target, path)
    if raw is None:
        raw = dict(BUILTIN_PRESETS[LAB_PRESET_NAME])
    return resolve_preset(raw)


def active_preset_name(path=None) -> str:
    """上次使用的 preset 名；没有记录/失效时回到默认实验室内置方案。"""
    return _read_state(path)["active"] or DEFAULT_ACTIVE_PRESET


def set_active_preset(name, path=None) -> None:
    """记住当前预设（下次启动直接接上）。名字必须是已有预设。"""
    name = str(name).strip()
    if name not in preset_names(path):
        raise ValueError(f"预设 {name!r} 不存在")
    state = _read_state(path)
    state["active"] = name
    _write_state(state, path)


def save_user_preset(name, preset, path=None) -> bool:
    """保存/覆盖一份用户预设；返回 True = 新增，False = 覆盖。

    内置预设不可覆盖（抛 ValueError）；名称为空也抛 ValueError。
    """
    name = str(name).strip()
    if not name:
        raise ValueError("预设名称不能为空")
    if name in BUILTIN_PRESETS:
        raise ValueError(f"{name!r} 是内置预设，不能覆盖；换个名字")
    state = _read_state(path)
    clean = _clean_preset(dict(preset, name=name), fallback_name=name)
    clean["name"] = name
    is_new = name not in state["presets"]
    state["presets"][name] = clean
    _write_state(state, path)
    return is_new


def remove_user_preset(name, path=None) -> bool:
    """删除一份用户预设；返回是否真的删了。

    内置预设抛 ValueError；删除当前预设时 active 退回内置默认。
    """
    name = str(name).strip()
    if name in BUILTIN_PRESETS:
        raise ValueError(f"{name!r} 是内置预设，不能删除")
    state = _read_state(path)
    if name not in state["presets"]:
        return False
    del state["presets"][name]
    if state["active"] == name:
        state["active"] = ""
    _write_state(state, path)
    return True


def migrate_legacy_recipes(path=None) -> int:
    """把旧 `recipes.json` 的命名处理设置一次性迁成用户预设。

    2026-11-11 起 UI 不再有独立的"配方"：处理设置只跟着预设走。迁移以
    当前活动预设为模板（几何 / 相库 / 原位目录 / 掩膜工程照搬），只把
    `processing` 换成旧配方，名字用配方名。已有同名预设或与内置预设
    重名时跳过；空扫相减/全关的旧条目没有可迁的设置，也跳过。

    迁完在预设文件里写 `legacy_recipes_imported=true`，以后不再重复；
    `recipes.json` 原样保留作备份。返回本次新建的预设数。
    """
    state = _read_state(path)
    if state.get("legacy_recipes_imported"):
        return 0
    legacy = recipes.load_all()
    base = get_preset(state["active"], path)
    imported = 0
    for name, recipe in legacy.items():
        key = str(name).strip()
        if not key or key in BUILTIN_PRESETS or key in state["presets"]:
            continue
        values = {field: base.get(field, DEFAULTS[field]) for field in _FIELDS}
        values["processing"] = recipe
        values["mask_recipe"] = str(base.get("mask_recipe") or "")
        required, possible = _preset_elements(base)
        values["sample_elements_required"] = required
        values["sample_elements_possible"] = possible
        clean = _clean_preset({**values, "name": key}, fallback_name=key)
        if not clean.get("processing"):
            continue
        clean["name"] = key
        state["presets"][key] = clean
        imported += 1
    state["legacy_recipes_imported"] = True
    _write_state(state, path)
    return imported
