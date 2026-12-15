# 矿物 / 造岩矿物候选相库（`mineral-phases` v1.0，2026-12-15）

这套 CIF 给物相工作台的 `[相库…]` → 安装「矿物 / 造岩矿物」后使用，
覆盖常见造岩硅酸盐、黏土、碳酸盐、硫酸盐、氧化物/氢氧化物、硫化物、
磷酸盐、萤石与单质等 66 张矿物结构；它**不是**完整矿物数据库，也不
绑定某个具体样品、矿床或产地。用户自己的 CIF 仍可放进任意目录并用
`[选目录…]` 指过去。

## 用途与边界

本库用于**峰位筛选**：用晶胞和空间群算出理论峰位，判断一张谱里“有没
有这个相”。天然矿物常是固溶体，晶胞参数会随化学成分、有序度、温度
与产地变化；黏土（高岭石、伊利石、蒙脱石、绿泥石）还有堆垛无序和层间
水合差异。因此：

- **不要**拿本库做定量、Rietveld 精修或最终晶胞精修；需要精修时请换成
  与样品条件匹配的实验 CIF。
- 晶胞粗扫范围（约 ±2–5%）能吸收常见固溶体差异，但复杂固溶体（长石、
  角闪石、辉石、石榴子石、铬铁矿等）的峰位仍会随成分明显移动。
- 部分 CIF 只给出重原子骨架（H 位点缺失、未进入计算），或含部分占位/
  固溶体占位；CIF 头部写的是原始测量/精修的成分，屏幕上显示的化学式
  由 pymatgen 解析后可能略有差异。

## 数据来源

除表中标注 COD 编号的 5 张外，其余 CIF 取自开放仓库 **UniFFBench**
（<https://github.com/M3RG-IITD/UniFFBench>，MIT 许可）的 `all_minerals/`
目录；这些条目原始数据来自 **AMCSD**（American Mineralogist Crystal
Structure Database）与 **COD**（Crystallography Open Database），每张
CIF 头部保留完整作者、期刊与 DOI（若有）。文件仅重命名为 `<矿物名>.cif`，
CIF 内容未改动。

- `Anorthite.cif`：COD 9001258（AMCSD 0001286），Angel & Carpenter (1990)。
- `Orthoclase.cif`：COD 9017777（AMCSD 0020548），Kimata et al. (1996)。
- `Talc.cif`：COD 9008297（AMCSD 0010839），Perdikatsis & Burzlaff (1981)。
- `Dolomite.cif`：COD 1517796，Effenberger et al. (1983)。
- `Gypsum.cif`：COD 9013164（AMCSD 0004651），Comodi et al. (2008)；
  与盐类扩展库 `salt-phases` 里的石膏是同一份结构。

## 硅酸盐矿物

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Quartz.cif` | 石英 | `Si O2` | AMCSD 0000789 | Levien L, 1980, American Mineralogist |
| `Cristobalite.cif` | 方石英 | `Si O2` | AMCSD 0001629 | Downs R T, 1994, American Mineralogist |
| `Microcline.cif` | 微斜长石 | `K (Al.93 Si3.07) O8` | AMCSD 0000194 | Bailey S W, 1969, American Mineralogist |
| `Orthoclase.cif` | 正长石 | `Al K O8 Si3` | COD 9017777 / AMCSD 0020548 | Kimata, M, 1996, Neues Jahrbuch fur Mineralogie, Abhandlungen |
| `Oligoclase.cif` | 奥长石（更长石） | `(Na.821 Ca.179) (Al1.179 Si2.821) O8` | AMCSD 0010721 | Phillips M W, 1971, Zeitschrift für Kristallographie |
| `Anorthite.cif` | 钙长石 | `Al2 Ca O8 Si2` | COD 9001258 / AMCSD 0001286 | Angel, R. J, 1990, American Mineralogist |
| `Nepheline.cif` | 霞石 | `K Na3 Si4 Al4 O16` | AMCSD 0000040 | Buerger M J, 1947, American Mineralogist |
| `Muscovite.cif` | 白云母 | `K Si3 Al3 O12 H2` | AMCSD 0000854 | Richardson S M, 1982, American Mineralogist |
| `Fluorophlogopite.cif` | 氟金云母 | `K Mg3 (Al Si3) O10 F2` | AMCSD 0000311 | McCauley J W, 1973, American Mineralogist |
| `Kaolinite.cif` | 高岭石 | `Al2 Si2 O9` | AMCSD 0017947 | Gruner W, 1932, Zeitschrift für Kristallographie |
| `Illite.cif` | 伊利石 | `K Al2 Si4 O12 H2` | AMCSD 0005015 | Drits V A, 2010, American Mineralogist |
| `Montmorillonite.cif` | 蒙脱石 | `Al2 Si4 O12 Ca.5` | AMCSD 0002868 | Viani A, 2002, American Mineralogist |
| `Clinochlore.cif` | 斜绿泥石（含铬变种） | `Mg5.1 Al1.2 Cr.7 Si3 O18 H8` | AMCSD 0000119 | Brown B E, 1963, American Mineralogist |
| `Talc.cif` | 滑石 | `H2 Mg3 O12 Si4` | COD 9008297 / AMCSD 0010839 | Perdikatsis, B, 1981, Zeitschrift für Kristallographie |
| `Protoenstatite.cif` | 原顽火辉石 | `O3 Si Mg` | AMCSD 0004955 | Jahn S, 2009, American Mineralogist |
| `Diopside.cif` | 透辉石 | `Si2 Mg Ca O6` | AMCSD 0000340 | Cameron M, 1973, American Mineralogist |
| `Augite.cif` | 普通辉石 | `Na.09 Ca.616 Mg.902 Fe.21 Al.342 Ti.02 Si1.82 O6` | AMCSD 0000001 | Clark J, 1969, Mineralogical Society of America Special Paper |
| `Actinolite.cif` | 阳起石 | `Fe.575 Mn.016 Mg4.479 Al.122 Ti.002 Ca1.802 Na.124 Si7.94 K.014 H1.94 O24` | AMCSD 0001981 | Evans B W, 1998, American Mineralogist |
| `Ferro-hornblende.cif` | 铁角闪石 | `Na Ca2 Fe5 Si8 O24 H2` | AMCSD 0012672 | Guha R, 1987, Indian Minerals |
| `Fayalite.cif` | 铁橄榄石 | `(Fe1.844 Mg.078 Mn.074 Ca.004) Si O4` | AMCSD 0000173 | Birle J D, 1968, American Mineralogist |
| `Spodumene.cif` | 锂辉石 | `Si2 Al Li O6` | AMCSD 0000355 | Cameron M, 1973, American Mineralogist |
| `Wollastonite-2M.cif` | 硅灰石（2M） | `Ca Si O3` | AMCSD 0010667 | Trojer F J, 1968, Zeitschrift für Kristallographie |
| `Titanite.cif` | 榍石 | `Ca Ti Si O5` | AMCSD 0000500 | Speer J A, 1976, American Mineralogist |
| `Sillimanite.cif` | 硅线石 | `Al2 Si O5` | AMCSD 0000723 | Winter J K, 1979, American Mineralogist |
| `Staurolite.cif` | 十字石 | `Fe.741 Al4.374 Ti.037 Si1.856 Mg.196 Mn.019 O12` | AMCSD 0000181 | Smith J V, 1968, American Mineralogist |
| `Almandine.cif` | 铁铝榴石 | `Si3 Al2 Fe2.58 Mg.27 Ca.12 O12` | AMCSD 0000240 | Novak G A, 1971, American Mineralogist |

## 氧化物与氢氧化物

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Hematite.cif` | 赤铁矿 | `Fe2 O3` | AMCSD 0000143 | Blake R L, 1966, American Mineralogist |
| `Magnetite.cif` | 磁铁矿 | `Fe3 O4` | AMCSD 0000945 | Wechsler B A, 1984, American Mineralogist |
| `Goethite.cif` | 针铁矿 | `Fe H O2` | AMCSD 0002226 | Gualtieri A, 1999, American Mineralogist |
| `Ilmenite.cif` | 钛铁矿 | `Fe Ti O3` | AMCSD 0000925 | Wechsler B A, 1984, American Mineralogist |
| `Spinel.cif` | 尖晶石 | `(Mg Al2) O4` | AMCSD 0001398 | Peterson R C, 1991, American Mineralogist |
| `Chromite.cif` | 铬铁矿 | `Mg.567 Mn.009 Fe.479 Al.19 Ti.004 Cr1.75 O4` | AMCSD 0004961 | Lenaz D, 2009, American Mineralogist |
| `Pyrolusite.cif` | 软锰矿 | `Mn O2` | AMCSD 0011760 | Wyckoff R W G, 1963, Crystal Structures |
| `Gibbsite.cif` | 三水铝石 | `Al O3 H3` | AMCSD 0003998 | Balan E, 2006, American Mineralogist |
| `Brookite.cif` | 板钛矿 | `Ti O2` | AMCSD 0005160 | Meagher E P, 1979, The Canadian Mineralogist |
| `Corundum.cif` | 刚玉 | `Al2 O3` | AMCSD 0009325 | Lewis J, 1982, Acta Crystallographica, Section A |

## 碳酸盐

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Calcite.cif` | 方解石 | `Ca C O3` | AMCSD 0000098 | Graf D L, 1961, American Mineralogist |
| `Magnesite.cif` | 菱镁矿 | `Mg C O3` | AMCSD 0000099 | Graf D L, 1961, American Mineralogist |
| `Rhodochrosite.cif` | 菱锰矿 | `Mn C O3` | AMCSD 0000100 | Graf D L, 1961, American Mineralogist |
| `Dolomite.cif` | 白云石 | `C2 Ca Mg O6` | COD 1517796 | Effenberger H et al., 1983, TMPM Tschermaks Mineralogische und Petrographische Mitteilungen 31: 151–164 |
| `Malachite.cif` | 孔雀石 | `Cu2 O5 H2 C` | AMCSD 0009305 | Susse P, 1967, Acta Crystallographica |
| `Cerussite.cif` | 白铅矿 | `Pb Ca.001 C O3` | AMCSD 0018859 | Ye Y, 2012, American Mineralogist |

## 硫酸盐

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Anhydrite.cif` | 硬石膏 | `Ca S O4` | AMCSD 0019837 | Lager G A, 1984, American Mineralogist |
| `Gypsum.cif` | 石膏 | `Ca H4 O6 S` | COD 9013164 / AMCSD 0004651 | Comodi, P, 2008, American Mineralogist |
| `Barite.cif` | 重晶石 | `Ba S O4` | AMCSD 0000163 | Colville A A, 1967, American Mineralogist |
| `Celestine.cif` | 天青石 | `Sr S O4` | AMCSD 0000664 | Miyake M, 1978, American Mineralogist |
| `Alunite.cif` | 明矾石 | `K S2 Al3 O14 H6` | AMCSD 0000016 | Hendricks S B, 1937, American Mineralogist |
| `Anglesite.cif` | 铅矾 | `Pb S O4` | AMCSD 0000665 | Miyake M, 1978, American Mineralogist |

## 硫化物

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Pyrite.cif` | 黄铁矿 | `Fe S2` | AMCSD 0000006 | Ramsdell L S, 1925, American Mineralogist |
| `Pyrrhotite.cif` | 磁黄铁矿 | `Fe7 S8` | AMCSD 0000288 | Tokonami M, 1972, American Mineralogist |
| `Chalcopyrite.cif` | 黄铜矿 | `Cu Fe S2` | AMCSD 0018622 | Knight K S, 2011, The Canadian Mineralogist |
| `Galena.cif` | 方铅矿 | `Pb S` | AMCSD 0000003 | Ramsdell L S, 1925, American Mineralogist |
| `Sphalerite.cif` | 闪锌矿 | `Zn S` | AMCSD 0000110 | Skinner B J, 1961, American Mineralogist |
| `Arsenopyrite.cif` | 毒砂 | `Fe As S` | AMCSD 0000112 | Morimoto N, 1961, American Mineralogist |
| `Molybdenite.cif` | 辉钼矿 | `Mo S2` | AMCSD 0009788 | Schonfeld B, 1983, Acta Crystallographica, Section B |
| `Stibnite.cif` | 辉锑矿 | `Sb2 S3` | AMCSD 0003549 | Kyono A, 2004, American Mineralogist |
| `Cinnabar.cif` | 辰砂 | `Hg S` | AMCSD 0000007 | Ramsdell L S, 1925, American Mineralogist |
| `Covellite.cif` | 铜蓝 | `Cu S` | AMCSD 0000065 | Berry L G, 1954, American Mineralogist |

## 磷酸盐

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Fluorapatite.cif` | 氟磷灰石 | `Ca5 P3 O12 F` | AMCSD 0001256 | Hughes J M, 1989, American Mineralogist |
| `Hydroxylapatite.cif` | 羟基磷灰石 | `Ca5 P3 O13 H` | AMCSD 0001257 | Hughes J M, 1989, American Mineralogist |
| `Monazite-(Ce).cif` | 独居石-(Ce) | `Ce P O4` | AMCSD 0001698 | Ni Y, 1995, American Mineralogist |
| `Xenotime-(Y).cif` | 磷钇矿-(Y) | `Y P O4` | AMCSD 0001706 | Ni Y, 1995, American Mineralogist |

## 其他（卤化物、单质）

| 文件 | 矿物 | CIF 化学式 | 来源 | 文献（第一作者等） |
|---|---|---|---|---|
| `Fluorite.cif` | 萤石 | `Ca F2` | AMCSD 0008645 | Speziale S, 2002, Physics and Chemistry of Minerals |
| `Sulfur.cif` | 自然硫 | `S` | AMCSD 0010058 | Rettig S J, 1987, Acta Crystallographica, Section C |
| `Graphite.cif` | 石墨 | `C` | AMCSD 0000049 | Kukesh J S, 1950, American Mineralogist |
| `Diamond.cif` | 金刚石 | `C` | AMCSD 0011242 | Wyckoff R W G, 1963, Crystal Structures |

## 结构与解析备注

- **天然固溶体/实测成分**：`Microcline`（K(Al,Si)₄O₈，Al/Si 部分占位）、
  `Oligoclase`、`Augite`、`Actinolite`、`Ferro-hornblende`、`Fayalite`、
  `Chromite`、`Staurolite`、`Almandine`、`Cerussite` 等是天然/合成样品的
  实际成分，并非理想端元；表中的化学式按 CIF 头部原样保留。
- **氢位点未完整进入结构**：`Alunite`、`Clinochlore`、`Ferro-hornblende`、
  `Illite`、`Muscovite` 的 CIF 中 H 位点缺失或被 pymatgen 忽略；对重原子
  骨架的峰位影响很小，但这些结构不适合做氢相关分析。
- **黏土与层状硅酸盐**：`Kaolinite`（1932 年结构，无 H）、`Illite`（模型）、
  `Montmorillonite`（Viani 2002 的结构模拟模型，无层间水；本库 15 Å 模型
  的 (001) 约 5.9°）、`Clinochlore`（含 Cr 的 kammererite 变种，
  Mg₅.₁Al₁.₂Cr₀.₇Si₃O₁₈H₈）只适合做层间距/主峰初筛，层状无序会让峰
  宽化和位移；实际云母/黏土请结合样品条件判断。
- **`Fluorophlogopite`** 是 F 端元的金云母类似物（KMg₃(AlSi₃)O₁₀F₂），
  不是含 OH 的普通金云母；`Protoenstatite` 是高温型 MgSiO₃ 多型，
  数据集给出 298 K 晶胞，室温样品可能更接近斜方辉石/顽火辉石。
- **与内置库/盐类库的重叠**：`Brookite`、`Corundum`、`Anhydrite`、`Gypsum`、
  `Calcite` 等也出现在内置精选库或盐类扩展库中，这是有意的：本库面向
  地质/矿物 XRD 独立筛相，不依赖其他扩展库，重名相以所切换的目录为准。

## 以后可补

下一版可优先补：端元钠长石 `Albite`、镁橄榄石 `Forsterite`、锆石 `Zircon`、
文石 `Aragonite`、菱铁矿 `Siderite`、绿帘石/黝帘石、电气石（`Tourmaline`）、
黄钾铁矾 `Jarosite` 等；金红石 `Rutile` 与锐钛矿 `Anatase` 在内置精选库
已有，如需本库独立可用可一并收录。新增时优先选常温常压、占位与氢位点
完整、能直接被 `load_structure` 解析的实验 CIF，按本文件登记来源后
递增版本号重新发布（见 `docs/PHASE_LIBRARIES.md`）。

## 许可

AMCSD/COD 数据为开放获取，使用时请按各 CIF 头部文献引用原始工作；
UniFFBench 收集库为 MIT 许可。本库的整理与说明随 XRD Toolkit（MIT 许可）发布。
