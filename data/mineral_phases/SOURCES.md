# 矿物 / 造岩矿物候选相库（`mineral-phases` v1.1，2026-12-18）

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

本库全部 66 张 CIF 来自公开的 **Crystallography Open Database (COD)**
（<https://www.crystallography.net/cod/>，COD 数据置于公有领域并以
CC0 1.0 发布）。文件仅重命名为 `<矿物名>.cif`；每张 CIF 在 COD 中的
编号、第一作者、年份与原始文献见下表（完整文献与 DOI 保留在各 CIF
文件头）。请按 COD 要求引用每条记录对应的原始论文。

| 文件 | COD ID | 原始文献（COD 记录） |
|---|---|---|
| `Actinolite.cif` | 9001920 | Evans, B. W. (1998), American Mineralogist — Fe-Mg order-disorder in tremolite-actinolite-ferro-actinolite at ambient and high temperature Sample: NMNH… |
| `Almandine.cif` | 9000233 | Novak, G. A. (1971), American Mineralogist — The crystal chemistry of the silicate garnets sample Al |
| `Alunite.cif` | 9000013 | Hendricks, S. B. (1937), American Mineralogist — The crystal structures of alunite and the jarosites |
| `Anglesite.cif` | 9000652 | Miyake, M. (1978), American Mineralogist — Crystal structure and sulphate force constants of barite, celesite, and anglesite |
| `Anhydrite.cif` | 9016737 | Lager, G. A. (1984), American Mineralogist — A crystallographic study of the low-temperature dehydration products of gypsum CaSO4*2H2O: hemihydrate CaSO… |
| `Arsenopyrite.cif` | 9000109 | Morimoto, N. (1961), American Mineralogist — Arsenopyrite crystal-chemical relations From Freiberg, Germany |
| `Augite.cif` | 1000035 | Clark, J R (1969), Mineralogical Society of America: Special Papers — Crystal-Chemical Characterization of Clinopyroxenes based on Eight New Structure Refinements |
| `Barite.cif` | 1000037 | Colville, A A (1967), American Mineralogist — A Refinement of the Structure of Barite |
| `Brookite.cif` | 9004137 | Meagher, E. P. (1979), The Canadian Mineralogist — Polyhedral thermal expansion in the TiO2 polymorphs: Refinement of the crystal structures of rutile and bro… |
| `Calcite.cif` | 9000095 | Graf, D. L. (1961), American Mineralogist — Crystallographic tables for the rhombohedral carbonates |
| `Celestine.cif` | 9000651 | Miyake, M. (1978), American Mineralogist — Crystal structure and sulphate force constants of barite, celestite, and anglesite |
| `Cerussite.cif` | 9016604 | Ye, Y. (2012), American Mineralogist — Crystal structure and thermal expansion of aragonite-group carbonates by single-crystal X-ray diffraction N… |
| `Chalcopyrite.cif` | 9015234 | Knight, K. S. (2011), The Canadian Mineralogist — The low-temperature and high-pressure thermoelastic and structural properties of chalcopyrite, CuFeS2 T = 3… |
| `Chromite.cif` | 9013664 | Lenaz, D. (2009), American Mineralogists — Structural parameters of chromite included in diamond and kimberlites from Siberia: A new tool for discrimi… |
| `Cinnabar.cif` | 9000004 | Ramsdell, L. S. (1925), American Mineralogist — The crystal structures of some metallic sulfides |
| `Clinochlore.cif` | 9000115 | Brown, B. E. (1963), American Mineralogist — Chlorite polytypism: II. Crystal structure of a one-layer Cr-chlorite Note: variety called kammererite |
| `Corundum.cif` | 9007496 | Lewis, J. (1982), Acta Crystallographica, Section A — Electric field gradients and charge density in corundum alpha-Al2O3 |
| `Covellite.cif` | 9000062 | Berry, L. G. (1954), American Mineralogist — The crystal structure of covellite, CuS and klockmannite, CuSe |
| `Cristobalite.cif` | 9001578 | Downs, R. T. (1994), American Mineralogist — The pressure behavior of alpha cristobalite P = room pressure |
| `Diamond.cif` | 9008564 | Wyckoff, R. W. G. (1963), Crystal Structures — Second edition. Interscience Publishers, New York, New York |
| `Diopside.cif` | 9000331 | Cameron, M. (1973), American Mineralogist — High-temperature crystal chemistry of acmite, diopside, hedenbergite, jadeite, spodumene, and ureyite T = 2… |
| `Fayalite.cif` | 9000168 | Birle, J. D. (1968), American Mineralogist — Crystal structures of natural olivines |
| `Ferro-hornblende.cif` | 9009976 | Guha, R. (1987), Indian Minerals —  |
| `Fluorapatite.cif` | 9001232 | Hughes J M (1989), American Mineralogist — Structural variations in natural F, OH, and Cl apatites Locality: Durango Mexico |
| `Fluorite.cif` | 9007060 | Speziale, S. (2002), Physics and Chemistry of Minerals — Single-crystal elastic constants of fluorite (CaF2) to 9.3 GPa Sample: P = 0 GPa |
| `Fluorophlogopite.cif` | 9000302 | McCauley, J. W. (1973), American Mineralogist — Crystal structure analysis of synthetic fluorophlogopite |
| `Galena.cif` | 9000001 | Ramsdell, L. S. (1925), American Mineralogist — The crystal structures of some metallic sulfides |
| `Gibbsite.cif` | 9003874 | Balan, E. (2006), American Mineralogist — First-principles study of the OH-stretching modes of gibbsite |
| `Goethite.cif` | 9002158 | Gualtieri, A. (1999), American Mineralogist — In situ study of the goethite-hematite phase transformation by real time synchrotron powder diffraction Sam… |
| `Graphite.cif` | 9000046 | Kukesh, J. S. (1950), American Mineralogist — The problem of the graphite structure |
| `Hematite.cif` | 9000139 | Blake, R. L. (1966), American Mineralogist — Refinement of the hematite structure |
| `Hydroxylapatite.cif` | 9001233 | Hughes J M (1989), American Mineralogist — Structural variations in natural F, OH, and Cl apatites Locality: Holly Springs, Georgia, USA |
| `Illite.cif` | 9013718 | Drits, V. A. (2010), American Mineralogist — Factors responsible for crystal-chemical variations in the solid solutions from illite to aluminoceladonite… |
| `Ilmenite.cif` | 9000906 | Wechsler, B. A. (1984), American Mineralogist — Crystal structure of ilmenite (FeTiO3) at high temperature and high pressure 24 deg C |
| `Kaolinite.cif` | 1011045 | Gruner, W J (1932), Zeitschrift fuer Kristallographie, Kristallgeometrie, Kristallphysik, Kristallchemie (-144,1977) — The Crystal Structure of Kaolinite |
| `Magnesite.cif` | 9000096 | Graf, D. L. (1961), American Mineralogist — Crystallographic tables for the rhombohedral carbonates |
| `Magnetite.cif` | 9000926 | Wechsler, B. A. (1984), American Mineralogist — Crystal structure and cation distribution in titanomagnetites (Fe3-xTixO4) MT100-1350 |
| `Malachite.cif` | 9007490 | Susse, P. (1967), Acta Crystallographica — Verfeinerung der kristallstruktur des malachits, Cu2(OH)2CO3 |
| `Microcline.cif` | 9000189 | Bailey, S. W. (1969), American Mineralogist — Refinement of an intermediate microcline structure |
| `Molybdenite.cif` | 9007660 | Schonfeld, B. (1983), Acta Crystallographica, Section B — Anisotropic mean-square displacements (MSD) in single crystals of 2H- and 3R-MoS2 Note: 2H polytype, this i… |
| `Monazite-(Ce).cif` | 9001646 | Ni, Y. (1995), American Mineralogist — Crystal chemistry of the monazite and xenotime structures |
| `Montmorillonite.cif` | 9002779 | Viani, A. (2002), American Mineralogist — The nature of disorder in montmorillonite by simulation of X-ray powder patterns Note: Structural simulatio… |
| `Muscovite.cif` | 9000837 | Richardson, S. M. (1982), American Mineralogist — Crystal structure of a pink muscovite from Archer's Post, Kenya: Implications for reverse pleochroism in di… |
| `Nepheline.cif` | 1008754 | Buerger, M J (1947), American Mineralogist — The structure of nepheline |
| `Oligoclase.cif` | 9011422 | Phillips, M. W. (1971), Zeitschrift fur Kristallographie — The crystal structures of two oligoclases: a comparison with low and high albite Locality: Camedo, Switzerl… |
| `Protoenstatite.cif` | 9013658 | Jahn, S. (2009), American Mineralogist — Phase behavior of protoenstatite at high pressure studied by atomistic simulations Locality: theoretical st… |
| `Pyrite.cif` | 9010011 | Ramsdell, L. S. (1925), American Mineralogist — The crystal structures of some metallic sulfides |
| `Pyrolusite.cif` | 9009081 | Wyckoff, R. W. G. (1963), Crystal Structures — Second edition. Interscience Publishers, New York, New York Note: beta phase of MnO2, rutile structure |
| `Pyrrhotite.cif` | 9000279 | Tokonami, M. (1972), American Mineralogist — Crystal structure of a monoclinic pyrrhotite (Fe7S8) |
| `Quartz.cif` | 9000775 | Levien, L. (1980), American Mineralogist — Structure and elastic properties of quartz at pressure P = 1 atm |
| `Rhodochrosite.cif` | 9000097 | Graf, D. L. (1961), American Mineralogist — Crystallographic tables for the rhombohedral carbonates |
| `Sillimanite.cif` | 9000710 | Winter, J. K. (1979), American Mineralogist — Thermal expansion and high-temperature crystal chemistry of the Al2SiO5 polymorphs T = 25 deg C |
| `Sphalerite.cif` | 9000107 | Skinner, B. J. (1961), American Mineralogist — Unit-cell edges of natural and synthetic sphalerites |
| `Spinel.cif` | 9001364 | Peterson, R. C. (1991), American Mineralogist — A time-of-flight neutron powder diffraction study of MgAl2O4 at temperatures up to 1273 K sample W, T = 293 K |
| `Spodumene.cif` | 9000346 | Cameron, M. (1973), American Mineralogist — High-temperature crystal chemistry of acmite, diopside, hedenbergite, jadeite, spodumene, and ureyite T = 2… |
| `Staurolite.cif` | 9000176 | Smith, J. V. (1968), American Mineralogist — The crystal structure of staurolite |
| `Stibnite.cif` | 9003459 | Kyono, A. (2004), American Mineralogist — Structural variations induced by difference of the inert pair effect in the stibnite-bismuthinite solid sol… |
| `Sulfur.cif` | 9011362 | Rettig, S. J. (1987), Acta Crystallographica, Section C — Refinement of the structure of orthorhombic sulfur, alpha-S8 Locality: synthetic Sample: at T = 298 K Note:… |
| `Titanite.cif` | 9000489 | Speer, J. A. (1976), American Mineralogist — The crystal structure of synthetic titanite, CaTiOSiO4, and the domain textures of natural titanites |
| `Wollastonite-2M.cif` | 9008151 | Trojer, F. J. (1968), Zeitschrift fur Kristallographie — The crystal structure of parawollastonite |
| `Xenotime-(Y).cif` | 9001654 | Ni, Y. (1995), American Mineralogist — Crystal chemistry of the monazite and xenotime structures |
| `Anorthite.cif` | 9001258 | Angel, R. J. (1990), American Mineralogist — Structural variation associated with compositional variation and order-disorder behavior in anorthite-rich… |
| `Orthoclase.cif` | 9017777 | Kimata, M. (1996), Neues Jahrbuch fur Mineralogie, Abhandlungen — Low-temperature structures of orthoclase and sanidine Note: T = 121 K |
| `Talc.cif` | 9008297 | Perdikatsis, B. (1981), Zeitschrift fur Kristallographie — Strukturverfeinerung am talk Mg3[(OH)2Si4O10] |
| `Dolomite.cif` | 1517796 | Effenberger, H. (1983), ; — Untersuchungen zur Elektronendichteverteilung im Dolomit Ca Mg (C O3)2 |
| `Gypsum.cif` | 9013164 | Comodi, P. (2008), American Mineralogist — High-pressure behavior of gypsum: A single-crystal X-ray study Note: P = 0.0001 GPa |

## 许可

COD 数据为公有领域 / CC0 1.0，使用时请引用原始文献；本库的整理与说明
随 XRD Toolkit（MIT 许可）发布。
