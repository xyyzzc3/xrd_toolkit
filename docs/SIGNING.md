# 签名与公证（2026-12-07 决策）

当前策略：**不花钱**。

- Windows：申请 **SignPath Foundation**（开源项目免费代码签名）。
- macOS：**不做公证**（Apple Developer Program 付费，暂无预算）；继续
  ad-hoc 签名 + 首次打开说明。
- 更新包/相库包的完整性：后续用 minisign/Ed25519 签 SHA256（免费，
  公钥内置在软件里）。它不是系统公证，但能防更新包被替换。

## Windows：SignPath OSS 申请

### 申请前准备

- 公开仓库：<https://github.com/xyyzzc3/xrd_toolkit>
- 许可证：MIT（见仓库 `LICENSE`）
- 构建方式：GitHub Actions，Windows runner，PyInstaller onedir；
  产物 `XRD-Toolkit-windows.zip`，里面是 `XRD Toolkit/XRD Toolkit.exe`。
- 需要签名的文件：`XRD Toolkit.exe`（必要时也给同目录 DLL 签）。

### 申请材料（可直接改写）

> **Project name:** XRD Toolkit
>
> **Repository:** https://github.com/xyyzzc3/xrd_toolkit
>
> **License:** MIT
>
> **Description:** A desktop tool for 2D X-ray diffraction data:
> calibration, azimuthal integration, background subtraction, peak
> finding, phase screening, whole-pattern refinement and in-situ batch
> processing. Built with Python/PySide6/pyFAI/pymatgen and packaged with
> PyInstaller for Windows and macOS.
>
> **Build:** GitHub Actions on `windows-latest`; PyInstaller onedir;
> release artifact `XRD-Toolkit-windows.zip` containing
> `XRD Toolkit/XRD Toolkit.exe`.
>
> **Signing need:** Authenticode-sign `XRD Toolkit.exe` inside the zip
> before publishing the GitHub Release, with a timestamp.

申请入口：SignPath Foundation 官网/表单。通过后安装 SignPath GitHub App，
把仓库接进项目。

### 接入 CI 时需要的东西

在 GitHub 仓库 Secrets 里保存（名称以 SignPath 当前文档为准）：

- `SIGNPATH_API_TOKEN`
- `SIGNPATH_ORGANIZATION_ID`
- 项目/策略/artifact configuration 的 slug（也可写成 workflow 变量）

发布工作流里的顺序必须是：

1. PyInstaller 打包出 `dist/XRD Toolkit/XRD Toolkit.exe`；
2. 调 SignPath 签名服务，拿回已签名的 exe；
3. `signtool verify /pa /all`（或 SignPath 返回的校验结果）；
4. 再 `Compress-Archive` 压 zip；
5. 生成 SHA256 并上传 Release。

具体 Action 名称/输入以 SignPath 当前文档为准；不要在申请通过前把
未验证的签名步骤硬塞进发布工作流。

### 验收

- 在干净的 Windows 10/11（最好不是开发机）下载 zip、解压、双击；
- 右键 exe → 属性 → 数字签名，能看到签名者与时间戳；
- SmartScreen 可能仍会先拦一次（信誉需要积累），但不再是“未知发布者”。

## macOS：暂不公证

- 现状：PyInstaller 产物只有 ad-hoc 签名，Gatekeeper 不信任。
- 用户首次打开：
  - macOS 14 及更早：Finder 右键 App → 打开 → 再点“打开”；
  - macOS 15 起：系统设置 → 隐私与安全性 → 仍要打开；
  - 若提示“已损坏”：`xattr -dr com.apple.quarantine "/Applications/XRD Toolkit.app"`。
- 每次更新后可能重复一次；说明书写清。
- 以后若要公证（需要 Apple Developer Program，$99/年）：
  - 创建 Developer ID Application 证书，导出 `.p12`；
  - CI 导入临时 keychain，PyInstaller 带 `codesign_identity` +
    hardened runtime entitlements；
  - `codesign --verify --deep --strict`；
  - `ditto` 压 zip → `xcrun notarytool submit --wait`；
  - `xcrun stapler staple` 后再压最终 zip；
  - 干净 Mac 下载验收。

## 发布时更新检查清单

1. 运行 `scripts/build_update_manifest.py` 生成 `docs/update.json`
   （每个平台 zip 的 size/SHA256 都会写进去）；
2. 提交 `docs/update.json` 并推送（GitHub Pages 更新）；
3. 打 tag，CI 构建并上传 zip；
4. 检查 `https://xyyzzc3.github.io/xrd_toolkit/update.json` 可访问；
5. 用旧版本点一次 `帮助 → 检查更新…` 验收。
