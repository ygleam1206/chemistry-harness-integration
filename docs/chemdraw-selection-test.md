# ChemDraw selection 属性读取验证报告（M3-A）

## 1. 实验目标与范围

验证本机 macOS ChemDraw 通过 AppleScript 读取 `document.selection` 所代表选中对象的以下属性：

- `SMILES`
- `Molecular Formula`
- `Molecular Weight`
- `Exact Mass`
- `Elemental Analysis`

同时确认：

- 没有选中对象时读取这些属性的行为；
- AppleScript 字典中是否能直接创建 selection；
- 是否可以通过已声明的 AppleScript 命令触发“全选”。

本次仅做底层能力验证：AppleScript 封装仅存在于实验脚本 `tests/experiments/test_chemdraw_selection.py` 中，不进入公共 tools / adapters 接口；未创建 Adapter 或 MCP Server；未操作用户原有文档 `Untitled Document-1`；未关闭或退出 ChemDraw。

## 2. 实验环境

| 项目 | 结果 | 证据级别 |
| --- | --- | --- |
| 系统 | macOS 26.6.2 (arm64, Darwin 25.6.0) | 本机已验证 |
| ChemDraw | `/Applications/ChemDraw 22.0.0.app`，版本 `22.0.0.22` | 本机已验证 |
| Bundle ID | `com.perkinelmer.ChemDraw.22` | 本机已验证 |
| 运行状态 | 运行中 PID `54433`；实验前已打开用户文档 `Untitled Document-1` | 本机已验证 |
| 字典 | `Contents/Resources/ChemDraw.sdef` 存在，24,436 字节 / 399 行 | 本机已验证 |

## 3. 字典检查（Step 1）

### 3.1 `document.selection` 定义

`ChemDraw.sdef` 第 170 行：

```xml
<property name="selection" code="sele" type="selection-object" description="The current selection"/>
```

- 属于 `document` 类；
- 类型为 `selection-object`；
- sdef 未显式声明 `access` 属性；本次实验只验证了读取，没有验证写入或构造 selection。

### 3.2 `selection-object` 定义

`ChemDraw.sdef` 第 188–217 行，`code="csel"`，`description="The selection visible to the user"`，`cocoa class="CDDocumentSelection"`。

| 属性 | sdef 类型 | sdef 读写声明 | 说明 |
| --- | --- | --- | --- |
| `bounds` | `rectangle` | 未显式声明 | 选中对象边界矩形；本次未测试 |
| `contents` | `structure` | `access="r"` | 选中结构内容；本次未测试 |
| `Elemental Analysis` | `text` | `access="r"` | 选中结构元素分析 |
| `Exact Mass` | `real` | `access="r"` | 选中结构精确质量 |
| `Molecular Formula` | `text` | `access="r"` | 选中结构分子式 |
| `Molecular Weight` | `real` | `access="r"` | 选中结构分子量 |
| `picture` | `picture` | `access="r"` | 选中对象图片；本次未测试 |
| `SMILES` | `text` | `access="r"` | 选中结构 SMILES |
| `characters` | `text` | `access="r"` | 选中标题文字；本次未测试 |

这些读写权限是字典声明，不等于运行时行为已经全部验证；本次实际验证的是 `SMILES`、`Molecular Formula`、`Molecular Weight`、`Exact Mass`、`Elemental Analysis` 五个只读属性。

### 3.3 是否存在直接创建 selection 的命令

- sdef 中声明的 `<command>` 共 9 个，`commands_with_select_in_sdef = []`，**没有名为 `select` 或 `selection` 的 AppleScript 命令**。
- 但应用在运行时通过 `command` 类暴露了菜单命令对象。只读枚举 `name of every command` 能看到 `selectAll`、`invertSelection`、`selectNextStructure`、`selectPreviousStructure` 等名称。
- sdef 中存在 `do` 命令（`code="miscmenu"`），其 direct-parameter 为 `specifier`，且 `command` 类声明响应 `do`。
- 本次实测使用已验证可用的写法：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    do command "selectAll"
end tell
```

执行前通过 `enabled of command "selectAll"` 读取到 `true`（命令存在且启用）。这不是凭空编造的 `select` 命令，而是通过字典声明的 `do` 命令触发运行时暴露的 `selectAll` 命令。

运行限制记录：

- `every command` / `count of commands` 这类整体枚举调用返回错误 `-10000`；
- `name of every command` 与按名引用 `command "selectAll"` 可用；
- `do ...` 作用于当前最前的文档窗口，因此在执行前必须确保测试文档窗口位于最前，否则可能误操作其他文档。

## 4. 测试文件（Step 2）

workspace 中原本没有用户提供的测试输入，本次沿用 M2 已验证的同一份官方随包样例副本：

| 用途 | 路径 | 大小 | sha256 |
| --- | --- | --- | --- |
| 输入文件 | `workspace/input/chemdraw_test_input.cdxml` | 32,474 字节 | `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44` |
| 本次实验副本 | `workspace/intermediate/chemdraw_selection_test.cdxml` | 32,474 字节 | `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44` |

来源：ChemDraw 随包样例 `b-Cypermethrin (stereochemistry).cdxml`。在工作区中即为 `workspace/input/chemdraw_test_input.cdxml`；实验前 `workspace/input/` 为空时从已验证的 `workspace/intermediate/chemdraw_test_input.cdxml` 复制，未覆盖任何已有文件。实验脚本只在 `workspace/intermediate/chemdraw_selection_test.cdxml` 副本上操作，每次运行前后输入与副本 sha256 一致。

该 CDXML 文件包含：

- 5 个 `fragment`；
- 140 个原子节点 `<n>`；
- 150 个键节点 `<b>`；
- 5 个片段均为含立体化学标记的 `b-Cypermethrin` 分子副本，化学式为 `C22H19Cl2NO3`。

## 5. 打开测试副本与执行命令

实验脚本先调用 `activate` 激活 ChemDraw，打开副本后再将测试文档窗口通过标准 `window` 的 `index` 置为 1，并校验最前文档名为 `chemdraw_selection_test.cdxml`，确认后才执行任何读取/选择命令。

### 5.1 打开命令与结果

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    open POSIX file "/Users/grace/Desktop/chemistry-harness-integration/workspace/intermediate/chemdraw_selection_test.cdxml"
end tell
```

- `returncode = 0`
- `stdout = 'document chemdraw_selection_test.cdxml\n'`
- `stderr = ''`
- 耗时：0.709–0.768 s
- 文档列表查询确认新文档路径为 `workspace/intermediate/chemdraw_selection_test.cdxml`。

为将测试文档置于最前执行的命令：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set index of (first window whose name is "chemdraw_selection_test.cdxml") to 1
end tell
```

- `returncode = 0`，耗时 0.108 s，置前后 `name of document 1` 变为 `chemdraw_selection_test.cdxml`。
- 说明：在某些运行时刻，新打开的文档不会自动成为 `document 1`，而 `do command "selectAll"` 作用于最前文档。因此脚本在置前后都校验最前文档名，若不是测试文档则终止，不触碰 `Untitled Document-1`。

### 5.2 没有明确选中对象时读取属性（Step 3.1）

打开文档后未执行任何选择命令，对每个属性分别执行独立 `osascript` 调用，模板如下：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_selection_test.cdxml"
    return (SMILES of selection of d)
end tell
```

各属性原始结果：

| 属性 | returncode | stdout（原始） | stderr | 耗时 |
| --- | --- | --- | --- | --- |
| `SMILES` | 0 | `''`（空字符串，仅换行） | `''` | 0.114 s |
| `Molecular Formula` | 0 | `''`（空字符串，仅换行） | `''` | 0.105 s |
| `Molecular Weight` | 0 | `0.0` | `''` | 0.101 s |
| `Exact Mass` | 0 | `0.0` | `''` | 0.109 s |
| `Elemental Analysis` | 0 | `''`（空字符串，仅换行） | `''` | 0.109 s |

结论：

- 无选中对象时读取属性**不报错**，全部 `returncode = 0`；
- 文本属性返回空字符串，数值属性返回 `0.0`；
- selection **没有回退为整个 document**，不会把文档中全部 5 个分子自动当作选中对象返回数据。

### 5.3 创建 selection 并读取属性（Step 3.2 / 3.3）

先查询命令状态（只读）：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    return {name of command "selectAll", (enabled of command "selectAll") as text, (short description of command "selectAll")}
end tell
```

- `returncode = 0`，`stdout = 'selectAll, true, \n'`，耗时 0.176 s。

执行全选：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    do command "selectAll"
end tell
```

- `returncode = 0`，`stdout = ''`，`stderr = ''`，耗时 0.126 s。

随后分别对每个属性执行独立 `osascript` 调用，模板：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_selection_test.cdxml"
    return (Molecular Formula of selection of d)
end tell
```

#### 原始属性结果

| 属性 | returncode | stdout（原始） | stderr | 耗时 |
| --- | --- | --- | --- | --- |
| `SMILES` | 0 | 见下方原始字符串 | `''` | 0.102 s |
| `Molecular Formula` | 0 | `C110H95Cl10N5O15` | `''` | 0.096 s |
| `Molecular Weight` | 0 | `2081.49` | `''` | 0.098 s |
| `Exact Mass` | 0 | `2075.37099439` | `''` | 0.110 s |
| `Elemental Analysis` | 0 | `C, 63.47; H, 4.60; Cl, 17.03; N, 3.36; O, 11.53` | `''` | 0.108 s |

原始 SMILES（未做规范化或改写）：

```text
N#C[C@H](OC([C@H]1[C@@H](/C=C(Cl)/Cl)C1(C)C)=O)C2=CC=CC(OC3=CC=CC=C3)=C2.N#C[C@H](OC([C@H]4[C@@H](/C=C(Cl)/Cl)C4(C)C)=O)C5=CC=CC(OC6=CC=CC=C6)=C5.N#C[C@H](OC([C@H]7[C@H](/C=C(Cl)/Cl)C7(C)C)=O)C8=CC=CC(OC9=CC=CC=C9)=C8.N#C[C@@H](OC([C@@H]%10[C@H](/C=C(Cl)/Cl)C%10(C)C)=O)C%11=CC=CC(OC%12=CC=CC=C%12)=C%11.N#C[C@@H](OC([C@@H]%13[C@@H](/C=C(Cl)/Cl)C%13(C)C)=O)C%14=CC=CC(OC%15=CC=CC=C%15)=C%14
```

### 5.4 与已知结构信息的一致性核对（Step 4）

- SMILES 按 `.` 分割得到 **5 个组分**，与输入 CDXML 中 5 个 fragment 一致；
- 分子式 `C110H95Cl10N5O15` = 5 × `C22H19Cl2NO3`（样例中单个 b-Cypermethrin 分子的分子式），元素计数一致；
- 分子量 `2081.49` ≈ 5 × 416.30，与 5 个分子总量一致；
- 精确质量 `2075.37099439` ≈ 5 × 415.0742，与 5 个分子总量一致；
- 元素分析 `C, 63.47; H, 4.60; Cl, 17.03; N, 3.36; O, 11.53` 与 `C110H95Cl10N5O15` 的元素占比量级一致；
- 原始 SMILES 中 5 个片段均保留了手性标记 `@`/`@@` 与 4 个 `Cl` 相关的图案（每个片段 `C=C(Cl)Cl` 偕二氯乙烯基），与样例名 `b-Cypermethrin (stereochemistry)` 对应；
- 本次没有使用 RDKit 或其他化学品 toolkit 做独立 SMILES 解析/分子式复核（本机未安装），以上为与样例已知分子式的手工量纲核对，不把“字符串未规范化”当作不等价依据。

### 5.5 实验后清理

- 实验文档 `chemdraw_selection_test.cdxml` 通过 `close (first document whose name is "...") saving no` 关闭，`returncode = 0`；
- 实验后 `every document` 只包含用户原有的 `Untitled Document-1`；
- 未保存修改到 `workspace/input/chemdraw_test_input.cdxml` 或 `workspace/intermediate/chemdraw_selection_test.cdxml`（副本哈希与输入保持一致）；
- ChemDraw 进程未退出、未重启。

## 6. 已经验证的能力

| 能力 | 状态 | 证据 |
| --- | --- | --- |
| 读取 `document.selection` 声明与 `selection-object` 类型 | 已验证 | sdef 第 170、188–217 行 |
| sdef 中存在 `select`/`selection` 命令 | 已验证：不存在 | sdef 9 个 `<command>` 中无匹配 |
| 通过声明的 `do` 命令调用运行时 `selectAll` 创建全选 | 已验证 | `do command "selectAll"` rc=0，耗时 0.126 s |
| 无选中对象时读取属性行为 | 已验证 | 5 个属性 rc=0；文本为空、数值为 0.0 |
| 选中对象时读取 SMILES | 已验证 | 返回 5 组分原始 SMILES 字符串 |
| 选中对象时读取 Molecular Formula | 已验证 | `C110H95Cl10N5O15` |
| 选中对象时读取 Molecular Weight | 已验证 | `2081.49` |
| 选中对象时读取 Exact Mass | 已验证 | `2075.37099439` |
| 选中对象时读取 Elemental Analysis | 已验证 | `C, 63.47; H, 4.60; Cl, 17.03; N, 3.36; O, 11.53` |
| 将指定测试文档窗口置为最前 | 已验证 | `set index of window ... to 1` rc=0，0.108 s |
| `bounds` / `contents` / `picture` / `characters` 属性读取 | 未测试 | sdef 有声明，本次未覆盖 |
| 单独选中某一个分子（单选/局部选择）后的属性读取 | 未测试 | 本次通过 `selectAll` 仅验证了全选 |
| 通过 sdef 直接写入/构造 selection | 未测试 | sdef 未显式声明写权限，本次不尝试 |
| 通过 `selectNextStructure` 等运行时命令选择单个结构 | 未测试 | 仅枚举到命令名，未执行 |

## 7. 限制与注意事项

1. **selection 的语义**：`selection` 是“当前用户可见的选择”，不是文档对象本身。无选中时返回空值/0，不会自动返回整个文档。
2. **创建 selection 的方式**：sdef 没有 `select` 命令；本次通过 `do command "selectAll"` 触发了运行时菜单命令 `selectAll`。这不是 sdef 中独立声明的 `select` 命令，后续封装时需要显式记录对 `do` + `command` 名称的依赖。
3. **最前窗口与激活**：`open` 在 ChemDraw 未被激活时可能返回超时/排队；且新打开的测试文档不一定自动成为 `document 1`。脚本使用 `activate` + 设置标准 `window` 的 `index` 将测试文档置前，并在执行 `selectAll` 前校验 `document 1` 名称；若不一致直接终止，避免误操用户文档。
4. **选择范围**：当前只验证了 `selectAll`（全选 5 个片段），未验证单个分子、部分原子的 selection，也未验证 `selection` 属性写入。
5. **AppleScript 封装边界**：上述命令仅存在于 `tests/experiments/test_chemdraw_selection.py` 实验脚本，不得直接暴露到公共 tools 接口；正式 Adapter 需另行设计安全的作用域与窗口前置策略。

## 8. 下一步建议

- 如需支持单分子选择，可在单独实验中验证运行时 `selectNextStructure` / `selectPreviousStructure` 或菜单命令语义，并始终确认目标文档为测试副本；
- 在正式 Adapter 设计中采用“激活应用 + 按文档窗口置前 + 校验文档名/路径”的防护步骤，避免对用户文档执行选择类命令；
- 对 `bounds`、`contents`、`picture` 等尚未测试属性按需补充验证，不直接推断其行为；
- 后续若需要程序化解析/验证 SMILES 语义，可另立依赖评估任务引入 RDKit，而不是在本阶段为通过实验临时添加依赖。
