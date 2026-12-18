# 扩展相库：发布、刷新与下载

面向维护者。当前范围：**方向扩展库**（每个包几十张 CIF）；大型/完整库
（COD 子集、索引）不在本流程内。

## 用户侧流程

1. 物相/精修工作台点 `[相库…]`，或点管理页 `[刷新列表]`。
2. App 读取官网 manifest（带时间戳，绕过 CDN 缓存）。
3. 新库显示「可下载」；已装的库如果远端版本更新，显示「可更新」。
4. 下载时校验 SHA256，安全解压到用户目录；也可用 `[从文件安装…]`
   离线安装别人给的 zip。

## 维护者发布一个包

包目录至少要有 `.cif`；**必须**同时放 `SOURCES.md`（逐文件来源、数据库 ID、
原始文献与许可说明，自包含在 zip 里）和 `library.json`。发布前逐条核对
许可：仅打包可公开再分发的数据（优先 COD CC0、明确 MIT/BSD/CC-BY 等）；
来源条款不明确的条目（如 AMCSD 原始记录）不要打包，先换 COD 版本或移除。
第三方组件/数据声明同步进 `packaging/THIRD_PARTY_NOTICES.txt`
（由 `packaging/make_licenses.py` 生成，含 `DATA_NOTICES` 段）。
`library.json` 的 `license` 字段写具体许可，不要只写 "see SOURCES.md"。

```bash
python scripts/publish_phase_library.py \
  --folder path/to/pack \
  --id my-pack \
  --name "我的相库" \
  --version 1.1 \
  --materials "电池,正极" \
  --description "这个库包含什么" \
  --license "COD CC0 1.0; see SOURCES.md"
```

脚本会：

- 生成 `docs/phase_libraries/<id>.zip`（里面是 `<id>/` 目录，
  含 CIF、`library.json`、`SOURCES.md`）；
- 计算 `size`、`sha256`、`cif_count`；
- 新增或替换 `docs/phase_libraries/index.json` 里该 id 的条目；
- 保留其他库的条目。

然后：

```bash
git add docs/phase_libraries/<id>.zip docs/phase_libraries/index.json
git commit -m "data: publish phase library <id> <version>"
git push
```

GitHub Pages 部署（通常 1–3 分钟）后，用户刷新即可看到。

### 更新已有库（例：`mineral-phases`）

矿物库的源目录是 `data/mineral_phases/`（CIF + `library.json` +
`SOURCES.md`）。增删或修正 CIF 后，同步更新 `SOURCES.md` 和
`library.json` 里的 `cif_count`，**递增版本号**再发布：

```bash
python scripts/publish_phase_library.py \
  --folder data/mineral_phases \
  --id mineral-phases \
  --name "矿物 / 造岩矿物" \
  --version 1.2 \
  --materials "矿物,造岩矿物,地质,矿石,黏土" \
  --description "石英、长石、云母、黏土、辉石/角闪石、橄榄石、碳酸盐、硫酸盐、氧化物、硫化物与磷灰石等 66 张常见矿物 CIF；天然矿物多为固溶体，仅供峰位筛相，不做定量或最终晶胞精修。" \
  --license "COD CC0 1.0; see SOURCES.md"
```

用户端已装 1.0 时，`[刷新列表]` 会显示「可更新」；选中该行按钮变为
`[更新相库]`，确认后原子替换用户目录里的旧版本。别用
`scripts/build_phase_library_packs.py` 更新这个库：它只重建最初的 5 个
方向库并会重写 `index.json`。

## 版本规则

- 包内容有变化就必须递增 `--version`；App 只提示“远端比本地新”的更新。
- 同一个 id 不要删了重建；改名会变成另一个库，用户会保留旧库。
- `index.json` 的 `sha256` 必须与 zip 一致；下载端缺 SHA256 会拒绝下载。

## 离线/内网

- 直接把 zip 发给用户，让他在相库管理页用 `[从文件安装…]` 安装；
- 或把 `index.json` 和 zip 放在内网 HTTP 目录，用
  `XRD_PHASE_LIBRARY_MANIFEST` 指过去。

## 大库（以后）

需要先做：许可清洗、去重、预计算索引（元素/强峰/2θ 覆盖）、大包托管
（Release 附件或 CDN）。否则几千张 CIF 逐张读结构会到小时级，不能直接
塞进现在的列表里。
