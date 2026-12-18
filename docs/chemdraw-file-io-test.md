# ChemDraw 文件打开与格式导出验证报告（M2-A / M2-B）

- 实验日期：2026-12-16
- 实验脚本：`tests/experiments/test_chemdraw_file_io.py`
- 字典检查报告：`docs/chemdraw-applescript-dictionary.md`
- 实验性质：真实能力验证；未实现 MCP Server / 公共 tools / 完整 Adapter / RDKit / MOE / 工作流

## 1. 实验目标

在 M1 已验证 `osascript` 可读取 ChemDraw 版本的基础上，验证 ChemDraw 22.0.0.22（macOS）能否通过 AppleScript 完成真实文件处理任务：

1. 读取并确认 `ChemDraw.sdef` 中 `open` / `save` / `document` / `selection-object` / `clean` 的真实语法；
2. 在测试副本上打开 CDXML 文件并验证文档真实打开；
3. 将测试文件另存导出为 CDXML、MOL、SDF、PDF；
4. 对生成文件做存在性、大小、扩展名与格式基本特征检查；
5. 如实记录失败情况与原因。

## 2. 实验环境

| 项目 | 值 |
| --- | --- |
| 项目根目录 | `/Users/grace/Desktop/chemistry-harness-integration` |
| 操作系统 | macOS 26.6.2 (arm64) |
| ChemDraw 路径 | `/Applications/ChemDraw 22.0.0.app` |
| Bundle ID | `com.perkinelmer.ChemDraw.22` |
| ChemDraw 版本 | `22.0.0.22`（`CFBundleVersion = 22`） |
| 实验期间进程 | PID 54433（实验前已运行，未做冷启动） |
| 用户原有文档 | `Untitled Document-1`（全程保持打开，未被关闭或修改） |
| Python | `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`（3.14.0） |
| 依赖 | 仅 Python 标准库 |
| 超时设置 | 每次 `osascript` 调用 30 秒 |

## 3. 字典检查结果

- 字典文件：`/Applications/ChemDraw 22.0.0.app/Contents/Resources/ChemDraw.sdef`（24,436 字节，399 行）。
- 本机未安装完整 Xcode，`/usr/bin/sdef` 不可用（`requires Xcode`），因此直接只读解析 bundle 内 sdef XML。
- 关键声明均已存在：`open`、`save`、`clean`、`close`、`do`。
- `open`：直接参数为 `file` 列表，可选 `as`（`text`，文件类型解释方式）。
- `save`：直接参数为 `specifier`，可选 `in`（`file`）与 `as`（`text`，说明为“The file type or MIME type ... see the popup menu in the Save As dialog”）。
- 字典**未枚举**合法格式名称/ MIME 取值；从 Info.plist 与 `ChemDrawBase` 二进制字符串中确认了候选 UTI 与 MIME 类型（CDXML：`com.perkinelmer.cdxml` / `chemical/x-cdxml`；MOL：`com.mdli.molfile` / `chemical/x-mdl-molfile`；SDF：`com.mdli.sketchfile` / `chemical/x-mdl-sdfile`；PDF：`com.adobe.pdf` / `application/pdf`）。
- `clean`：直接参数为可选 `specifier`（molecule / selection / document）；`document`、`selection-object`、`molecule` 均响应 `clean`。
- 完整声明记录见 `docs/chemdraw-applescript-dictionary.md`。

## 4. 使用的输入文件

实验前 `workspace/input/`、`workspace/intermediate/`、`workspace/output/` 均为空，没有用户提供的化学结构文件。按照约束没有随意生成 CDXML，也没有使用空文件，而是选用 ChemDraw 安装包自带的官方真实样例作为测试输入，并复制到 `workspace/intermediate/` 作为实验副本：

| 项目 | 值 |
| --- | --- |
| 样例来源 | `/Applications/ChemDraw 22.0.0.app/Contents/Resources/SpecialPurpose/Samples/b-Cypermethrin (stereochemistry).cdxml` |
| 来源文件大小 | 32,474 字节 |
| 实验副本 | `workspace/intermediate/chemdraw_test_input.cdxml` |
| 副本大小 | 32,474 字节 |
| sha256（来源与副本一致） | `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44` |
| 实验后原始样例 sha256 | 与实验前一致，未被修改 |
| 样例结构概况 | CDXML 1.0；包含 5 个 fragment，共 140 个原子、150 条键（5 个 28 原子结构） |

说明：这是对 M2 任务中“`workspace/input/` 缺少测试样本”的实际处理记录；未来若需针对用户指定结构做测试，请将文件放入 `workspace/input/`。

## 5. 打开文件的命令和结果

### 5.1 打开命令

实际执行命令（由 Python `subprocess.run(["osascript", "-e", script], timeout=30)` 调用）：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    open POSIX file "/Users/grace/Desktop/chemistry-harness-integration/workspace/intermediate/chemdraw_test_input.cdxml"
end tell
```

### 5.2 打开结果

| 项目 | 实测值 |
| --- | --- |
| returncode | `0` |
| stdout | `'document chemdraw_test_input.cdxml\n'` |
| stderr | `''` |
| 耗时 | `0.796 秒` |
| timed_out | `False` |

### 5.3 “文件是否真实打开”的验证（非仅凭返回码）

通过查询 ChemDraw 文档列表进行验证：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set docLines to {}
    repeat with d in every document
        set docPath to ""
        try
            set docPath to POSIX path of (file of d as alias)
        end try
        set end of docLines to ((id of d) as text) & " | " & (name of d) & " | " & docPath
    end repeat
    set AppleScript's text item delimiters to linefeed
    return docLines as text
end tell
```

查询输出（打开后）：

```text
6.12826336E+8 | chemdraw_test_input.cdxml | /Users/grace/Desktop/chemistry-harness-integration/workspace/intermediate/chemdraw_test_input.cdxml
-1.804162144E+9 | Untitled Document-1 | 
```

验证依据：

- 文档数量由 1 增至 2；
- 出现新文档 `chemdraw_test_input.cdxml`，其 `file` 路径解析为测试副本绝对路径；
- 用户原有 `Untitled Document-1` 仍在列表中，未被关闭。

**结论：文件打开验证成功。**

验证后通过 `close (first document whose name is "chemdraw_test_input.cdxml") saving no` 仅关闭本次打开的测试文档（returncode 0），`Untitled Document-1` 保持打开。

## 6. 各种格式的导出命令和结果

每个格式独立执行：重新打开测试副本 → 查询新文档 → 执行 `save ... in ... as ...` 尝试候选类型 → 校验 → 关闭本次实验文档。每个输出文件使用独立文件名且写入 `workspace/output/`，未覆盖已有文件。

通用 AppleScript 模板：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_test_input.cdxml"
    save d in POSIX file "<输出文件绝对路径>" as "<类型标识符>"
end tell
```

### 6.1 CDXML

| 尝试顺序 | 类型标识符 | returncode | stderr / stdout | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | `chemical/x-cdxml` | 1 | stderr: `execution error: “ChemDraw 22.0.0”遇到一个错误：The document cannot be exported to the "chemical/x-cdxml" format. (-50)` | 0.180s | 失败 |
| 2 | `com.perkinelmer.cdxml` | 0 | stdout `''`，stderr `''` | 0.274s | 成功 |

输出：`workspace/output/chemdraw_test_output.cdxml`（33,389 字节，sha256 `72eb8d126bb754a8dcb0efc4218e522737c19e972b7d6a807c0d09bd34334210`）。

### 6.2 MOL / MDL Molfile

| 尝试顺序 | 类型标识符 | returncode | stderr / stdout | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | `chemical/x-mdl-molfile` | 1 | stderr: `... The document cannot be exported to the "chemical/x-mdl-molfile" format. (-50)` | 0.171s | 失败 |
| 2 | `com.mdli.molfile` | 0 | stdout `''`，stderr `''` | 0.269s | 成功 |

输出：`workspace/output/chemdraw_test_output.mol`（13,900 字节，sha256 `67de5f8584e437d4e9c00ab7c2a0fee5b9f8b1d139701a84e83c89a16a5b5c71`）。

### 6.3 SDF / MDL SDfile

| 尝试顺序 | 类型标识符 | returncode | stderr / stdout | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | `chemical/x-mdl-sdfile` | 1 | stderr: `... The document cannot be exported to the "chemical/x-mdl-sdfile" format. (-50)` | 0.188s | 失败 |
| 2 | `com.mdli.sketchfile` | 0 | stdout `''`，stderr `''` | 0.295s | 成功 |

输出：`workspace/output/chemdraw_test_output.sdf`（13,605 字节，sha256 `bf8e3c36fac8400c62f75285a4f2e6cf84f560130e67a159d793827d64e23a63`）。

### 6.4 PDF

| 尝试顺序 | 类型标识符 | returncode | stderr / stdout | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | `application/pdf` | 1 | stderr: `... The document cannot be exported to the "application/pdf" format. (-50)` | 0.165s | 失败 |
| 2 | `com.adobe.pdf` | 0 | stdout `''`，stderr `''` | 0.394s | 成功 |

输出：`workspace/output/chemdraw_test_output.pdf`（30,784 字节，sha256 `e1ba6540f1e82890bdd4b2b1bf212c82d28d19bdd34d426f9a982f8960d3f2f4`）。

### 6.5 导出过程小结

- 4 种格式均在第二次尝试（UTI file type 标识符）时成功，`returncode = 0`，stdout/stderr 均为空，耗时均小于 0.5 秒，未出现超时或用户交互提示。
- 所有 MIME 类型写法均被 ChemDraw 以错误 `-50` 明确拒绝（`The document cannot be exported to the "<mime>" format.`），说明虽然 sdef 描述为“file type or MIME type”，本机实际可用的 `as` 取值是 **UTI file type 标识符**，不能使用上述 MIME 字符串。
- 每个导出完成后均按路径定位并关闭本次实验打开的文档；用户原有 `Untitled Document-1` 始终未被关闭。

## 7. 文件校验结果

| 输出文件 | 存在 | 大小 | 扩展名 | 基本特征检查 | 结论 |
| --- | --- | --- | --- | --- | --- |
| `chemdraw_test_output.cdxml` | 是 | 33,389 | `.cdxml` | `<?xml` 声明；含 `<CDXML` 根元素；Python `ElementTree` 解析成功，根标签 `CDXML`；头部 `CreationProgram="ChemDraw 22.0.0.22"` | 文件生成成功，基本格式校验通过 |
| `chemdraw_test_output.mol` | 是 | 13,900 | `.mol` | ASCII 文本；第 4 行 counts line 为 `140150  0  0  1  0  0  0  0  0999 V2000`（140 原子、150 键）；含 `M  END`；共 307 行 | 文件生成成功，基本格式校验通过 |
| `chemdraw_test_output.sdf` | 是 | 13,605 | `.sdf` | ASCII 文本；首个记录 counts line 为 ` 28 30  0 ... V2000`；含 `M  END`；含 5 个 `$$$$` 记录分隔符（与输入 5 个 fragment 对应）；共 320 行 | 文件生成成功，基本格式校验通过 |
| `chemdraw_test_output.pdf` | 是 | 30,784 | `.pdf` | `%PDF-1.3` 文件头；末尾含 `%%EOF`；系统 `file` 识别为 `PDF document, version 1.3, 1 pages` | 文件生成成功，基本格式校验通过（仅展示格式） |

补充说明：

- 以上校验属于“基本格式特征”层面检查，未使用 RDKit / MOE 等外部工具做化学数据语义级校验。
- PDF 是展示格式，不等价于可继续编辑的化学结构数据；不能作为 ChemDraw ↔ RDKit/MOE 的结构交换格式。
- 输出文件均实际保存在 `workspace/output/`，未发生覆盖（实验前 output 目录为空）。

## 8. 失败情况及原因

1. **MIME 类型作为 `save ... as` 参数失败（真实结果，非缺陷）**
   - 现象：`chemical/x-cdxml`、`chemical/x-mdl-molfile`、`chemical/x-mdl-sdfile`、`application/pdf` 均返回 `returncode = 1`，stderr 为 `The document cannot be exported to the "<mime>" format. (-50)`。
   - 原因：ChemDraw 本机实现只接受 UTI file type 标识符（如 `com.perkinelmer.cdxml`），不接受 Info.plist / 二进制中同样出现的 MIME 字符串；sdef 的 “file type or MIME type” 描述在运行时并不覆盖这些 MIME 取值（至少在这 4 个格式上）。
   - 处理：按已从应用元数据确认的候选 UTI 进行第二次尝试，全部成功；已如实记录两次尝试。

2. **实验脚本初次运行的两次自身错误（已修正，不影响最终结果）**
   - 文档查询 AppleScript 最初使用变量名 `lines`，与 ChemDraw 脚本术语冲突，报错 `不能将“every line”设置为“{}”(-10006)`；重命名变量为 `docLines` / `docPath` 后正常。
   - `document id` 在 AppleScript 文本化时为科学计数法（如 `6.12826336E+8`），脚本改为按文档绝对路径/名称定位并关闭，避免精度问题；同时可避免误关闭用户原文档。

3. **未出现的问题**
   - 未出现 TCC 自动化权限弹窗或错误（-1743）、Gatekeeper 阻塞、激活对话框或超时。
   - 实验前 ChemDraw 已处于运行状态（与 M1 相同），冷启动路径仍未验证。

## 9. 已经验证的能力

- 读取并解析本机 ChemDraw `ChemDraw.sdef`，确认 `open` / `save` / `clean` / `close` / `do` 声明存在。
- 通过 `open POSIX file "<绝对路径>"` 打开 CDXML 测试副本：`returncode 0`，stdout 返回 `document chemdraw_test_input.cdxml`，并通过查询文档列表确认新文档及其磁盘路径。
- 通过 `save (first document whose name is "...") in POSIX file "..." as "<UTI>"` 成功导出 4 种格式：
  - CDXML：`com.perkinelmer.cdxml`
  - MOL：`com.mdli.molfile`
  - SDF：`com.mdli.sketchfile`
  - PDF：`com.adobe.pdf`
- 确认 MIME 类型字符串（`chemical/x-cdxml`、`chemical/x-mdl-molfile`、`chemical/x-mdl-sdfile`、`application/pdf`）在 `save ... as` 中被拒绝（error -50）。
- 导出文件经存在性、大小、扩展名与格式头部特征检查全部通过。
- 可通过 `close (first document whose name is "...") saving no` 只关闭指定实验文档，不关闭用户原有的 `Untitled Document-1`。
- 原始样例与测试副本 sha256 一致且实验后未变化，未覆盖输出文件。

### 能力验证表

| 能力 | 是否验证成功 | 实际结果 | 备注 |
| --- | --- | --- | --- |
| 字典读取 | 是 | sdef 24,436 字节 / 399 行；`open`/`save`/`clean`/`close`/`do` 声明均存在；`sdef` 命令行工具因缺 Xcode 不可用，改直接解析 XML | 字典未枚举合法 `as` 取值 |
| 文件打开 | 是 | `open POSIX file ...` returncode 0，stdout `document chemdraw_test_input.cdxml`；文档列表中新增该文档且路径匹配测试副本 | 使用 ChemDraw 随包样例副本（workspace 原为空） |
| CDXML 导出 | 是 | MIME `chemical/x-cdxml` 失败(-50)；UTI `com.perkinelmer.cdxml` 成功；33,389 字节；XML 可解析，根元素 `CDXML` | 输出 `workspace/output/chemdraw_test_output.cdxml` |
| MOL 导出 | 是 | MIME `chemical/x-mdl-molfile` 失败(-50)；UTI `com.mdli.molfile` 成功；13,900 字节；V2000，140 原子/150 键，含 `M  END` | 输出 `workspace/output/chemdraw_test_output.mol` |
| SDF 导出 | 是 | MIME `chemical/x-mdl-sdfile` 失败(-50)；UTI `com.mdli.sketchfile` 成功；13,605 字节；V2000，5 条记录（5 个 `$$$$`），含 `M  END` | 输出 `workspace/output/chemdraw_test_output.sdf` |
| PDF 导出 | 是 | MIME `application/pdf` 失败(-50)；UTI `com.adobe.pdf` 成功；30,784 字节；`%PDF-1.3`，1 页 | 输出 `workspace/output/chemdraw_test_output.pdf`；仅展示格式，非结构数据 |
| `clean` 命令 | 未测试 | — | 本次任务范围外，字典声明已确认 |
| `selection` 属性（SMILES/分子量等） | 未测试 | — | 本次任务范围外 |
| 打开文件指定 `as` 类型 | 未测试 | — | 本次未使用 `open ... as` |
| 冷启动路径 | 未测试 | — | 实验前 ChemDraw 已在运行 |

## 10. 尚未验证的能力

1. 冷启动：ChemDraw 未运行时，AppleScript 能否直接拉起应用，以及是否触发 Gatekeeper / 激活 / TCC 权限弹窗（M1 与本 M2 均在应用已运行状态下完成）。
2. `open ... as "<类型>"` 指定文件类型解释方式的行为；本次仅验证无 `as` 的自动识别打开。
3. `clean` 命令的实际效果与参数行为。
4. `selection` 对象属性读取（`SMILES`、`Molecular Formula`、`Molecular Weight`、`Exact Mass`、`Elemental Analysis`、`picture`、`contents`）。
5. `do` 命令触发菜单命令的可用性与稳定性。
6. 面向批量/循环场景的多文件打开与连续导出稳定性、内存与错误恢复。
7. 导出文件在 RDKit / MOE 中的语义级读取与往返保真度（当前本机未装 RDKit，未集成 MOE）。
8. 其他候选格式（如 SVG、CDX、RXN、SMILES 导出等）的实际可用 UTI 标识符。
9. ChemDraw 授权等级（Prime / Professional 等）对导出的限制（本次未出现授权阻碍，但等级未确认）。

## 11. 下一步建议

1. **封装适配器前先固化格式标识符映射**：基于本次实测，macOS AppleScript 的 `save ... as` 应使用 UTI（`com.perkinelmer.cdxml`、`com.mdli.molfile`、`com.mdli.sketchfile`、`com.adobe.pdf`），不要使用 MIME 字符串；后续可继续探测 SVG、CDX、RXN、SMILES 等格式的 UTI 并记录在实验层。
2. **开展选区与属性能力验证（M2 后续）**：在打开的测试副本中选择结构，验证 `selection` 的 `SMILES`、分子式、分子量、精确质量与 `clean`。
3. **验证冷启动路径**：在用户确认关闭 ChemDraw 后，重复打开/导出流程，记录启动耗时、Gatekeeper/激活/权限弹窗；若有用户交互提示立即停止并报告。
4. **验证 RDKit 往返**：在项目环境中安装 RDKit 后，验证导出的 MOL/SDF 可被 RDKit 读取，并验证 RDKit 输出再回到 ChemDraw 的流程；PDF 仅用于展示。
5. **设计统一接口时保持平台隔离**：AppleScript 继续封装在 macOS 实验/适配器实现内，公共接口表达“打开文档 / 导出格式 / 读取属性”等能力语义，不暴露 AppleScript 与格式字符串细节。
