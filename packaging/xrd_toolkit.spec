# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（0.1 试用版，2026-10-03）。

产物（onedir）：
    macOS   → dist/CXRD Kit.app（未签名：首次打开要"右键 → 打开"，
              写进试用指南；macOS 13 起，PySide6 6.11 的下限）
    Windows → dist/CXRD Kit/（整个文件夹压 zip 发，里面的
              "CXRD Kit.exe" 双击即用）

为什么 onedir 不用 onefile：onefile 每次启动都要把 ~1 GB 解包到临时
目录——启动慢十几秒、杀毒软件也更容易误报。"打不开"是试用版最怕的
死法，体积换稳定，值。

必须随包的"非代码"物（少一样坏一样，全是打包前审计出来的）：
  * pyFAI/resources/calibration/*.D —— LaB₆ 理论环数据；缺了
    get_calibrant("LaB6") 抛 BadCalibrantName，校准功能整个不可用
  * matplotlib 的 mpl-data —— 除自绘工具栏图标用的 4 个 PNG 之外，
    还有 DejaVu Sans 字体（rcParams 的第一选择）
  * PySide6 的 qtbase_zh_CN.qm —— 标准按钮（确定/取消/是/否）的中文
    翻译；缺了静默退回英文
  * fabio 全部格式编解码器 —— 它是 importlib 按名单动态注册的，
    PyInstaller 的静态分析找不到（tif/edf/cbf 全靠它读）
  * pyFAI.ext.*（cython 扩展）—— 缺了积分会静默退回 numpy 实现
    （功能在、慢几倍，最难查的那种"坏"）

构建（在仓库根跑；dist/ 与 build/ 已 gitignore）：
    pip install -c packaging/constraints.txt . pyinstaller
    pyinstaller packaging/xrd_toolkit.spec --noconfirm
"""
import sys
from pathlib import Path

from PyInstaller.utils.hooks import (collect_data_files,
                                     collect_dynamic_libs,
                                     collect_submodules)

HERE = Path(SPECPATH)              # packaging/（PyInstaller 注入的全局）
ROOT = HERE.parent                 # 仓库根
MAC = sys.platform == "darwin"
# 版本号从包里读（唯一出处 = src/xrd_toolkit/__init__.py 的 __version__；
# 写第二份字面量，下一个版本就会漂）
import re
VERSION = re.search(r'__version__ = "([^"]+)"',
                    (ROOT / "src" / "xrd_toolkit" / "__init__.py")
                    .read_text(encoding="utf-8")).group(1)

# Windows exe 的版本资源（SignPath 要求 ProductName/ProductVersion 等元数据）。
# 只对非 macOS 生效；macOS 的 Info.plist 已经由 BUNDLE 处理。
version_arg = None
if not MAC:
    parts = [int(x) for x in re.findall(r"\d+", VERSION)][:4]
    parts = (parts + [0, 0, 0, 0])[:4]
    version_arg = str(Path(workpath) / "version_info.txt")
    Path(version_arg).parent.mkdir(parents=True, exist_ok=True)
    Path(version_arg).write_text(
        "VSVersionInfo(\n"
        f"  ffi=FixedFileInfo(filevers={tuple(parts)}, "
        f"prodvers={tuple(parts)}, mask=0x3f, flags=0x0, "
        "OS=0x40004, fileType=0x1, subtype=0x0, date=(0,0)),\n"
        "  kids=[\n"
        "    StringFileInfo([StringTable('040904B0', [\n"
        "      StringStruct('CompanyName', 'BIAN Chenze'),\n"
        "      StringStruct('FileDescription', 'CXRD Kit'),\n"
        f"      StringStruct('FileVersion', '{VERSION}'),\n"
        "      StringStruct('InternalName', 'CXRD Kit'),\n"
        "      StringStruct('LegalCopyright', "
        "'MIT License (c) 2026 BIAN Chenze'),\n"
        "      StringStruct('OriginalFilename', 'CXRD Kit.exe'),\n"
        "      StringStruct('ProductName', 'CXRD Kit'),\n"
        f"      StringStruct('ProductVersion', '{VERSION}')])]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n",
        encoding="utf-8")

datas = []
# ① pyFAI 的整棵 resources/（≈1.8 MB，全收不亏）：
#    calibration/  LaB₆ 等标样理论环（校准页的命根子）
#    sensors/      传感器材料表——**第一次打包就栽在这**：detectors 的
#                  import 链在启动时就读它，缺了直接 FileNotFoundError
#                  （自检在冻结包里当场逮到，见 selftest.py）
#    elements/     散射因子表（后续功能会用）
#    gui/、openCL/ 前端与 GPU 内核（本应用不用，但小，留着免踩）
datas += collect_data_files("pyFAI",
                            includes=["resources/*/*", "resources/*"])
# ② matplotlib 数据面：自绘工具栏的 4 个图标 PNG + DejaVu 字体
datas += collect_data_files(
    "matplotlib",
    includes=["mpl-data/images/*.png",
              "mpl-data/fonts/ttf/DejaVuSans*.ttf"])
# ③ Qt 标准按钮的中文翻译
datas += collect_data_files("PySide6", includes=["translations/qtbase_zh_CN.qm"])
# ④ 随包的文档与合规文件（「帮助 → 使用说明」「关于 → 第三方许可」
#    直接打开它们；放**包目录**下，paths.shipped_file 按此查找）
datas += [(str(ROOT / "docs" / "使用说明.html"), "xrd_toolkit"),
          (str(HERE / "THIRD_PARTY_NOTICES.txt"), "xrd_toolkit"),
          # 运行时窗口图标（Windows 任务栏用；见 app._set_app_icon）
          (str(HERE / "icon.png"), "xrd_toolkit")]
# ⑤ 参考 CIF：精修 / 物相 / 原位三个工作台的默认相库（paths.structures_dir）
datas += [(str(ROOT / "data" / "structures"), "xrd_toolkit/data/structures")]
# ⑤b 内置精选相库（2026-11-11 用户第 10 条，paths.phase_library_dir）
datas += [(str(ROOT / "data" / "phase_library"),
           "xrd_toolkit/data/phase_library")]
# ⑤c 扩展相库的离线兜底包（2026-12-02，paths.phase_packs_dir）
datas += [(str(ROOT / "docs" / "phase_libraries"),
           "xrd_toolkit/data/phase_library_packs")]
# ⑥ pymatgen（CIF 解析、结构因子；2026-10-30 起是 GUI 分析工作台的核心依赖）
datas += collect_data_files("pymatgen")
binaries = collect_dynamic_libs("spglib")

hiddenimports = []
hiddenimports += collect_submodules("fabio")        # 动态注册的格式表
hiddenimports += collect_submodules("pyFAI.ext")    # cython 加速模块
hiddenimports += ["silx.image.marchingsquares"]     # pyFAI.goniometer 的硬依赖
# pymatgen（2026-12-07 瘦身）：只钉我们真的用到的子模块，不再
# collect_submodules 整包——整包会把 pandas/plotly/sympy 一起拖进来。
# 实测（2026-12-07）：CIF 读取、SpacegroupAnalyzer、XRDCalculator 在
# 阻断 pandas/plotly/lxml/sympy 的进程里仍能跑。
hiddenimports += [
    "pymatgen.core",
    "pymatgen.core.periodic_table",
    "pymatgen.symmetry.analyzer",
    "pymatgen.symmetry.groups",
    "pymatgen.analysis.diffraction.xrd",
    "pymatgen.io",
    "pymatgen.io.cif",
]
hiddenimports += collect_submodules("spglib")
# 函数内延迟导入的新工作台（显式钉住，别指望静态分析全收）
hiddenimports += ["xrd_toolkit.gui.refine_workbench",
                  "xrd_toolkit.gui.phase_workbench",
                  "xrd_toolkit.gui.workbench_page",
                  "xrd_toolkit.gui.insitu_workbench",
                  "xrd_toolkit.gui.wh_view",
                  "xrd_toolkit.gui.report_export",
                  "xrd_toolkit.services.analysis_report",
                  "xrd_toolkit.simulation.insitu",
                  "xrd_toolkit.simulation.insitu_plots",
                  "xrd_toolkit.simulation.phase_search"]

# 明确不要的：装不下也用不到的大件/开发件（tkinter 是 PyInstaller 经典
# 误收项；tkagg 后端我们不选——matplotlib.use("qtagg") 钉死了）
# 2026-12-07 包体瘦身（实测：CIF/对称/XRDCalculator/fabio 读 TIFF 不需要
# 下列 Python 包；pyFAI.ext 必须保留，否则积分会静默退回 numpy 慢路径）。
# Qt 侧 app 只用 QtCore/QtGui/QtWidgets；PySide6 hook 会把 Qml/Quick/
# Pdf/OpenGL/Network 等整棵收进来，这里显式排掉（验收：selftest + 真数据）。
excludes = ["tkinter", "PyQt5", "PyQt6", "PySide2", "IPython",
            "matplotlib.backends._backend_tk",
            "pandas", "plotly", "sympy", "hdf5plugin", "lxml",
            "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
            "PySide6.QtQuickControls2", "PySide6.QtPdf",
            "PySide6.QtPdfWidgets", "PySide6.QtOpenGL",
            "PySide6.QtOpenGLWidgets", "PySide6.QtNetwork",
            "PySide6.QtDBus", "PySide6.QtTest", "PySide6.QtUiTools",
            "PySide6.QtPrintSupport", "PySide6.QtMultimedia",
            "PySide6.QtCharts", "PySide6.QtDataVisualization",
            "PySide6.QtPositioning", "PySide6.QtSerialPort",
            "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtHelp",
            "PySide6.QtDesigner", "PySide6.QtVirtualKeyboard",
            "PySide6.QtSpatialAudio"]

a = Analysis(
    [str(HERE / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)

# 2026-12-07 瘦身：PySide6 的 hook 会把整棵 Qt 框架收进来，excludes 只能
# 去掉 Python 模块，去不掉 .framework。这里按目标路径过滤——app 只用
# QtCore/QtGui/QtWidgets；QtGui 在 macOS 上还链接 QtDBus，保留它。
# 验收：selftest + 真数据探针；缺了 QtGui/QtWidgets 会在启动时立刻炸。
_DROP_QT = (
    "QtQml", "QtQmlMeta", "QtQmlModels", "QtQmlWorkerScript",
    "QtQuick", "QtQuickControls2", "QtQuickWidgets",
    "QtPdf", "QtPdfWidgets", "QtOpenGL", "QtOpenGLWidgets",
    "QtNetwork", "QtPrintSupport",
    "QtTest", "QtUiTools", "QtVirtualKeyboard", "QtVirtualKeyboardQml",
    "QtMultimedia", "QtMultimediaWidgets", "QtCharts",
    "QtDataVisualization", "QtPositioning", "QtSerialPort",
    "QtBluetooth", "QtNfc", "QtHelp", "QtDesigner", "QtSpatialAudio",
)


# Windows 的 PySide6 把 Qt 库直接放成 PySide6/Qt6Pdf.dll，插件在
# PySide6/plugins/<目录>；这些目录只有 Qml/虚拟键盘/数据库等用得到。
_DROP_QT_PLUGIN_DIRS = {
    "qmltooling", "virtualkeyboard", "sqldrivers", "designer",
    "renderers", "assetimporters", "sceneparsers", "geometryloaders",
    "position", "canbus", "tls", "multimedia",
}


def _qt_stem(name) -> str:
    stem = str(name).split(".")[0]
    if stem.startswith("Qt6"):
        stem = stem[3:]          # Qt6Pdf.dll → Pdf
    return stem


def _is_dropped_qt(entry) -> bool:
    dest = str(entry[0]).replace("\\", "/")
    parts = dest.split("/")
    if len(parts) >= 4 and parts[:3] == ["PySide6", "Qt", "lib"]:
        return _qt_stem(parts[3]) in _DROP_QT
    if (len(parts) >= 3 and parts[0] == "PySide6"
            and parts[1] == "plugins" and parts[2] in _DROP_QT_PLUGIN_DIRS):
        return True
    # Resources 下的顶层同名符号链接 / Windows 的 Qt6Xxx.dll
    return bool(parts) and _qt_stem(parts[0]) in _DROP_QT


a.binaries = [entry for entry in a.binaries if not _is_dropped_qt(entry)]
a.datas = [entry for entry in a.datas if not _is_dropped_qt(entry)]

pyz = PYZ(a.pure)

icon = str(HERE / ("icon.icns" if MAC else "icon.ico"))
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="CXRD Kit",
    debug=False,
    strip=False,
    upx=False,               # UPX 压出来的 exe 是杀毒误报重灾区，别开
    console=False,           # 双击不弹黑窗口
    icon=icon,
    version=version_arg,     # Windows 版本资源；macOS 为 None
)
coll = COLLECT(
    exe, a.binaries, a.datas,
    strip=False, upx=False,
    name="CXRD Kit",
)

if MAC:
    app = BUNDLE(
        coll,
        name="CXRD Kit.app",
        icon=str(HERE / "icon.icns"),
        bundle_identifier="io.github.xyyzzc3.cxrdkit",
        info_plist={
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "CFBundleDisplayName": "CXRD Kit",
            "NSHighResolutionCapable": True,
            # PySide6 6.11 的轮子下限就是 macOS 13（见 constraints）
            "LSMinimumSystemVersion": "13.0",
            "NSHumanReadableCopyright":
                "MIT License · 2026 BIAN Chenze",
        },
    )
