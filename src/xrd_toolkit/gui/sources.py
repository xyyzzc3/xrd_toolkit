"""文件栏条目的"数据来源"：一个条目是原始文件，还是某个阶段的产物。

为什么单独一个模块（2026-09-25 加"阶段文件夹"）：文件栏从"只有原始文件"
变成"原始文件 + 各组产物"，而读勾选集合的地方有六处（出图 / 批量扣背景 /
对比 / 热图 / 导出 / 校准取标样）。这六处如果各写一遍"这个条目是文件还是
产物、该去哪儿取数"，必然漏一处——而且漏了**不报错**：拿产物当原始文件去
重新积分，屏幕上照样有曲线，只是悄悄换了口径。所以只留这一份定义：

    Source(path, kind, key, display, item)
      kind = "raw" 原始文件：按**当前设置**走老路（积分、产物缓存、扣背景）
             "1d"  1D 产物：明确用那一份（不重算、不扣背景）
             "bg"  扣背景产物：明确用那一批的那一份

产物条目带的是**产物键**（建分组时记下的），所以取数不重算键、不比对
设置——用户在界面上勾的就是他要的那一份。

条目的 Qt 数据槽：UserRole = 全路径（老约定，一切按路径找面板/锚点的
代码都还认它），另外两个新槽见 SOURCE_KIND_ROLE / SOURCE_KEY_ROLE。
"""
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt

from xrd_toolkit.cli import CURVE_EXTS
from xrd_toolkit.services import stage_cache

RAW = "raw"        # 原始数据
ONED = "1d"        # 1D 产物
BG = "bg"          # 扣背景产物
MASKED2D = "masked2d"   # 掩膜后的 2D（manifest：原始图 + mask）
CURVE = "curve"    # 外部 1D 文本曲线（2026-12-02）：现成曲线，不走积分

SOURCE_KIND_ROLE = Qt.UserRole + 1     # 条目属于哪个阶段
SOURCE_KEY_ROLE = Qt.UserRole + 2      # 产物键（raw 条目为 None）

KIND_TAIL = {ONED: "1D", BG: "处理产物", MASKED2D: "掩膜 2D",
             CURVE: "外部1D"}           # 条目名后缀 = 导出文件名尾缀

# 日志里"这一条是从哪儿来的"的说法（与名字后缀分开：后缀要短，说明要清楚）
KIND_TEXT = {ONED: "1D 产物", BG: "处理产物",
             MASKED2D: "掩膜后的 2D", CURVE: "外部 1D 曲线"}


def curve_key(path) -> str:
    """外部 1D 曲线的稳定键（同时用于面板键与处理产物的血缘）。"""
    return "curve:" + str(Path(path).expanduser().resolve())


def set_item_source(item, path, kind: str = RAW, key: str = None) -> None:
    """给条目写上来源三件套（路径 / 阶段 / 产物键）。

    普通导入（kind=RAW、没给 key）时按后缀自动认外部 1D 文本：这类文件
    是现成曲线，不能当 2D 图去积分（2026-12-02）。
    """
    if kind == RAW and key is None \
            and Path(path).suffix.lower() in CURVE_EXTS:
        kind, key = CURVE, curve_key(path)
    item.setData(0, Qt.UserRole, str(path))
    item.setData(0, SOURCE_KIND_ROLE, kind)
    item.setData(0, SOURCE_KEY_ROLE, key)


def make_source(path, display: str = None, kind: str = RAW, key: str = None,
                item=None) -> SimpleNamespace:
    """手工造一个 Source（测试/脚本直接给面板绑一组来源时用）。

    界面上真正的条目一律走 source_of（从 Qt 数据槽里读）；这个入口只给
    "不经过文件栏也要让面板动起来"的场合，比如单元测试手工置
    dock.heat_files / dock.compare_files。
    """
    p = Path(path) if not isinstance(path, Path) else path
    return SimpleNamespace(item=item, path=str(p), kind=kind, key=key,
                           display=display or p.name)


def panel_display(source) -> str:
    """图面板标题 / 默认存盘名用的显示名。

    掩膜 2D 的文件栏条目为了说明“掩膜工程有没有保存”，名字里带
    ` · 掩膜 2D（未保存掩膜工程）`；做成 1D 之后这个名字就不该再跟着走，
    只留原始文件名。
    """
    text = (getattr(source, "display", None)
            or Path(getattr(source, "path", "")).name)
    if getattr(source, "kind", None) == MASKED2D:
        # 新后缀 + 旧会话里的英文后缀都认（改名兼容）
        for tail in (f" · {KIND_TAIL[MASKED2D]}", " · Mask2D",
                     " · 掩膜 2D"):
            if tail in text:
                text = text.split(tail, 1)[0]
                break
    return text


def source_of(item) -> SimpleNamespace:
    """条目 → Source（纯读，改不了东西）。"""
    if item is None:
        return None
    return SimpleNamespace(
        item=item,
        path=item.data(0, Qt.UserRole),
        kind=item.data(0, SOURCE_KIND_ROLE) or RAW,
        key=item.data(0, SOURCE_KEY_ROLE),
        display=item.text(0),
    )


def all_sources(window) -> list:
    """文件栏里全部**叶子**条目（不论勾没勾），按树上的先后顺序。

    组节点不是条目（它没有来源三件套）：勾组 = 勾组里全部子项，由文件坞
    负责展开，所以这里往下走一层就只会看到叶子。
    """
    out = []

    def walk(node):
        for i in range(node.childCount()):
            child = node.child(i)
            if child.data(0, SOURCE_KIND_ROLE) is None:
                walk(child)          # 组节点：往下走
            else:
                out.append(source_of(child))

    walk(window.file_list.invisibleRootItem())
    return out


def checked_sources(window) -> list:
    """文件栏里所有打对号的条目 → [Source, ...]（按树上的先后顺序）。

    对号仍然是唯一的选择表达。要跨组读勾选集合的地方（出图/批量扣背景/
    对比/热图/导出/校准取标样）都走它，别自己去遍历列表。
    """
    return [s for s in all_sources(window)
            if s.item.checkState(0) == Qt.Checked]


def first_checked_source(window, kinds):
    """文件栏里第一条勾选、且 kind 在 kinds 里的来源（没有则 None）。

    进入单对象工作台（校准/掩膜/物相/精修）时用它选"当前对象"：
    勾选是唯一的选择表达（2026-11-12 用户：勾了 B 进功能还是 A，
    根因是各工作台都回落到"列表第一条"）。按文件栏显示顺序取第一条，
    这样"选哪条"在列表里看得见、可预期。
    """
    wanted = set(kinds)
    for source in checked_sources(window):
        if source.kind in wanted:
            return source
    return None


def is_rawlike(kind) -> bool:
    """这个来源是否像“一张会算 1D 的图”（原始图 / 掩膜后的 2D）。

    产物（1D / 处理产物）是现成曲线，不能再积分；masked 2D 是 2D 数据，
    可以出 2D、1D、剖面、瀑布。
    """
    return kind in (RAW, MASKED2D)


def source_id(source) -> str:
    """条目的稳定身份 = 面板键的后半段。

    原始图与掩膜后的 2D 都用**自己的路径**（manifest 是真实文件，
    1D 缓存/面板键天然区分）；外部 1D 曲线用它的 "curve:<路径>" 键；
    其余产物用 "阶段#键"。
    """
    if is_rawlike(source.kind):
        return str(source.path)
    if source.kind == CURVE:
        return str(source.key)
    return f"{source.kind}#{source.key}"


def file_bar_id_from_curve_key(key):
    """曲线下拉键 → 文件栏 source id；不是文件栏条目时返回 None。

    物相/精修的曲线下拉键：打开的面板 = "1D|<id>"，产物 = "product:<id>"；
    手工载入的文本曲线 = "file:..."，没有文件栏行。
    """
    key = str(key or "")
    if key.startswith("1D|"):
        return key.split("|", 1)[1]
    if key.startswith("product:"):
        return key[len("product:"):]
    return None


def path_of(source):
    """产物条目对应的**源文件**路径（锚点、日志、默认文件名都用它）。"""
    return source.path


def load_product(source):
    """产物条目的曲线 (tth, intensity)；读不到（被删/坏了）→ None。

    raw 条目没有"现成的一份"——它要走各自的老路（积分 / 当前设置的
    扣背景产物），这里只负责产物条目。外部 1D 文本是**现成曲线**，
    直接读文件（不复制进缓存；文件改了下次打开就是新内容）。
    """
    if is_rawlike(source.kind):
        return None
    if source.kind == CURVE:
        from xrd_toolkit.services.curve_loader import load_curve_file
        try:
            return load_curve_file(source.path)
        except (OSError, ValueError):
            return None
    return stage_cache.load_by_key(source.kind, source.key)


def describe_source(source) -> str:
    """日志/标题里说清"这一条是从哪儿来的"（用户 2026-09-25：照旧用，
    但日志要说一句——用哪一份得看得见）。"""
    if source.kind == RAW:
        return "原始数据"
    return KIND_TEXT.get(source.kind, source.kind)
