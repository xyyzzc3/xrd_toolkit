# 盐类/蒸发盐候选相库（峰位筛相用，2026-12-03）

这套 CIF 是给物相工作台 `[选目录…]` 用的**盐类/蒸发盐**候选库：
NaCl、KCl、常见 Mg/Ca 氯化物、硫酸盐、碳酸盐与少量水合物。它**不是**
完整数据库，也不绑定某个具体样品或工艺流程；用户自己的 CIF 仍可直接
放进这个目录或另选目录。

用途是**峰位筛选**：用晶胞和空间群算出理论峰位，判断"这张谱里有没有
这个相"。水合盐会随温度/湿度脱水变相，CIF 里的水合数与样品不一定一致；
不要拿本库做定量、Rietveld 或最终晶胞精修，除非换成与样品条件匹配的
实验 CIF。

## 来自 AMCSD / COD（经 UniFFBench 收集）

数据来源：<https://github.com/M3RG-IITD/UniFFBench>（MIT；CIF 原始数据
多来自 AMCSD / COD，见每张 CIF 头部的 `_database_code_amcsd` 与文献）。
文件名保留收集库的原名；峰值筛选时按文件名即可认相。

| 文件 | 矿物/相 | AMCSD |
|---|---|---|
| `Halite_NaCl.cif` | 石盐 NaCl（内置 `data/phase_library/NaCl.cif` 副本） | — |
| `Sylvite_0_Sylvite_298.15_0.00_.cif` | 钾盐 KCl | 0003201 |
| `Bischofite_0_Bischofite_298.00_1.01_.cif` | 水氯镁石 MgCl₂·6H₂O | 0010001 |
| `Carnallite_0_Carnallite_298.00_1.01_.cif` | 光卤石 KMgCl₃·6H₂O | 0001005 |
| `Hydrohalite_0_Hydrohalite_298.00_1.01_.cif` | 水石盐 NaCl·2H₂O | 0009517 |
| `Antarcticite_0_Antarcticite_298.00_1.01_.cif` | 南极石 CaCl₂·6H₂O | COD 1001770 |
| `Mirabilite_0_Mirabilite_298.00_1.01_.cif` | 芒硝 Na₂SO₄·10H₂O | 0009648 |
| `Thenardite_0_Thenardite_298.00_1.01_.cif` | 无水芒硝 Na₂SO₄ | 0005113 |
| `Hexahydrite_0_Hexahydrite_298.00_1.01_.cif` | 六水泻盐 MgSO₄·6H₂O | 0009280 |
| `Kieserite_0_Kieserite_298.00_1.01_.cif` | 硫镁矾 MgSO₄·H₂O | 0021008 |
| `Vanthoffite_0_Vanthoffite_298.00_1.01_.cif` | 钠镁矾 Na₆Mg(SO₄)₄ | 0009292 |
| `Anhydrite_0_Anhydrite_298.00_1.01_.cif` | 可溶性无水石膏 γ-CaSO₄ | 0019837 |
| `Calcite_0_Calcite_298.00_1.01_.cif` | 方解石 CaCO₃ | 0000098 |
| `Vaterite_0_Vaterite_298.00_1.01_.cif` | 球霰石 CaCO₃ | 0004854 |
| `Magnesite_0_Magnesite_298.00_1.01_.cif` | 菱镁矿 MgCO₃ | 0000099 |
| `Huntite_0_Huntite_298.00_1.01_.cif` | 水菱镁钙石 Mg₃Ca(CO₃)₄ | 0001006 |
| `Brucite_0_Brucite_298.00_4000.00_.cif` | 氢氧镁石 Mg(OH)₂ | 0001637 |
| `Nahcolite_0_Nahcolite_298.00_1.01_.cif` | 苏打石 NaHCO₃ | 0009267 |
| `Natrite_0_Natrite_120.00_1.01_.cif` | 苏打 Na₂CO₃（120 K） | 0005042 |
| `Trona_0_Trona_298.00_1.01_.cif` | 天然碱 Na₃H(CO₃)₂·2H₂O | 0009779 |
| `Ice_H2O.cif` | 冰 Ih（低温台/含水样品参考） | COD 1008748 |

## 来自 COD 的石膏

`Gypsum_CaSO4_2H2O.cif`：COD 9013164 / AMCSD 0004651，
Comodi et al. (2008) *American Mineralogist* 93, 1530–1537。

## 手工生成的水合硫酸镁峰位模板（不是实验 CIF）

`Epsomite_MgSO4_7H2O.cif`：坐标取自 MINCRYST（Fortes et al. 2006,
*Eur. J. Mineral.* 18, 449–462，2 K 中子衍射，D₂O 按 O 处理），晶胞
取 Baur (1964) 室温值 a=11.868, b=11.996, c=6.857 Å, P2₁2₁2₁；只保留
Mg/S/O，**没有 H**。它只用于峰位筛选，不能当精修结构。

`Meridianiite_MgSO4_11H2O.cif`：坐标取自 MINCRYST（Fortes, Wood &
Knight 2008, *Phys. Chem. Minerals*，4.2 K 中子粉末，D₂O 按 O 处理），
三斜 P-1，a=6.7275, b=6.7814, c=17.318 Å, α=88.21°, β=89.45°,
γ=62.61°；同样只保留 Mg/S/O，用于低温/高湿条件下 MgSO₄·11H₂O 的
峰位筛选，不能当精修结构。

## 还缺的常见盐类/蒸发盐

`Kainite`、`Bloedite`（白钠镁矾）、`Polyhalite`（杂卤石）、
`Leonhardite`/`Pentahydrite`（MgSO₄·4H₂O/5H₂O）、`Natron`
（Na₂CO₃·10H₂O）等；找到可靠 CIF 后按同样格式补进来，并在这里登记。

## 许可

AMCSD/COD 数据为开放获取，使用时请按各 CIF 头部文献引用原始工作；
UniFFBench 收集库为 MIT。手工生成的 epsomite 模板随本仓库使用。
