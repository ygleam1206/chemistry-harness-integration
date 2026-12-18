# ChemDraw 本机安装环境与自动化接口调研报告

- 调研日期：2026-12-16
- 调研范围：仅环境检查与技术调研（只读）；未启动 ChemDraw、未安装软件、未修改 ChemDraw 配置或系统设置、未执行来源不明脚本
- 工作区：`/Users/grace/Desktop/chemistry-harness-integration`

## 0. 证据分级说明

本报告中的每条结论均标记证据级别：

| 标记 | 含义 |
| --- | --- |
| 【本机已验证】 | 已通过本机只读命令（系统命令、plist/sdef/文件读取）直接观察确认 |
| 【随包文档确认】 | 来自 ChemDraw 安装包自带的 Help / sdef / Info.plist 等官方随包资料，未做运行时验证 |
| 【待实验】 | 尚未在本机验证，需要后续实验才能确认 |
| 【未知】 | 当前无法确认，不做猜测 |

---

## 1. 本机环境信息

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 操作系统 | macOS 26.6.2（Build 25G83） | 【本机已验证】`sw_vers` |
| 内核 | Darwin 25.6.0（RELEASE_ARM64_T8142） | 【本机已验证】`uname -a` |
| CPU 架构 | arm64（Apple Silicon） | 【本机已验证】`uname -m` |
| Rosetta 2 | 已安装（`/Library/Apple/usr/share/rosetta` 存在，`oahd` 运行中），`arch -x86_64 /usr/bin/uname -m` 返回 `x86_64` | 【本机已验证】 |
| 命令行工具 | `/Library/Developer/CommandLineTools`（未安装完整 Xcode，因此 `sdef` 命令不可用：`requires Xcode`） | 【本机已验证】 |
| Python | 系统 `/usr/bin/python3` 3.9.6；`/Library/Frameworks/Python.framework/Versions/3.14/bin/python3` 3.14.0；Homebrew Python；Miniforge conda（base、omni_deploy、xmimic） | 【本机已验证】 |
| RDKit | 当前所有已检查的 Python 环境中均未安装（`ModuleNotFoundError: No module named 'rdkit'`） | 【本机已验证】 |
| MOE | `/Applications` 下未发现 MOE | 【本机已验证】 |

---

## 2. ChemDraw 安装与版本信息

### 2.1 主应用

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 是否已安装 | 是 | 【本机已验证】 |
| 应用路径 | `/Applications/ChemDraw 22.0.0.app` | 【本机已验证】 |
| Bundle Identifier | `com.perkinelmer.ChemDraw.22` | 【本机已验证】LaunchServices (`path to application id`) + `mdls` + Info.plist |
| 显示名 | `ChemDraw 22.0.0`（`CFBundleName` = ChemDraw） | 【本机已验证】 |
| 版本 | `CFBundleShortVersionString` = `22.0.0.22`，`CFBundleVersion` = `22`；框架 `ChemDrawUI` / `ChemDrawBase` 同为 `22.0.0.22` | 【本机已验证】Info.plist / 框架 Info.plist |
| 签名状态 | 未签名（`code object is not signed at all`）；`spctl` 评估为 `rejected (source=no usable signature)` | 【本机已验证】`codesign` / `spctl` |
| 隔离属性 | 带 `com.apple.quarantine`（来源标记为 WeChat） | 【本机已验证】`xattr -l` |
| 安装时间 | 应用文件时间 2022-10-25（随 ChemOffice 2022 发布） | 【本机已验证】 |
| 可执行文件架构 | `Contents/MacOS/ChemDraw` 仅含 `x86_64`（单架构，非 Universal），在 arm64 上依赖 Rosetta 2 运行 | 【本机已验证】`file` / `lipo -info` |
| 是否在运行 | 调研时未运行（`pgrep` 无 ChemDraw 进程） | 【本机已验证】 |
| 授权/激活状态 | 未验证（需要启动应用查看，本次未启动） | 【未知】 |

补充观察：

- 安装包内还包含 `Contents/Library/QuickLook/CDQuickLook.qlgenerator`（QuickLook 预览生成器，支持 `cdx` / `cdxml`）、`Contents/Frameworks/{ChemDrawBase,ChemDrawUI,PkiCoreChemistry}.framework`、`Contents/Resources/ChemDraw.sdef`、`Contents/Resources/SpecialPurpose/ChemDraw Help` 等。【本机已验证】
- `Contents/PlugIns` 为空目录。【本机已验证】
- 应用内未包含 Python 解释器、`.so` 扩展或任何 ChemScript 库。【本机已验证】

### 2.2 伴随应用 ChemOffice+

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 路径 | `/Applications/ChemOffice+.app` | 【本机已验证】 |
| Bundle Identifier | `com.perkinelmer.chemofficeplus` | 【本机已验证】 |
| 版本 | `1.4.0-master-15` | 【本机已验证】 |
| 技术形态 | Electron 应用（`Resources/app/package.json`，依赖 `@chemdraw/chemistry-service`、`@chemdraw/core`、`@chemdraw/electron`、`@pki-chemistry/node-native-toolbox` 等），带 `chemdraw-support`、`ct-file-support`、`office-support` 三个 extension | 【本机已验证】 |
| 可执行文件 | `Contents/MacOS/ChemOffice+`（x86_64） | 【本机已验证】 |
| 自动化接口 | 未发现文档化的 CLI 参数（主进程入口仅见 `process.argv`），推测为图形化配套应用/服务宿主 | 【本机已验证】文件层面；具体功能【未知】 |

### 2.3 用户级数据目录（只读查看）

`~/Library/Application Support/com.perkinelmer.ChemDraw/` 下存在 `Add-ins`、`Scripts`、`Samples`、`Stationery`、`Templates`、`Monomers`、`Nicknames` 等子目录，其中 `Scripts`、`Add-ins`、`Samples` 为空。【本机已验证】

`~/Library/Preferences/com.perkinelmer.ChemDraw.22.plist` 存在（含窗口位置等偏好），未做任何写入。【本机已验证】

---

## 3. AppleScript / Apple Events 探测结果

### 3.1 支持声明（静态）

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| `NSAppleScriptEnabled` | `true` | 【本机已验证】Info.plist |
| `OSAScriptingDefinition` | `ChemDraw.sdef` | 【本机已验证】Info.plist |
| 字典文件 | `/Applications/ChemDraw 22.0.0.app/Contents/Resources/ChemDraw.sdef`（24,436 字节，398 行，含 Standard Suite 与 ChemDraw Suite） | 【本机已验证】直接读取文件 |
| 应用内是否提供 AppleScript 目录说明 | `Contents/Resources/SpecialPurpose/Scripts/Read Me.rtf` 内容为："Place ChemDraw applescripts in this folder" | 【本机已验证】 |
| `sdef` 命令 | 不可用（本机仅有 CommandLineTools，`sdef` 需要完整 Xcode），退出码 0 但输出 `xcode-select: error: ... requires Xcode`；改为直接解析 bundle 内 `.sdef` 文件 | 【本机已验证】 |

### 3.2 字典公开的命令（ChemDraw.sdef）

Standard Suite（`code="????"`）：

| 命令 | 说明 | 关键参数 |
| --- | --- | --- |
| `close` | 关闭文档/窗口 | `saving`（yes/no/ask）、`saving in`（file） |
| `count` | 统计元素数量 | `each` |
| `make` | 新建对象 | `new`、`at`、`with data`、`with properties` |
| `open` | 打开文档 | 直接参数：一个或多个 file；可选 `as`（text 文件类型） |
| `print` | 打印 | file / specifier |
| `quit` | 退出应用 | `saving`（yes/no/ask） |
| `save` | 保存文档 | 直接参数：specifier；`in`（file）、`as`（text，文件类型或 MIME 类型） |

ChemDraw Suite（`code="CHMD"`）：

| 命令/能力 | 说明 | 证据 |
| --- | --- | --- |
| `clean` | 清理/规整指定 molecule、selection 或 document 的二维结构（`CHMDClnS`） | 【本机已验证】sdef |
| `do` | 执行指定的菜单项或命令（`miscmenu`），作用对象可为 `menu item` 或 `command` | 【本机已验证】sdef |
| `menu item` / `command` 的 `do` | 可通过 `do` 触发菜单命令，并可读取 `enabled`、`wholly selected` 等状态 | 【本机已验证】sdef |

### 3.3 字典公开的对象与属性（与本项目最相关部分）

- `application`
  - 元素：`documents`、`windows`、`menus`、`menu items`、`commands`
  - 属性：`version`、`ChemDraw Items folder`、`frontmost`、`tolerance`、`show attachment ranks`、`show reaction map`、`automatic reaction maps`、`TIFF color model/compression/resolution`
- `document`
  - 元素：`imported pictures`、`atoms`、`bonds`、`arrows`、`curves`、`captions`、`objects`、`molecules`
  - 属性：`name`、`modified`、`file`、`autosave`、`selection`、`window`，以及绘图样式属性（`background color`、`bold width`、`bond spacing`、`caption font/size`、`chain angle`、`fixed length`、`label font/size`、`line width`、`magnification` 等）
  - 响应：`close`、`print`、`save`、`clean`
- `selection-object`（`CDDocumentSelection`）
  - 属性：`contents`（返回 `structure` 剪贴板数据）、`SMILES`（只读 text）、`Molecular Formula`、`Molecular Weight`、`Exact Mass`、`Elemental Analysis`、`characters`、`bounds`、`picture`（只读 PDF NSData）
  - 响应：`clean`
- 其他对象：`window`、`object`、`imported picture`、`atom`、`bond`、`arrow`、`curve`、`caption`、`molecule`（可 `clean`）、`menu`、`menu item`、`command`、剪贴板数据类型 `structure` / `ISIS Sketch` / `picture` / `spectrum`、`RGB color` 以及 TIFF 颜色模型/压缩枚举。

### 3.4 判断：能否用于打开、导出、执行操作

| 能力 | 判断 | 证据级别 |
| --- | --- | --- |
| 打开文件 | 字典提供 `open`（支持多文件、可指定 `as` 类型），应用 Info.plist 也声明支持 `open` 事件（`responds-to name="open"`） | 【随包文档确认】 |
| 导出/另存为其他格式 | 字典 `save ... in <file> as <text 类型/MIME>` 提供格式入口；可用格式取决于 ChemDraw 的 Save As 列表（见第 6 节）。具体格式字符串取值未在本机实测 | 【随包文档确认】+ 格式列表部分【待实验】 |
| 规整结构（clean up） | `clean` 命令直接暴露在 document / selection-object / molecule 上 | 【随包文档确认】 |
| 读取选中结构信息 | `selection` 的 `SMILES`、`Molecular Formula`、`Molecular Weight`、`Exact Mass`、`Elemental Analysis`、`picture` | 【随包文档确认】 |
| 触发菜单命令 | `do` 命令可作用于 `menu item` / `command`，理论上可触发任意可用菜单项 | 【随包文档确认】 |
| 运行时实际可用性 | 本次未启动 ChemDraw，未执行 `osascript` 通话，未验证 TCC 自动化授权弹窗、激活/授权状态、是否要求前台窗口、Rosetta 下稳定性 | 【待实验】 |

关键限制提示：

- sdef 中 `open` 的 `as` 与 `save` 的 `as` 都只声明为 `text`，合法取值来自 ChemDraw 的格式弹出菜单，sdef 未枚举可用格式名；需要在后续实验中探测。
- 应用未签名且带隔离属性，首次启动可能被 Gatekeeper 拦截或需要人工放行（本次未做任何绕过操作）。【本机已验证签名/隔离属性；启动行为待实验】

---

## 4. CLI 探测结果

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| PATH 中是否存在 `chemdraw` / `chemoffice` / `ChemScript` / `cdxml2mol` 等命令 | 均不存在（`which` 返回 not found） | 【本机已验证】 |
| ChemDraw 包内可执行文件 | 仅有 `Contents/MacOS/ChemDraw`（主程序 x86_64）、`Contents/Library/QuickLook/CDQuickLook.qlgenerator/Contents/MacOS/CDQuickLook`、以及框架/动态库（`ChemDrawBase`、`ChemDrawUI`、`PkiCoreChemistry`、`libFlxCore`、`libFlxComm`、`Pki3DFormats`、`lib3mf` 等） | 【本机已验证】 |
| 包内是否存在脚本/批处理入口 | 未发现（无 Python 解释器、无 `.so`、无独立 CLI 工具） | 【本机已验证】 |
| `/usr/local/bin`、`/opt`、`/Library` 下的 ChemOffice/PerkinElmer 附加组件 | 未发现任何 ChemScript/ChemOffice 安装目录或命令行工具；未发现 PerkinElmer/Revvity 相关的 pkg 安装收据（`pkgutil`/`/var/db/receipts` 无匹配） | 【本机已验证】 |
| 系统级“打开文件”方式 | LaunchServices 可解析 bundle id；`open -a "ChemDraw 22.0.0.app" file` 或 `open file.cdxml` 理论可交给 ChemDraw 打开；Info.plist 还声明了 URL scheme `chemdraw` 与 `com.perkinelmer.chemdraw.addin` | 【本机已验证】Info.plist；实际行为【待实验】 |
| ChemOffice+ 可执行程序 | Electron 主程序，入口仅见 `process.argv`，未发现文档化命令行接口 | 【本机已验证】文件层面 |
| QuickLook 生成器 | `CDQuickLook` 可为 `cdx`/`cdxml` 生成预览/缩略图，理论上可配合 `qlmanage -t` 做无主程序渲染 | 【本机已验证】存在与 UTI；实际命令效果【待实验】 |

结论：当前本机**不存在**可用的 ChemDraw 官方命令行接口；CLI/批处理转换能力为**无**（已验证）。任何“命令行转换化学结构文件”的需求只能通过 AppleScript、GUI 自动化或外部化学信息学工具（RDKit/OpenBabel 等）实现。

---

## 5. ChemScript 探测结果

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 本机是否安装 ChemScript | 否。`/Applications`、`/Library`、`~/Library/Application Support`、`/usr/local`、`/opt` 下均无 ChemScript 目录/库；所有 Python 环境均无法 `import ChemScript22`；安装包内仅有帮助文档与图标提及 ChemScript | 【本机已验证】 |
| 安装包内的 ChemScript 资料 | `Contents/Resources/SpecialPurpose/ChemDraw Help/Content/ChemScript chapter/` 包含说明文档（简介、工作原理、入门、教程、脚本编辑等） | 【本机已验证】 |
| ChemScript 形态（文档） | 面向 ChemOffice 的化学信息学 SDK，以 Python（`from ChemScript22 import *`）与 C#/.NET 形式提供；功能含格式转换、盐剥离、规范化、SDG/Cleanup、理化性质、名称↔结构（Professional 级）等 | 【随包文档确认】 |
| 平台支持 | 随包文档中的路径与入口均为 Windows 语境（`Start > All Programs > ChemOffice 2022 > ChemScript API Reference`、`C:\ProgramData\PerkinElmerInformatics\ChemOffice2022\ChemScript\Examples\`、`execute the scripts using either the Windows command line or any development environment`）；**文档未声明 macOS 支持** | 【随包文档确认】 |
| macOS 是否有官方 ChemScript 可用 | 未知。本机未安装，随包资料未说明，需向厂商文档/技术支持确认 | 【未知】/【待实验】 |
| 其他脚本组件（ChemDraw Add-ins） | 随包 Help 记载 Add-in Manager 与“Creating a ChemDraw Add-in”：以 `.chemdrawaddin` 包（JSON 元数据 `chemdraw-addin-metadata.json` + JavaScript/HTML 代码）形式安装，支持本地与远程 Add-in；文档注明 Windows 需 ChemOffice/ChemDraw Professional，Mac 需 ChemDraw Professional，且完整 Add-in Manager 需 Professional 级激活。本机用户目录 `Add-ins` 为空、包内仅自带一个 ChemACX Add-in | 【随包文档确认】+ 本机存在性【本机已验证】；可用性与激活状态【待实验】 |

结论：本机**没有**可用的 ChemScript；不能把 Windows 上 ChemScript 的能力直接视作本机可用。包内 Help 中的 ChemScript 章节只是随 ChemDraw 附带的文档，不代表已安装 SDK。

---

## 6. 文件格式支持情况

依据：ChemDraw 22 Info.plist 的 `CFBundleDocumentTypes` / `UTImportedTypeDeclarations` / `UTExportedTypeDeclarations`、LaunchServices 注册的 claimed UTIs、sdef 属性，以及随包 Help（Exporting）。除特别说明外均为【本机已验证】的声明层面事实；实际读写行为【待实验】。

| 格式 | ChemDraw 角色 | 标识/扩展名 | 证据与备注 |
| --- | --- | --- | --- |
| CDXML | 原生（Owner/Editor），导出类型 | `com.perkinelmer.cdxml` / `com.cambridgesoft.cdxml`，`.cdxml`，MIME `chemical/x-cdxml` | 本机已验证；随包 Help 将 ChemDraw XML 列为可保存的文本格式 |
| CDX | 原生（Owner/Editor） | `com.perkinelmer.cdx`，`.cdx` | 本机已验证；二进制原生格式 |
| CTP / CTS / CDS / CHM | 模板/模板库/旧版 ChemDraw | `.ctp`/`.cts`/`.cds`/`.chm` | 本机已验证 |
| MOL / MOL V3000 | 导入并编辑（Editor） | `com.mdli.molfile`（`chemical/x-mdl-molfile`）、`com.perkinelmer.external.mdl3000`，`.mol` | 本机已验证；Help 将 MDL MolFile 列为可保存文本格式 |
| SDF / SDF V3000 | 导入并编辑（Editor） | `com.mdli.sketchfile`、`com.perkinelmer.external.sdf3`，`.sdf`/`.sd` | 本机已验证；Help 示例含 “Expand Generic Structure To SDF” |
| RDF / RDfile（含 V3000）、RXN（含 V3000） | 导入并编辑 | `.rdf`/`.rd`、`.rxn` | 本机已验证 |
| SMILES | 导入类型声明 + AppleScript 读取 | `org.opensmiles.smiles`（`chemical/smiles`），无文件扩展名 | 本机已验证：UTI 声明 + sdef `selection.SMILES` 只读属性；ChemScript Help 也把 SMILES 列为可读写格式。ChemDraw 界面内从 SMILES 生成结构的具体入口（粘贴/Convert Name to Structure 等）【待实验】 |
| CML、TGF、SKC、CT、MSM、SMD、CIF | 导入/查看或编辑 | `.cml`、`.tgf`、`.skc`、`.ct`、`.msm`、`.smd`、`.cif` | 本机已验证 Info.plist |
| 图像/文档导出相关 | 可打开/编辑或查看 | PDF、PNG、JPEG、TIFF、GIF、BMP、EPS、SVG、PICT、3MF | 本机已验证 Info.plist；`selection.picture` 可经 AppleScript 取得 PDF 数据（sdef） |
| 谱图数据 | 查看（Viewer） | `jdx`/`dx`、`spc` | 本机已验证 |

### 作为 ChemDraw ↔ RDKit / MOE 数据交换媒介的分析

| 媒介 | 适合度 | 说明 | 证据级别 |
| --- | --- | --- | --- |
| CDXML | 适合作为 ChemDraw 侧“无损主格式” | ChemDraw 原生 XML（`com.perkinelmer.cdxml`），保留绘图布局、样式、标注、反应等丰富信息，随包 Help 明确列为保存格式；但通用化学工具链对 CDXML 的直接解析支持有限（RDKit 通常不内置 CDXML 解析，需转换或第三方工具），因此更适合作为“存档/交换给 ChemDraw”而非直接喂给 RDKit/MOE | 格式支持【本机已验证】；RDKit 侧支持情况【待实验】（本机未装 RDKit） |
| MOL / MOLfile（含 V3000） | 推荐作为通用最小交换格式 | ChemDraw 声明为 Editor 并可保存，RDKit、MOE 等通用化学工具普遍支持单分子 MOL；适合单分子结构传递，但会丢失部分 ChemDraw 绘图装饰信息 | ChemDraw 侧【本机已验证】；工具链侧【待实验】 |
| SDF | 推荐用于批量/多分子交换 | 多条记录 + 属性字段，ChemDraw 声明支持读写，RDKit、MOE 通用；适合批量结构在 Python 与 ChemDraw 之间往返 | 同上 |
| SMILES | 仅适合简单连接性/文本检索交换 | 轻量、RDKit 原生支持，但丢失二维布局、绘图样式、反应/复合物等；ChemDraw 有 SMILES UTI 与 AppleScript 读取能力，是否支持“以 SMILES 保存文档”需后续验证（更可能通过 selection 属性或剪贴板） | 【待实验】 |

推荐的分层策略：

1. **ChemDraw ↔ Python 侧**：以 `CDXML` 保留 ChemDraw 原生内容，同时导出 `SDF/MOL` 作为 RDKit 可处理副本；
2. **Python ↔ MOE**：以 `SDF/MOL`（必要时 SMILES）作为交换；
3. 避免把 SMILES 当作 ChemDraw 与 RDKit/MOE 之间的唯一媒介（信息损失最大）。

---

## 7. 自动化能力总结

| 方式 | 本机可用性 | 能力 | 风险/限制 | 证据级别 |
| --- | --- | --- | --- | --- |
| AppleScript / Apple Events | 静态确认支持（字典存在、`NSAppleScriptEnabled=true`、应用响应 open/print/quit/save/clean，do 菜单命令） | 打开文件、保存/导出（`save ... as <类型>`）、规整结构（`clean`）、读取选中结构的 SMILES/分子式/分子量/精确质量/PDF 图像、枚举与触发菜单命令 | 运行时未验证；应用为 x86_64 需 Rosetta；未签名+隔离属性；可能触发 macOS 自动化授权弹窗；`do`/菜单名与格式名需探测；保存可能依赖 UI/前台 | 【随包文档确认】+ 运行时【待实验】 |
| 命令行接口（CLI） | 无 | 无 | 不要猜测不存在的命令 | 【本机已验证】 |
| ChemScript | 未安装 | （Windows 语境下的 Python/C# SDK：格式转换、Cleanup、SDG、性质计算等） | macOS 是否提供官方版本未知；即使安装也是独立于 ChemDraw GUI 的 SDK | 未安装【本机已验证】；macOS 支持【未知】 |
| ChemDraw Add-ins（JS/HTML） | 机制存在于文档，本机未安装任何自定义 add-in | 可在 ChemDraw 内扩展菜单/交互，支持本地与远程 add-in | 需要 ChemDraw Professional 激活；需要开发 .chemdrawaddin 包；自动化调用入口未验证 | 【随包文档确认】/【待实验】 |
| 文件格式交换（CDXML/MOL/SDF/SMILES） | 格式声明已验证，实际读写待实验 | 通过文件与 RDKit、MOE 交换；可与 AppleScript 组合实现“打开→导出”或“外部生成→ChemDraw 打开” | 需要明确调用链路（谁负责打开与保存）；CDXML 对 RDKit 不直接通用 | 声明【本机已验证】；端到端【待实验】 |
| GUI 自动化（System Events 等） | 未探测 | 理论上可模拟菜单点击/键盘输入 | 脆弱、依赖窗口布局与辅助功能权限，不作为首选 | 【待实验】 |
| QuickLook 预览（`CDQuickLook`） | 生成器存在 | 可为 cdx/cdxml 生成缩略图/预览，适合展示用途 | 仅渲染预览，不提供结构转换或编辑；qlmanage 实际行为待实验 | 存在性【本机已验证】；效果【待实验】 |

---

## 8. 推荐的下一步实验

> 说明：以下实验需要实际启动 ChemDraw，可能触发 macOS 自动化权限弹窗或首次启动对话框，本次调研阶段未执行；建议在用户确认后按序进行，且每次实验使用 `workspace/input` 中的副本文件，避免改动原始资料。

1. **启动与版本握手**
   - 运行 `osascript -e 'tell application id "com.perkinelmer.ChemDraw.22" to get version'`。
   - 记录：Rosetta 启动耗时、是否弹出 Gatekeeper/激活/许可对话框、macOS“自动化”授权是否出现、当前授权等级（ChemDraw Prime/Professional/Viewer）。
2. **文档打开能力**
   - 用 AppleScript `open POSIX file (...)` 与 `open -a` 两种方式分别打开测试 `cdxml`、`mol`、`sdf` 文件，读取 `name of every document`、`file of document 1`。
3. **导出格式与格式字符串探测**
   - 枚举菜单/命令以发现 Save As 可选格式，验证 `save document 1 in POSIX file "..." as "<类型>"` 对 `CDXML`、`MDL Molfile`、`MDL SDfile`、`SMILES` 等的实际行为与确切字符串取值（必要时用 MIME 类型）。
   - 验证导出的文件能否被 RDKit/MOE 正确读取（见实验 6）。
4. **结构信息读取与 Cleanup**
   - 新建或打开一个含苯环的结构，执行 `clean` 后检查坐标变化；读取 `selection` 的 `SMILES`、`Molecular Weight`、`Molecular Formula`、`Exact Mass`、`picture`（PDF）。
   - 验证是否必须先选中对象（`select`），以及无 GUI 焦点时的行为。
5. **`do` 命令与菜单命令稳定性**
   - 列出 `name of every menu item` / `command`，测试 `do menu item "..."` 或 `do command "..."` 执行 Cleanup、导出等动作的可靠性与命名稳定性。
6. **RDKit 链路验证（后续环境准备阶段）**
   - 在项目 Python 环境中安装 RDKit（本次不安装），验证 `CDXML→MOL/SDF→RDKit→SDF→ChemDraw` 往返；确认 RDKit 是否需要额外 CDXML 解析方案，或统一以 MOL/SDF 为交换格式。
7. **ChemScript / Add-in 官方支持确认**
   - 查询厂商官方文档确认 ChemScript 22 是否提供 macOS 版本；若需要，评估 `.chemdrawaddin` 方案及其激活前提。
8. **稳定性与批处理测试**
   - 测试连续打开/导出多文件时的超时、内存、崩溃恢复；确认 AppleScript 能否在后台/最小化状态工作以及是否需要“无对话框”保存。
9. **安全与部署前置确认**
   - 记录当前未签名/隔离来源应用的运行风险，决定是否由用户正式安装签名版本（本次不得修改应用或绕过 Gatekeeper）。

---

## 9. 明确结论

1. **推荐优先采用的自动化方式**
   - **首选：AppleScript / Apple Events。** 本机 ChemDraw 22.0.0.22 明确内置脚本字典 `ChemDraw.sdef`，声明支持打开、保存/导出、`clean` 规整、读取选中结构的 SMILES/分子式/分子量/精确质量/PDF 图像，以及通过 `do` 触发菜单命令，是目前唯一有官方字典支撑的本机直控渠道。
   - **配套：CDXML + MOL/SDF 文件层交换。** 用 CDXML 保留 ChemDraw 原生内容，用 MOL/SDF 与 RDKit、MOE 交换；SMILES 仅作轻量辅助。

2. **已经得到本机验证的能力与事实**
   - macOS 26.6.2 / arm64，Rosetta 2 可用；
   - ChemDraw 22.0.0.22 安装在 `/Applications/ChemDraw 22.0.0.app`，Bundle ID `com.perkinelmer.ChemDraw.22`，仅 x86_64，未签名、带隔离属性；
   - `NSAppleScriptEnabled=true`、`OSAScriptingDefinition=ChemDraw.sdef`，字典文件存在且包含上述命令/对象；
   - 本机无任何 ChemDraw CLI、无 ChemScript 安装、包内无 Python 嵌入；
   - CDXML/CDX/MOL/SDF/SMILES 等格式的 UTI 与文件关联已在 Info.plist 确认；
   - 当前本机各 Python 环境未安装 RDKit，`/Applications` 无 MOE。

3. **还需要进一步验证的能力**
   - AppleScript 运行时可用性（启动、权限弹窗、激活状态、前台要求、Rosetta 下稳定性）；
   - `save ... as` 的格式字符串取值与各格式导出实际效果；
   - `do`/菜单项名称与可执行命令范围；
   - SMILES 在 ChemDraw 中的实际导入/导出路径；
   - CDXML/MOL/SDF 在 ChemDraw ↔ RDKit ↔ MOE 间的端到端往返；
   - ChemScript 是否有 macOS 版本、ChemDraw Professional 激活状态与 Add-in 机制是否可用；
   - QuickLook 预览、`chemdraw://` URL scheme 的可用性。

4. **如果 ChemDraw 无法通过脚本直接控制的替代方案**
   - **文件层解耦**：用 RDKit/OpenBabel 在 Python 中直接处理 MOL/SDF/SMILES 与结构计算/转换，仅在需要 ChemDraw 绘图/排版时再用 `open -a` 辅助打开，人工或半自动导出；
   - **CDXML 作为对接协议**：由外部生成或消费 CDXML，通过 LaunchServices 打开/保存，减少对 AppleScript 的强依赖；
   - **ChemDraw Add-in（JS/HTML）**：若具备 Professional 激活，可用 `.chemdrawaddin` 在 ChemDraw 内提供按钮/命令，配合文件交换；
   - **QuickLook 渲染**：`CDQuickLook` 仅用于生成 cdx/cdxml 预览图，不承担转换任务；
   - **GUI 自动化（System Events/CGEvent）**：仅作为最后手段，需辅助功能权限且稳定性差；
   - **远程 Add-in / 官方 SDK**：若项目需深度自动化且厂商确认 macOS 支持，再评估 ChemScript 或远程 Add-in。
