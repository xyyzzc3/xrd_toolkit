# 签名与公证：从申请到 CI（2026-12-07）

> **2026-12-12 状态：** SignPath Foundation 申请未通过，原因是公开可见度不足（GitHub stars/forks/contributors、外部文章/讨论、机构背书等信号不够）。当前 Windows 构建仍未签名。本文保留为流程记录，供以后重新申请或改用付费订阅时参考。

先分清两件事：

- **Windows**：曾申请 **SignPath Foundation 免费代码签名**（Authenticode），2026-12-12 未通过；当前构建未签名。
  证书签发给 SignPath Foundation，所以 Windows 文件属性里发布者显示
  “SignPath Foundation”，不是个人名字。它是 OV 级证书，SmartScreen
  信誉仍需要逐渐积累（有说法约数百次下载后转好，别承诺“立刻无警告”）。
- **macOS**：**没有免费公证（notarization）路径**。Developer ID 证书和
  notarytool 都要求付费 Apple Developer Program（$99/年）。当前策略是
  ad-hoc 签名 + 首次打开说明；SignPath 不签 macOS。

下面只讲 Windows 的 SignPath 流程。

---

## 0. 申请前检查清单

申请前确认：

- [x] 公开仓库 + OSI 许可：<https://github.com/xyyzzc3/xrd_toolkit>，MIT。
- [x] 已有正式 Release：<https://github.com/xyyzzc3/xrd_toolkit/releases>。
- [x] 构建在 GitHub Actions 的 GitHub-hosted runner 上完成（OSS 要求）。
- [x] 有 Windows 产物 `XRD-Toolkit-windows.zip`，里面是
      `XRD Toolkit/XRD Toolkit.exe`。
- [x] 仓库里有代码签名策略：[`docs/CODE_SIGNING_POLICY.md`](CODE_SIGNING_POLICY.md)，
      并在 README 首页挂了 “Code signing policy” 链接。
- [x] 给 Windows exe 写 **ProductName / ProductVersion** 元数据
      （SignPath 要求；PyInstaller 打包时用 version 资源文件，已在
      `packaging/xrd_toolkit.spec` 里生成）。
- [ ] GitHub 账号开启 **MFA**（SignPath 条款要求）；以后 SignPath 账号也要开。

> SignPath 条款：OSI 许可、无商业双许可、无专有组件、持续维护、已有
> 可签的发布形式、功能有文档、只签自己源码构建的产物、每个签名请求人工
> 批准、所有成员 MFA。详见 <https://signpath.org/terms>。

---

## 1. 在哪个网站申请

**申请页：<https://signpath.org/apply>**

这是 SignPath Foundation 的官方申请表单（HubSpot 嵌入）。提交后通常会
创建/关联一个 SignPath 账号，审核结果通过邮件联系。官方说审核一般
几个工作日，实际可能 1–2 周，且不保证通过。

条款页：<https://signpath.org/terms>  
Foundation 首页：<https://signpath.org/>

### 表单怎么填（本项目建议值）

表单字段可能微调，以页面为准；下面是按当前项目准备的内容：

| 字段 | 建议填法 |
|---|---|
| Project name | `XRD Toolkit` |
| Project website | `https://github.com/xyyzzc3/xrd_toolkit` |
| Download / releases URL | `https://github.com/xyyzzc3/xrd_toolkit/releases/latest` |
| License | `MIT` |
| Primary language | `Python` |
| Maintainer | `BIAN Chenze (@xyyzzc3)` |
| Contact email | **你的邮箱**（用能长期收信的地址） |
| Time zone | 你的实际时区，例如 `Asia/Shanghai` |
| Company | 个人项目填 `Individual / N/A` |
| Maintainer type | `Individual`（如果表单有） |
| Category | 选最接近的：`Developer Tools` 或 `Science` |
| Build system | `GitHub Actions`（windows-latest，GitHub-hosted） |
| Has signed releases today? | `No` |
| Release cadence | `Periodic, tag-driven; no fixed schedule yet` |
| Artifacts to sign | Windows release zip：`XRD-Toolkit-windows.zip`，签里面的 `XRD Toolkit.exe` |
| Code signing policy URL | `https://github.com/xyyzzc3/xrd_toolkit/blob/main/docs/CODE_SIGNING_POLICY.md` |
| Privacy policy URL | 同上文件（里面有隐私声明），或 README 的 Data/privacy 节 |
| Description | 见下面一段 |
| How did you hear about SignPath? | GitHub / Microsoft code-signing docs / SignPath（任选真实来源） |

**Description 可直接用：**

> XRD Toolkit is an open-source desktop application for 2D X-ray diffraction
> data analysis: detector calibration, azimuthal integration, background
> subtraction, peak finding, phase screening, whole-pattern Le Bail/Rietveld
> refinement, and generic multi-phase sequence batches (in-situ, heating,
> synthesis). It is built with Python/PySide6/pyFAI/pymatgen and packaged
> with PyInstaller for Windows and macOS. We would like to Authenticode-sign
> the Windows executable so users can verify the publisher and avoid the
> “Unknown publisher” warning.

提交后：留意邮件；对方可能问构建方式、发布页、代码签名策略、谁批准签名、
为什么需要签名。如实回答即可。

---

## 2. 通过后：登录与基础配置

1. 接受 SignPath 发来的组织邀请。
2. 打开 **<https://app.signpath.io/>** 登录，**开启 MFA**。
3. 记下 **Organization ID**：浏览器地址里
   `app.signpath.io/Web/<organization-id>/...` 的那段 GUID。
4. 新建 **Project**：
   - Name：`XRD Toolkit`
   - Slug：例如 `xrd-toolkit`
   - Repository URL：`https://github.com/xyyzzc3/xrd_toolkit`
5. 添加 **Trusted Build System → GitHub.com**，并把项目链接到 GitHub：
   - 官方文档：<https://docs.signpath.io/trusted-build-systems/github>
   - 面板会提示安装 **SignPath GitHub App**；也可以访问
     <https://github.com/apps/signpath> 安装，并授权本仓库。
   - OSS 要求工作流在 GitHub-hosted runner 上运行；本项目是。
6. 新建 **Signing policy**：
   - 名称：`release-signing`
   - Purpose：release
   - Certificate：选 SignPath Foundation 提供的证书
   - Submitters：允许 CI 用户的 token 提交
   - Approval process：**开启人工批准**；Approvers 选你自己
   - 不要给 CI token 批准权限：提交者与批准者分开更安全。
7. 新建 **Artifact configuration**（详见下一节），slug 例如 `windows-exe`。
8. 创建 **API token**：Account → API Tokens，权限只给“提交签名请求”，
   保存好（只显示一次）。

### Artifact configuration（关键）

CI 里推荐**只上传 `XRD Toolkit.exe`** 给 SignPath，签完再放回程序文件夹。
`actions/upload-artifact` 默认会把文件包成 ZIP，所以配置根元素是
`<zip-file>`：

```xml
<artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
  <zip-file>
    <pe-file path="XRD Toolkit.exe">
      <authenticode-sign/>
    </pe-file>
  </zip-file>
</artifact-configuration>
```

如果你上传的是整个发布 zip，路径要改成 zip 里面的实际相对路径（例如
`XRD Toolkit/XRD Toolkit.exe`），并确认 root 的嵌套层级；最容易踩的坑
就是“路径对不上，签名请求找不到文件”。

参考：
<https://docs.signpath.io/artifact-configuration/syntax>、
<https://docs.signpath.io/projects>

---

## 3. 接到 GitHub Actions

在仓库 Settings → Secrets and variables → Actions 里加：

**Secrets**

- `SIGNPATH_API_TOKEN`

**Variables**（也可以写死在 workflow，但变量更好改）

- `SIGNPATH_ORGANIZATION_ID`：组织 GUID
- `SIGNPATH_PROJECT_SLUG`：`xrd-toolkit`
- `SIGNPATH_SIGNING_POLICY_SLUG`：`release-signing`
- `SIGNPATH_ARTIFACT_CONFIGURATION_SLUG`：`windows-exe`

Workflow 顺序（在现有 Windows 打包步骤里插入）：

```yaml
permissions:
  actions: read
  contents: read

# 1) 把要签的 exe 单独放进一个干净目录
- name: Stage exe for signing
  shell: pwsh
  run: |
    New-Item -ItemType Directory -Force signing | Out-Null
    Copy-Item "dist/XRD Toolkit/XRD Toolkit.exe" "signing/XRD Toolkit.exe"

# 2) 上传给 SignPath（v4+ 的 upload-artifact 会输出 artifact-id）
- name: Upload unsigned exe
  id: upload-unsigned
  uses: actions/upload-artifact@v4
  with:
    name: xrd-toolkit-unsigned-exe
    path: signing/XRD Toolkit.exe
    if-no-files-found: error

# 3) 提交签名请求；人工批准后等待返回
- name: Sign with SignPath
  uses: signpath/github-action-submit-signing-request@v3
  with:
    api-token: ${{ secrets.SIGNPATH_API_TOKEN }}
    organization-id: ${{ vars.SIGNPATH_ORGANIZATION_ID }}
    project-slug: ${{ vars.SIGNPATH_PROJECT_SLUG }}
    signing-policy-slug: ${{ vars.SIGNPATH_SIGNING_POLICY_SLUG }}
    artifact-configuration-slug: ${{ vars.SIGNPATH_ARTIFACT_CONFIGURATION_SLUG }}
    github-artifact-id: ${{ steps.upload-unsigned.outputs.artifact-id }}
    wait-for-completion: true
    wait-for-completion-timeout-in-seconds: 3600
    output-artifact-directory: signed

# 4) 把签好的 exe 放回程序目录，再压最终 zip
- name: Put signed exe back
  shell: pwsh
  run: |
    Copy-Item "signed/XRD Toolkit.exe" "dist/XRD Toolkit/XRD Toolkit.exe" -Force
```

注意：

- 官方文档当前的 action 是 `@v3`；旧教程可能写 `@v2`，以
  <https://docs.signpath.io/trusted-build-systems/github> 当前版本为准。
- 签名请求要**人工批准**；默认等待可能只有 10 分钟，上面设成 1 小时。
  如果负责人在睡觉，就等下一次。
- 只使用 GitHub-hosted runner；不要用自建 runner 签 OSS。
- 同一个 job 里“上传 → 提交签名”最省事，artifact-id 直接可用。
- 签完再压 `XRD-Toolkit-windows.zip`，否则 zip 里的 exe 还是未签名的。

---

## 4. 验收

在 Windows 上：

```powershell
Get-AuthenticodeSignature "dist\XRD Toolkit\XRD Toolkit.exe" | Format-List
# 或
signtool verify /pa /v "dist\XRD Toolkit\XRD Toolkit.exe"
```

应看到签名有效、发布者为 **SignPath Foundation**，并带时间戳。

再在**干净的 Windows** 上下载 zip、解压、双击：

- 不再是 “Unknown publisher”；
- SmartScreen 可能仍提示一次，信誉需要积累；这不是失败。
- 不要承诺“签名后一定没有 SmartScreen”。

macOS 不受影响：仍按 `docs/使用说明` 的首次打开步骤放行。

---

## 5. 常见问题

| 现象 | 处理 |
|---|---|
| `artifact configuration` 找不到文件 | 打开 CI 上传的 artifact，确认 ZIP 里的实际路径；XML 的 `path` 必须完全匹配 |
| `Failed to retrieve GitHub App token` | SignPath 里没装/没授权 GitHub App；到 Trusted Build Systems 里重新链接仓库 |
| 签名请求一直 waiting | 人工批准还没点；去 app.signpath.io 批准，或调大 timeout |
| 提示 MFA 未开启 | 在 SignPath 账号设置里开 MFA；GitHub 也要开 |
| 申请被拒 | 常见原因：没有 code signing policy、没有正式 release、构建不在 GitHub-hosted runner、项目不够“已发布/有文档”、或维护者身份不可核实；补齐后重新申请 |
| exe 没有 ProductName/ProductVersion | SignPath 要求文件元数据；当前 spec 已生成 version 资源，下一次 Windows 构建会带上 |
| 签名后 SmartScreen 仍警告 | OV 证书信誉需积累；不是签名失败。EV/付费证书才可能立刻建立信誉 |

---

## 6. 本项目当前状态

已完成：

- `docs/CODE_SIGNING_POLICY.md`（含签名状态、角色、隐私声明）；
- README 首页 “Code signing policy” 链接；
- 本教程与申请表单建议值；
- Windows exe 的 ProductName/ProductVersion 元数据（spec 自动生成）；
- 现有 GitHub Actions 发布流程（Windows zip、selftest）。

当前状态 / 待做：

1. **2026-12-12：SignPath Foundation 申请未通过**，原因是公开可见度不足；当前 Windows 构建未签名。
2. 重新申请前，先积累真实外部信号：组里/同学实际使用与 issue、star（不要刷）、外部教程/blog、GitHub Discussions/issue 模板/CONTRIBUTING、实验室页面/poster/会议、持续发版和文档。
3. 如果签名成为用户阻塞，再考虑付费 SignPath subscription；通过后把 Organization ID / project / policy / artifact config 的 slug 和 API token 给我，我接 CI。
4. 接 CI 后做一次未签名 → 签名 → 验证的 dry run。

参考链接：

- 申请：<https://signpath.org/apply>
- 条款：<https://signpath.org/terms>
- 登录：<https://app.signpath.io/>
- GitHub 集成：<https://docs.signpath.io/trusted-build-systems/github>
- 项目/策略：<https://docs.signpath.io/projects>
- Artifact 配置：<https://docs.signpath.io/artifact-configuration/syntax>
- GitHub App：<https://github.com/apps/signpath>
- 免费 OSS 说明：<https://signpath.io/solutions/open-source-community>
