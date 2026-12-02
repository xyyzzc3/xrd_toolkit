"""项目路径的唯一出处（2026-10-02；打包适配 2026-10-03）。

以前 GUI 的导出 / 存图 / .poni / 看门狗用**相对路径** `Path("outputs")`
——相对谁？看进程的工作目录。用户机器上把 PyCharm 运行配置的工作目录设成
`src/xrd_toolkit/gui` 跑了一次批量导出，文件就落进了源码树里，磁盘上真的
出现了两个 outputs（2026-10-02 用户报告）。现在一律从这里取：路径由代码
位置推算，"从哪启动都对"；测试/脚本也能用 XRD_OUTPUTS 整体换到临时目录
（与 stage_cache 的 XRD_STAGE_CACHE、recipes 的 XRD_RECIPES 同一套规矩）。

打包（PyInstaller，2026-10-03）后又多一层：`__file__` 落在 .app / 安装
目录**内部**——只读、升级即换，绝不能当用户数据位置。所以分两支：
没打包 = 现状（仓库根/outputs，测试与脚本全靠它）；打包后 = "用户找得到、
写得进"的地方（见 default_outputs_dir 里的选择理由）。
"""
import os
import sys
from pathlib import Path

# 是否跑在 PyInstaller 打出来的包里（源码直跑 / 测试 / 脚本都是 False）
FROZEN = bool(getattr(sys, "frozen", False))

# src/xrd_toolkit/paths.py → 仓库根（stage_cache 的 parents[3] 是同一处，
# 它现在也改从这里取，别再多算一份）。**只有开发模式拿它当数据位置**。
ROOT = Path(__file__).resolve().parents[2]

# 打包后的用户数据目录名（导出、产物缓存、配方、崩溃现场都住里面）
APP_DIR_NAME = "XRD_Toolkit"


def structures_dir() -> Path:
    """参考 CIF 目录：打包后在包目录，开发时在仓库 data/structures。

    2026-10-30：精修/物相/原位三个工作台默认要读这些 CIF，所以它们
    必须随包（spec 把它们放到 xrd_toolkit/data/structures）。
    2026-11-03：和 shipped_file 一样加“当前目录”兜底——CI 是
    `pip install .`（非 editable）后从仓库根跑快测试，ROOT 指到
    site-packages，`data/structures` 不在包里会 FileNotFoundError。
    """
    packaged = Path(__file__).resolve().parent / "data" / "structures"
    if packaged.is_dir():
        return packaged
    for base in (ROOT, Path.cwd()):
        candidate = base / "data" / "structures"
        if candidate.is_dir():
            return candidate
    return ROOT / "data" / "structures"


def phase_library_dir() -> Path:
    """内置精选相库目录（2026-11-11 用户第 10 条）。

    随包带一套常见无机/电池相（几十张 CIF），物相工作台的 [内置相库]
    直接指向这里；用户自己的相库仍用 [选目录…]。打包后在
    `xrd_toolkit/data/phase_library`（spec 与 structures 同一套），
    开发时在仓库根 `data/phase_library`；CI `pip install .` 后也一样
    加当前目录兜底。
    """
    packaged = Path(__file__).resolve().parent / "data" / "phase_library"
    if packaged.is_dir():
        return packaged
    for base in (ROOT, Path.cwd()):
        candidate = base / "data" / "phase_library"
        if candidate.is_dir():
            return candidate
    return ROOT / "data" / "phase_library"


def phase_packs_dir() -> Path:
    """扩展相库的离线兜底目录（2026-12-02）。

    打包后在 `xrd_toolkit/data/phase_library_packs`（spec 从
    `docs/phase_libraries` 收进来）；开发时在仓库 `docs/phase_libraries`。
    在线 manifest 超时/未发布时，管理页改读这里的 `index.json`。
    """
    packaged = (Path(__file__).resolve().parent
                / "data" / "phase_library_packs")
    if packaged.is_dir():
        return packaged
    for base in (ROOT, Path.cwd()):
        candidate = base / "docs" / "phase_libraries"
        if candidate.is_dir():
            return candidate
    return ROOT / "docs" / "phase_libraries"


def default_outputs_dir(frozen: bool = None, platform: str = None,
                        home: Path = None) -> Path:
    """产物根目录的默认值（纯函数——三个分支可直接单测）。

    开发模式：仓库根/outputs——现状一个字不改（测试全按它写的）。
    打包后：
      macOS   → ~/XRD_Toolkit——**故意不进"文档"**：一是 Documents 属于
                macOS 的 TCC 保护目录，未签名应用会多弹一次系统授权；
               二是用户若开了"桌面与文档"iCloud 同步，实验数据会被传上
               云——数据不出本机是这个项目的底线。个人文件夹是访达
               第一屏，告诉客户"打开你的个人文件夹"就够了。
      Windows → ~/Documents/XRD_Toolkit——没有 TCC 这回事，"文档"就是
                大家找文件的地方。
      其它    → ~/XRD_Toolkit（照 macOS）。
    导出弹窗里显示的是**完整绝对路径**（plot_export 的目录框），客户
    一眼能看到文件会去哪。
    """
    frozen = FROZEN if frozen is None else frozen
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else home
    if not frozen:
        return ROOT / "outputs"
    if platform == "win32":
        return home / "Documents" / APP_DIR_NAME
    return home / APP_DIR_NAME


def shipped_file(name: str, dev_relative: str):
    """随包数据文件的定位：打包后看包目录，开发时看仓库里的位置。

    PyInstaller 把 datas 放进包目录（macOS 的 .app 里就是
    Contents/Resources/xrd_toolkit/），开发时文件还在仓库里各就各位
    （docs/使用说明.html、packaging/THIRD_PARTY_NOTICES.txt）。
    按顺序找：包目录 → 代码位置推算的仓库根 → 当前目录。
    都找不到返回 None（调用方记一行日志，不崩）。

    为什么不用 sys._MEIPASS：macOS 的 .app 里 datas 落在 Resources/、
    而 _MEIPASS 指向 Frameworks/，拼出来的路径是错的（PyInstaller 的
    已知坑）；按包目录找在三种平台上都成立。

    为什么还要"当前目录"这一层：CI 与"装到 site-packages 但人在仓库里
    跑测试"这种组合下，ROOT 指向 Python 安装目录、仓库根推算不出来——
    2026-10-03 rc6 三平台快测试全红就是栽在这。打包后永远是第一层命中，
    这一层碰不到。
    """
    packaged = Path(__file__).resolve().parent / name
    if packaged.is_file():
        return packaged
    for base in (ROOT, Path.cwd()):
        candidate = base / dev_relative
        if candidate.is_file():
            return candidate
    return None


# 数据导出、图片保存、看门狗现场、.poni 默认都落这里
OUTPUTS_DIR = Path(os.environ.get("XRD_OUTPUTS", default_outputs_dir()))
