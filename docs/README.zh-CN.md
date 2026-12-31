# XRD Toolkit

XRD 数据处理工具箱：既支持读取 `.tif` / `.edf` / `.cbf` / `.img` / `.sfrm`
/ `.mar3450` 等二维衍射数据，用标样做几何校准（默认 LaB₆，内置 CeO₂、Si
等常用标样）并积分成标准 1D 粉末谱；也支持直接导入现成的 1D 曲线。之后
可做寻峰、单峰/全谱峰形拟合、物相筛选、Le Bail/结构精修、CIF 理论谱模拟
和序列批处理（原位、加热、合成等逐帧序列）。同一套引擎驱动 PySide6
桌面界面与命令行脚本。

[English README](../README.md) · [试用者上手图文](使用说明.html)
（程序内：帮助 → 使用说明，快捷键 F1）· [长文档](NOTES.zh-CN.md) ·
[更新记录](../CHANGELOG.md) · [引用](../CITATION.cff) ·
[展示页](https://xyyzzc3.github.io/xrd_toolkit/)

<img src="../showcase/gui/gui_insitu.png" width="100%" alt="序列批处理工作台：相表、紧凑结果表与相分数趋势">

## 能做什么

- **2D → 校准后的 1D**：用 LaB₆（默认）、CeO₂、Si 等内置标样做几何精修；
  支持偏心束、部分环和 36 扇区方位均匀性分析；每次校准报告环位偏差、
  完整环数和逐环晶格常数离散度。
- **积分前掩膜**：画笔/橡皮遮 beamstop、模块缝和坏点；自动检测孤立坏点；
  按束心参数化画直射光斑/束挡；按探测器上限标饱和像素；预览掩膜前后 1D；
  保存 `.mask.npz` / `.npy` / `.edf` 和可追溯的「掩膜 2D」。
- **1D 分析**：空扫相减、滑窗自动基线 + 手动锚点、平滑/裁剪、稳健寻峰、
  单峰拟合（Gaussian / Lorentzian / pseudo-Voigt / split-Pearson VII）、
  Scherrer 与 Williamson–Hall（可接 LaB₆ 仪器基线）。
- **外部 1D 曲线**：`.txt` / `.csv` / `.dat` / `.xy` / `.chi` / `.xye`
  拖进文件栏就是现成曲线（不积分），处理、对比、热图、物相和精修直接用。
- **物相筛选与晶胞**：观测峰对内置 41 张精选相库或自选 CIF 目录打分，
  周期表点选元素过滤、多相叠加；七晶系峰位晶胞精修，同时修 2θ 零位。
- **扩展相库可联网添加/更新**：物相工作台 `[相库…]` → `[刷新列表]` 即可
  看到在线发布的材料方向库（锂电正极、负极与电解质、金属与集流体、
  氧化物与陶瓷、MXene/Ti₃C₂Tₓ 峰位模板，含 Ti₃AlC₂ 与 Ti₃C₂Al、
  盐类/蒸发盐、矿物/造岩矿物）；点下载即在软件内安装，发布新库/新版本
  后刷新会出现「可下载 / 可更新」，**不用重新下载整个软件**。也支持
  zip 离线安装；库装在用户目录，可删除/切换，不写进程序包。
- **全谱拟合**：Thompson–Cox–Hastings 峰形 + Caglioti/Lorentzian 峰宽，
  Le Bail 或结构精修，其他相（多相）、原子坐标/占位、仪器基线、晶态相 wt%。
- **序列批处理**：批处理页默认是通用相表（任意 CIF、角色、结构因子/Le Bail、
  是否计入分数）；原位、加热、合成等逐帧序列都能跑，LMFP 是内置方案。
  方案可存/载为 JSON，背景模型/窗口和仪器来源可选，结果表默认紧凑列；
  四视图：趋势 / 汇总 / 单帧拟合 / 峰窗跟踪。每帧顺手做体检
  （饱和/零值/无束流标记，写进 CSV 与摘要，不自动跳帧）。
- **报告与方案**：一键生成自包含 HTML 报告；项目方案打包几何、第二相、
  帧序列目录/掩膜、相库和处理设置。
- **继续上次任务**：正常关窗自动存工作区（文件、勾选、页面、参数、锚点、
  开着的图），下次启动可继续，或改从某份已存方案开始。
- **桌面 + CLI**：校准、掩膜、1D、处理/对比、物相/精修/序列批处理工作台
  和报告共用一个引擎；脚本覆盖校准、积分、模拟和拟合作业。

## 下载即用

**最新版本**——GitHub Actions 构建的三平台独立应用（链接自动指向最新
Release）。升级时关闭旧程序，下载新版后替换**整个应用/整个文件夹**；
几何配置、方案与缓存在 `~/XRD_Toolkit`（Mac）或
`Documents\XRD_Toolkit`（Windows），不在程序目录，替换不会丢（不要只
覆盖 exe 或混合新旧 `_internal`）。

| 你的电脑 | 下载 |
|---|---|
| Windows 10/11 | [XRD-Toolkit-windows.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-windows.zip) |
| Mac（苹果芯片 M1…M4） | [XRD-Toolkit-macos-apple-silicon.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-macos-apple-silicon.zip) |
| Mac（Intel 处理器） | [XRD-Toolkit-macos-intel.zip](https://github.com/xyyzzc3/xrd_toolkit/releases/latest/download/XRD-Toolkit-macos-intel.zip) |

解压 → 双击。应用没有系统签名，第一次打开会被拦一下（Windows：更多信息 →
仍要运行；Mac：右键 → 打开）。图文步骤见 [《使用说明》](使用说明.html)
（zip 里也带一份，程序内 帮助 → 使用说明）。要求 macOS 13 起 / Windows 10 起；
下载约 100–150 MB，解压约 240–350 MB（视平台，以实际下载为准）。

## 快速上手

1. **打开**——`[打开…]` 选 `.tif` / `.edf` / `.cbf` 图像（整个文件夹也行）
2. **校准与掩膜（可选）**——在 `[校准]` 用标样标几何或导入 pyFAI `.poni`；
   用 `[掩膜]` 遮掉 beamstop 阴影、模块缝和固定坏点
3. **出图**——勾上文件 → `[1D]` → `[出图（勾选文件）]`
4. **导出**——`[导出数据]` → 两列 txt / `.chi` / 全部数据总表

内置几何覆盖第一条 LMFP 批次；数据已经校准且干净时可跳过第 2 步。
界面是中文，图和导出数据用英文标签。

## 序列批处理工作台

序列批处理页默认是通用多相页面：任意 CIF 列表，逐相设角色、晶胞/强度模型和是否
计入样品分数；LMFP 三相方案（富锂 / 贫锂 / Al 参考）只是内置方案，选中即
就地填好。方案保存/载入为 JSON，每相可设 B、尺寸、应变、初始晶胞、晶胞
范围和颜色。批量支持双起点稳健拟合、种子重锁和异常标记；本机 81 帧约
3.5 分钟。报告里的序列批处理汇总图和峰窗图按当前方案画；交叉对照脚本
`scripts/gsas2_insitu_crosscheck.py` 比较晶胞与相分数趋势。详见
《使用说明》第 11 节和 [NOTES.zh-CN.md](NOTES.zh-CN.md) 的
「LMFP 序列批处理三相批量」节。

## 截图

<table>
  <tr>
    <td align="center" width="33%">
      <img src="../showcase/gui/gui_calib.png" width="100%"><br>
      <sub>校准工作台：当前几何、对比位与引擎指标</sub>
    </td>
    <td align="center" width="33%">
      <img src="../showcase/gui/gui_mask.png" width="100%"><br>
      <sub>掩膜工作台：画笔/自动检测与掩膜前后 1D</sub>
    </td>
    <td align="center" width="33%">
      <img src="../showcase/gui/gui_refine.png" width="100%"><br>
      <sub>精修工作台：全谱拟合、仪器基线与参数表</sub>
    </td>
  </tr>
</table>

更多截图、拟合图和模拟图：[展示页](https://xyyzzc3.github.io/xrd_toolkit/) ·
[`showcase/`](../showcase/)。

## 从源码安装

<details>
<summary>环境、命令与 CLI 示例</summary>

```bash
conda env create -f environment.yml    # 一次
conda activate XRD_Toolkit_Environment
pip install -e .                       # numpy / scipy / matplotlib / fabio / pyFAI / PySide6 / pymatgen
python -m xrd_toolkit.gui              # 桌面界面
```

```bash
# 校准 + 积分单张图
python scripts/calibrate_integrate.py --file data/xxx.tif --wavelength 0.1223 --pixel 200 --dist0 1600
# 已有几何直接积分，或做扇区/瀑布分析
python scripts/integrate_pattern.py --file data/xxx.tif
python scripts/sector_waterfall.py --file data/xxx.tif --n-sectors 36
# 从 CIF 模拟理论谱
python scripts/simulate_xrd.py data/structures/Si_9008565.cif outputs/sim_Si.png
# 拟合 LaB6 标样（Le Bail 峰形 + 布拉格刻度）
python scripts/simulate_study.py fit
```

样例数据不在仓库里——用 `--file` 指向自己的图。脚本产物和缓存落在
`outputs/`（gitignored）；仓库只带代码、参考 CIF 和标样示例。
</details>

## 测试与目录

<details>
<summary>测试命令与源码树</summary>

```bash
python scripts/run_tests.py            # 全量，带看门狗
python scripts/run_tests.py --fast     # 单测 + 静态守卫
python scripts/run_tests.py --jobs 8   # GUI 套件分进程
python scripts/check_gui.py            # 真数据界面链路探针
```

合成图单测覆盖校准/积分、背景估计、分阶段缓存和界面接线；GUI 集成测试
用真实画布事件。

```
src/xrd_toolkit/   core · services · simulation · gui
scripts/           分析 CLI + 自检工具
packaging/         PyInstaller spec、图标、constraints
tests/             单元 + GUI 集成测试
data/structures/   参考 CIF（tracked）；data/*.tif 是本机样例
showcase/          README、说明书和网站用的精选图
docs/              说明书、长文档、中文 README
```
</details>

## 状态

**v0.4.0**（2026-12-31）是最新版本。本版以画图工作台、出版级图表外观、壁纸/
界面质感和热图升级为主：

- **画图工作台**：所有界面图（1D/2D/剖面/瀑布/对比/热图/物相/精修/原位/
  W-H/校准/掩膜）都可送入统一画图工作台；分类图树、同类型批量编辑、样式
  模板、预览缩放、文字/框/线/箭头/峰位/hkl 注释、文字/图例/峰标拖动、
  文字方向和反转、图上文字内联编辑、点击属性自动定位、撤销/重做、拼图与
  多图批量导出 PNG/TIF/PDF/SVG；只改工作台副本，不回写源图；五套固定浅色
  配色替代原先单一混色粉紫。
- **热图与图表外观**：独立热图默认、可选回放模式；热图与伴随 1D 行剖面
  等尺寸并排、行高亮和播放控制（播放/暂停、上一帧/下一帧、速度、行计数）；
  全图统一出版级默认样式（字体、坐标轴、刻度、线宽、图例、色标、英文标题
  与单位）及物相/精修出版风格模板。
- **界面与壁纸**：所有工作台改为中央堆叠页（退出不挤压/不重画底层图）、
  统一纸面外壳、按钮/关闭图标/直角接缝/无缝玻璃接缝、参数坞跟随当前图页、
  Windows/macOS 字体度量统一；壁纸在空工作区显示清晰主图、打开图/工作台
  自动柔焦，新增背景柔化滑块与暗图初始参数；隐藏重复的顶部帮助菜单栏和
  空闲底部条，欢迎页改由帮助/空工作区右键打开。
- **反馈与说明**：帮助 → 问题反馈、官网反馈表单（附件/隐私说明/GitHub
  issue 入口）；官网、说明书、发行说明和第三方许可声明同步更新。

官网、说明书、发行说明和第三方许可声明同步更新。下一步是 agent/MCP 接入
和更深的结构选项；ML 辅助物相/峰形分类仍放在最后。实验验证由同步辐射
LaB₆ + LMFP 工作覆盖；实验室光源与 Si 标样数据仍是独立的数据任务。

## 数据与隐私

所有计算都在**本机**完成：程序不上传数据、没有使用统计；只有你主动
打开相库管理页刷新/下载扩展库，或点 `帮助 → 检查更新` 时，才会访问
官网取库文件/更新清单，实验数据不出本机。科研工具的结果取决于几何
标定和参数选择，**发表/交付前请人工复核**关键数值。本程序采用 MIT
许可；第三方组件的许可全文随包（程序内 帮助 → 关于）和
[`packaging/THIRD_PARTY_NOTICES.txt`](../packaging/THIRD_PARTY_NOTICES.txt)。

内置与扩展相库的 CIF 来自公开来源：COD（Crystallography Open Database，
CC0 1.0，请引用每条记录的原始文献）、pymatgen-test-files 与
AtomisticSkills（MIT），以及本项目生成的标准原型/峰位模板；逐文件来源与
引用见各库的 `SOURCES.md` 和 `THIRD_PARTY_NOTICES.txt`。AMCSD、
Materials Project、ICSD 等外部数据库只提供入口链接，数据不随包分发。

**Code signing policy（代码签名策略）**：
[`docs/CODE_SIGNING_POLICY.md`](CODE_SIGNING_POLICY.md) —— Windows 免费
代码签名由 SignPath.io 提供、证书由 SignPath Foundation 签发。

## 作者

卞晨泽（BIAN Chenze）——香港城市大学物理系，物理学与数据建模及量子技术
硕士 · [GitHub](https://github.com/xyyzzc3)

## 许可

[MIT](../LICENSE)
