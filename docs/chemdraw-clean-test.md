# ChemDraw clean 结构整理验证报告（M3-B）

> 说明：本报告中的 `clean` 是 ChemDraw 的 **二维绘图布局整理** 命令（Clean Up Structure），不是三维构象优化、能量最小化或化学反应计算。

## 1. 实验目标与范围

验证 ChemDraw 的 `clean` 命令：

- `ChemDraw.sdef` 中 `clean` 命令的完整定义、可作用对象、参数和返回行为；
- 在一个独立测试副本上对 `document` 执行 `clean`；
- 在能够可靠选择对象的前提下对 `selection` 执行 `clean`；
- 观察执行前后二维布局、原子/键数量、SMILES、分子式、文件可重新打开性是否变化。

本次仍处于底层能力验证阶段：未创建 ChemDraw Adapter、MCP Server 或平台空适配器；AppleScript 仅封装在实验脚本 `tests/experiments/test_chemdraw_clean.py` 中；未操作用户原有的 `Untitled Document-1`；未关闭或退出 ChemDraw；未覆盖 M1/M2 报告。

## 2. 实验环境

| 项目 | 结果 | 证据级别 |
| --- | --- | --- |
| 系统 | macOS 26.6.2 (arm64, Darwin 25.6.0) | 本机已验证 |
| ChemDraw | `/Applications/ChemDraw 22.0.0.app`，版本 `22.0.0.22` | 本机已验证 |
| Bundle ID | `com.perkinelmer.ChemDraw.22` | 本机已验证 |
| 运行状态 | 运行中 PID `54433`；实验前后用户原有 `Untitled Document-1` 均保持打开 | 本机已验证 |
| 字典 | `Contents/Resources/ChemDraw.sdef`，24,436 字节 / 399 行 | 本机已验证 |

## 3. clean 命令字典定义（Step 1）

`sdef` 原始定义：

```xml
<command name="clean" code="CHMDClnS" description="Clean up the specified molecule, selection, or document">
    <direct-parameter type="specifier" optional="yes" />
</command>
```

分析结果：

| 项目 | 字典声明 |
| --- | --- |
| 命令名 / code | `clean` / `CHMDClnS` |
| 描述 | Clean up the specified molecule, selection, or document |
| 可作用对象（`responds-to clean`） | `document`、`selection-object`、`molecule` |
| direct-parameter | 类型 `specifier`，`optional="yes"` |
| 具名参数 `<parameter>` | 无 |
| 返回值 `<result>` | 未声明 |
| 运行时 stdout | 实际执行为空字符串（`''`） |

说明：

- 本次实际执行并验证了 `clean d`（document）与 `clean (selection of d)`（selection-object）；
- `molecule` 对象也在字典中声明响应 `clean`，但本次未单独测试；
- direct-parameter 为可选参数，但“省略参数时的实际默认行为”本次未测试，不据此推断会作用于什么对象。

## 4. 独立测试副本准备（Step 2）

所有操作只针对 `workspace/` 内的测试副本：

| 文件 | 路径 | 大小 | sha256 |
| --- | --- | --- | --- |
| 输入文件（不改动） | `workspace/input/chemdraw_test_input.cdxml` | 32,474 字节 | `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44` |
| clean 测试副本 | `workspace/intermediate/chemdraw_clean_test.cdxml` | 32,474 字节 | `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44` |
| clean 前导出 | `workspace/output/chemdraw_clean_before.cdxml` | 33,390 字节 | `eccac7143c1fe09e883960670a94a144c5170ffc6d5c33a298635f6e1744c591` |
| document clean 后导出 | `workspace/output/chemdraw_clean_after.cdxml` | 33,423 字节 | `aba334a1086e619382ba7fc73b713a166e1e041ded1e6c5a70692ed35fe70a3a` |
| selection clean 后导出 | `workspace/output/chemdraw_clean_selection_after.cdxml` | 33,433 字节 | `f63ccc7987bd6f438322ef2434ccdddd8cfd2324b4258032335ecf5eb89285a3` |

- 测试副本复制自 `workspace/input/chemdraw_test_input.cdxml`，复制后 sha256 与输入一致；
- 输入文件为 ChemDraw 随包样例 `b-Cypermethrin (stereochemistry).cdxml` 的既有实验副本；实验过程中未修改原始输入文件（实验前后输入文件哈希不变）；
- 所有输出文件使用独立文件名，没有覆盖已有输出或 M1/M2 报告；
- 该样例原始布局中键长并不完全统一：clean 前 150 条键的键长最小 20.855、平均 22.236、最大 29.999（CDXML 坐标单位），适合用来观察 `clean` 是否整理布局。

## 5. 执行过程与原始结果

### 5.1 运行注意事项（窗口前置）

实验过程中发现：

- 当 ChemDraw 未被激活时，`open POSIX file ...` 的 AppleEvent 可能长时间不返回甚至超时；调用 `activate` 后恢复；
- 新打开的测试文档不一定自动成为 `document 1`（最前窗口），而 `do command "selectAll"` 作用于最前文档；
- 因此脚本在每次打开测试文档后执行：
  ```applescript
  tell application id "com.perkinelmer.ChemDraw.22"
      activate
  end tell
  ```
  并在需要时将测试文档窗口置于最前：
  ```applescript
  tell application id "com.perkinelmer.ChemDraw.22"
      set index of (first window whose name is "chemdraw_clean_test.cdxml") to 1
  end tell
  ```
- 脚本在执行 `selectAll`/`clean` 前校验 `document 1` 名称为测试副本名，不满足即终止，避免对用户原有 `Untitled Document-1` 执行操作；
- 实验结束时未退出/重启 ChemDraw，`every document` 仅剩用户原有的 `Untitled Document-1`。

### 5.2 clean 前导出（Step 2）

打开测试副本（`returncode = 0`，stdout `'document chemdraw_clean_test.cdxml\n'`，耗时 0.679–0.730 s）后，先执行 `do command "selectAll"`（`returncode = 0`，耗时 0.131 s）并读取 SMILES / 分子式，再另存为 clean 前 CDXML：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_clean_test.cdxml"
    save d in POSIX file "/Users/grace/Desktop/chemistry-harness-integration/workspace/output/chemdraw_clean_before.cdxml" as "com.perkinelmer.cdxml"
end tell
```

- `returncode = 0`，`stdout = ''`，`stderr = ''`，耗时 0.136 s；
- 校验：文件存在，33,390 字节，XML 可解析，根标签 `CDXML`，140 个原子节点、150 个键节点、5 个 `fragment`；
- 读取文档属性后关闭该测试文档（`close ... saving no`，`returncode = 0`），确认文档列表只剩 `Untitled Document-1`。

clean 前选中态属性（`selectAll` 后读取）：

| 属性 | stdout | returncode |
| --- | --- | --- |
| `SMILES` | 见 5.6 原始字符串 | 0 |
| `Molecular Formula` | `C110H95Cl10N5O15` | 0 |

### 5.3 对 document 执行 clean（Step 3.1）

重新打开同一测试副本，确认最前文档为 `chemdraw_clean_test.cdxml` 后执行：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_clean_test.cdxml"
    clean d
end tell
```

原始结果：

- `returncode = 0`
- `stdout = ''`
- `stderr = ''`
- 耗时 0.130 s
- 未出现错误弹窗、超时或权限提示。

clean 后重新执行 `do command "selectAll"`（`returncode = 0`，耗时 0.120 s）读取属性：

| 属性 | stdout | returncode |
| --- | --- | --- |
| `SMILES` | 见 5.6 原始字符串 | 0 |
| `Molecular Formula` | `C110H95Cl10N5O15` | 0 |

随后导出 clean 后 CDXML：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_clean_test.cdxml"
    save d in POSIX file "/Users/grace/Desktop/chemistry-harness-integration/workspace/output/chemdraw_clean_after.cdxml" as "com.perkinelmer.cdxml"
end tell
```

- `returncode = 0`，`stdout = ''`，`stderr = ''`，耗时 0.141 s；
- 校验：文件存在，33,423 字节，XML 可解析，根标签 `CDXML`，140 原子 / 150 键 / 5 片段；
- 关闭测试文档，确认文档列表只剩 `Untitled Document-1`。

### 5.4 对 selection 执行 clean（Step 3.2）

在重新打开的测试副本上，通过已验证的 `do command "selectAll"` 建立非空 selection，先读取 selection 的 `SMILES` 确认非空（与 clean 前 SMILES 原始字符串一致，`returncode = 0`），再执行：

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    set d to first document whose name is "chemdraw_clean_test.cdxml"
    clean (selection of d)
end tell
```

原始结果：

- `returncode = 0`
- `stdout = ''`
- `stderr = ''`
- 耗时 0.114 s

随后另存为 `workspace/output/chemdraw_clean_selection_after.cdxml`（`returncode = 0`，耗时 0.166 s），校验：33,433 字节，XML 可解析，140 原子 / 150 键 / 5 片段。

补充观察：本次 `selectAll` 选中的是整个文档中的全部 5 个片段，因此本次 `selection clean` 与 `document clean` 的产出在坐标与属性上完全一致（按原子 id 比较 0 个坐标差异，原子/键非坐标属性 0 个差异）。这**不代表**对所有选择子集都等价；局部 selection（例如单选一个分子）本次未测试。

### 5.5 重新打开 clean 后文件（Step 4）

```applescript
tell application id "com.perkinelmer.ChemDraw.22"
    open POSIX file "/Users/grace/Desktop/chemistry-harness-integration/workspace/output/chemdraw_clean_after.cdxml"
end tell
```

- `returncode = 0`，`stdout = 'document chemdraw_clean_after.cdxml\n'`，`stderr = ''`，耗时 2.882 s；
- 文档列表确认新文档路径为输出文件；
- 重新执行 `selectAll` 后读取属性：
  - `SMILES`：与 5.3 中 clean 后内存中读取的 SMILES 原始字符串**完全一致**；与 clean 前原始字符串不同（差异见 5.6）；
  - `Molecular Formula`：`C110H95Cl10N5O15`，与 clean 前一致；
- 说明 clean 后保存的 CDXML 可以被 ChemDraw 正常重新打开并读取结构属性；
- 重新打开验证后关闭该文档，实验结束时文档列表只剩用户原有 `Untitled Document-1`。

### 5.6 clean 前后 SMILES 原始字符串对比

clean 前原始 SMILES（及 selection clean 前复核值）：

```text
N#C[C@H](OC([C@H]1[C@@H](/C=C(Cl)/Cl)C1(C)C)=O)C2=CC=CC(OC3=CC=CC=C3)=C2.N#C[C@H](OC([C@H]4[C@@H](/C=C(Cl)/Cl)C4(C)C)=O)C5=CC=CC(OC6=CC=CC=C6)=C5.N#C[C@H](OC([C@H]7[C@H](/C=C(Cl)/Cl)C7(C)C)=O)C8=CC=CC(OC9=CC=CC=C9)=C8.N#C[C@@H](OC([C@@H]%10[C@H](/C=C(Cl)/Cl)C%10(C)C)=O)C%11=CC=CC(OC%12=CC=CC=C%12)=C%11.N#C[C@@H](OC([C@@H]%13[C@@H](/C=C(Cl)/Cl)C%13(C)C)=O)C%14=CC=CC(OC%15=CC=CC=C%15)=C%14
```

document clean 后原始 SMILES（重新打开 clean 后文件读到的字符串与之完全相同）：

```text
N#C[C@H](OC([C@H]1[C@@H](/C=C(Cl)/Cl)C1(C)C)=O)C2=CC=CC(OC3=CC=CC=C3)=C2.N#C[C@H](OC([C@H]4[C@@H](/C=C(Cl)\Cl)C4(C)C)=O)C5=CC=CC(OC6=CC=CC=C6)=C5.N#C[C@H](OC([C@H]7[C@H](/C=C(Cl)\Cl)C7(C)C)=O)C8=CC=CC(OC9=CC=CC=C9)=C8.N#C[C@@H](OC([C@@H]%10[C@H](/C=C(Cl)\Cl)C%10(C)C)=O)C%11=CC=CC(OC%12=CC=CC=C%12)=C%11.N#C[C@@H](OC([C@@H]%13[C@@H](/C=C(Cl)\Cl)C%13(C)C)=O)C%14=CC=CC(OC%15=CC=CC=C%15)=C%14
```

逐字符对比事实：

- 两份 SMILES 长度均为 390 字符，按 `.` 分割均为 5 个组分；
- 第 1 个组分完全相同；
- 第 2–5 个组分各有且仅有 **1 个字符不同**：`/` 变为 `\`，位于 `[C@@H](/C=C(Cl)/Cl)` → `[C@@H](/C=C(Cl)\Cl)`（每个发生变化的片段中该处均为 `C=C(Cl)Cl` 偕二氯乙烯基；第 4、5 个片段同样只此一处）；
- 其余字符（包括所有 `@`/`@@` 手性标记、原子编号 `%10`/`%11` 等、`#`/`=`/括号顺序）完全一致；
- **不擅自认为不同字符串必然等价，也不擅自改写**：这里只记录原始字符串不同，并记录 CDXML 连接表对比结果（见 6.2）。差异位于偕二氯乙烯基 `C=C(Cl)Cl`：该双键同一端连接两个相同 Cl 取代基，按 SMILES 结构没有可定义 E/Z 双键立体异构；但本机未安装 RDKit 等独立解析工具，未做外部 toolkit 语义规范化验证。

## 6. clean 前后 CDXML 对比（Step 4）

### 6.1 原子/键数量、元素与连接关系

对 `chemdraw_clean_before.cdxml` 与 `chemdraw_clean_after.cdxml` 使用标准库 `xml.etree.ElementTree` 解析并对比：

| 对比项 | clean 前 | clean 后 | 是否一致 |
| --- | --- | --- | --- |
| `fragment` 数量 | 5 | 5 | 一致 |
| 原子节点 `<n>` 数量 | 140 | 140 | 一致 |
| 键节点 `<b>` 数量 | 150 | 150 | 一致 |
| 原子 id 集合与顺序 | 140 个 | 相同 | 一致 |
| 原子非坐标属性（含 `Element`、`NumHydrogens`、`AS` 等） | — | 仅 `p` 坐标变化，其余属性无变化 | 一致 |
| 每条键的端点 `B`/`E` 与 `Order` | 150 条 | 完全相同 | 一致 |
| 按（原子 id 端点 + 键级）排序的连接表签名 | — | 完全相同 (`topology_equal = True`) | 一致 |
| 分子式 | `C110H95Cl10N5O15` | `C110H95Cl10N5O15` | 一致 |

因此，就 CDXML 连接表层面可以证明：**原子数、键数、片段数、原子元素/隐氢标记以及每条键的连接端点和键级均未改变**，即分子的化学连接关系没有改变；clean 改变的是二维绘图坐标与绘图属性。

### 6.2 二维布局变化

坐标对比采用按原子 `id` 对齐（前后原子 id 集合完全一致）：

| 指标 | 结果 |
| --- | --- |
| 发生坐标变化的原子数（位移 > 1e-4） | 140 / 140 |
| 最大位移 | 113.320（原子 id `100`，dy = -113.32） |
| 平均位移 | 34.498 |
| 原子坐标包围盒（由 `<n p>` 计算） | 前 `[24.93, 43.67, 523.85, 401.00]` → 后 `[25.02, 49.33, 523.77, 407.19]` |
| CDXML 根节点 `BoundingBox` 属性 | 前 `7.85 43.29 535.50 405.50` → 后 `-5.62 49.08 547.09 414.94` |
| 键长（150 条键欧氏距离） | 前 min 20.855 / mean 22.236 / max 29.999 → 后 min 20.842 / mean 20.850 / max 20.855 |
| 5 个 `fragment` 的 `BoundingBox` | 全部发生变化（每个片段的二维排布被重新整理） |
| 变化最明显的片段示例 | fragment id `23`：前 `98.28 43.29 421.97 158.22` → 后 `140.14 49.08 386.02 141.14` |

其他绘图属性变化（均为绘图/显示相关属性，不影响 `B`/`E`/`Order` 连接表）：

- 12 条键的 `Display` 在 `WedgeBegin` 与 `WedgedHashBegin` 之间互换（6 条 `WedgeBegin → WedgedHashBegin`，6 条反向；属于楔形/虚线键的绘制方向调整）；
- 28 条键的 `BondCircularOrdering` 属性值发生变化（双键绘制排列/环排序相关）；
- 键的 `BS` 属性 150 条均为 `N`，前后无变化。

结论：clean **产生了明确可观察的二维绘图布局变化**：全部 140 个原子坐标改变、平均位移约 34.50、最大位移约 113.32，键长从较不均匀整理为约 20.85 的统一长度，5 个片段边界框均移动/变化。

## 7. 已经验证的能力

| 能力 | 状态 | 证据 |
| --- | --- | --- |
| 读取 sdef 中 `clean` 命令完整定义 | 已验证 | `CHMDClnS`，direct-parameter 为可选 `specifier`，无具名参数，无 `result` 声明 |
| `clean` 声明可作用对象 | 已验证（字典） | `document`、`selection-object`、`molecule` |
| 对 `document` 执行 clean | 已验证（成功） | `clean d` rc=0，stdout/stderr 空，0.130 s |
| 对 `selection` 执行 clean | 已验证（成功，全选场景） | `clean (selection of d)` rc=0，stdout/stderr 空，0.114 s |
| 对 `molecule` 对象执行 clean | 未测试 | sdef 有 `responds-to` 声明，本次未单独测试 |
| 省略 direct-parameter 时的默认行为 | 未测试 | sdef 标注 optional，本次未测试 |
| clean 后产生可观察的二维布局变化 | 已验证（是） | 140/140 原子坐标变化，平均位移 34.498，最大位移 113.320，键长均值 22.236→20.850 |
| clean 前后原子/键/片段数量不变 | 已验证（一致） | 140 / 150 / 5 → 140 / 150 / 5 |
| clean 前后连接关系（端点 + 键级）一致 | 已验证（一致） | 连接表签名完全相同，`topology_equal = True` |
| clean 前后分子式一致 | 已验证（一致） | 均为 `C110H95Cl10N5O15` |
| clean 前后 SMILES 原始字符串一致 | 已验证（不完全相同） | 4/5 片段各有 1 处 `/` → `\` 差异，其余一致；详见 5.6 |
| clean 前后文件可重新打开 | 已验证（可以） | 重新 open rc=0，2.882 s，可读取 SMILES/分子式 |
| clean 是三维构象优化/能量最小化 | 未验证/不适用 | 该命令是二维绘图布局整理，本次不将其描述为三维优化 |

## 8. 限制与注意事项

1. **clean 的语义边界**：本次结果只证明 `clean` 改变二维坐标与绘图属性（如键长归一化、楔形键显示方向、双键绘制定向），不能说明三维构象、能量、反应性质发生变化。
2. **selection 范围限制**：本次通过 `selectAll` 仅验证了整个文档全选后的 selection clean；局部选择（例如单选一个分子或部分原子）尚未验证。不能把“全选 selection clean 与 document clean 等价”推广到所有 selection 子集。
3. **SMILES 字符串差异**：原始 SMILES 字符串在 4/5 片段各有一处 `/` → `\` 差异，位于 `C=C(Cl)Cl` 偕二氯乙烯基；从 CDXML 连接表可证明原子/键连接关系与键级完全一致，且该双键同一端有两个相同 Cl 取代基、无可定义 E/Z；但由于本机无 RDKit，未做外部 toolkit 的 SMILES 规范化等价性验证。因此报告如实标注“原始字符串不完全一致”，不将其表述为“SMILES 完全相同”。
4. **molecule 对象与可选参数**：`clean` 字典声明可作用于 `molecule` 且 direct-parameter 可选，但本次没有单独测试 `molecule` 对象，也没有测试不带参数调用 `clean` 的行为。
5. **窗口前置与激活依赖**：实验中 `open` 在应用未激活时可能超时/延迟处理，且 `do command "selectAll"` 作用于最前文档；脚本必须显式 `activate`、将测试文档窗口 `set index ... to 1`、并校验 `document 1` 名称后再执行。正式封装中必须保留这一防护逻辑，防止误操作非测试文档。
6. **AppleScript 封装边界**：本次所有 AppleScript 仅封装在 `tests/experiments/test_chemdraw_clean.py` 中；未将 AppleScript 或 UTI 写入公共 tools 接口，未引入第三方依赖。

## 9. 下一步建议

- 若后续需要支持“对局部 selection 执行 clean”，应在单独实验中验证局部选择方式（例如 `selectNextStructure` 或经确认的选择命令）并在测试副本上进行；
- 若正式 Adapter 依赖 clean 作为结构整理步骤，需明确：clean 会修改文档状态（内存中坐标变化），保存后文件内容变化，应始终在副本/新输出文件上执行，避免覆盖用户原文件；
- 对 `molecule` 对象执行 clean 及省略 direct-parameter 的行为可在受控实验中补充验证；
- 本机尚未安装 RDKit，若需对 SMILES 做语义级规范化比对，应另立依赖评估任务，不在本阶段临时添加依赖；
- 目前已完成 M2 的打开/导出、M3-A 的 selection 属性读取和 M3-B 的 clean 验证，可据此评估统一 ChemDraw Adapter 的最小能力边界，但本阶段仍未开始实现 Adapter 或 MCP Server。
