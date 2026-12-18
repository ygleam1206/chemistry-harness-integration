# ChemDraw Adapter 实现报告（M4-B）

本报告记录基于 `docs/chemdraw-adapter-interface.md` 契约实现的最小可运行 ChemDraw Adapter，包括公共接口、macOS AppleScript 实现、真实执行结果、单元测试与集成测试结果、未支持能力及后续建议。

## 1. 实现范围与目录

新增文件：

```
adapters/
└── chemdraw/
    ├── __init__.py                       # 导出公共模型、异常、基类与 WorkspacePolicy
    ├── base.py                           # ChemDrawAdapter 抽象接口、格式辅助、WorkspacePolicy
    ├── models.py                         # Format/Capability/ErrorCode/AdapterResult 等公共模型
    ├── exceptions.py                     # 内部异常层级与 AdapterErrorInfo 映射
    └── macos/
        ├── __init__.py                   # 导出 MacOSAppleScriptAdapter
        └── applescript_adapter.py        # macOS AppleScript 实现（平台细节集中封装）

tests/
└── adapter/
    └── chemdraw/
        ├── __init__.py
        ├── test_models.py                # 公共模型与异常单元测试（12 项）
        ├── test_workspace_security.py    # workspace 路径与覆盖规则单元测试（11 项）
        ├── test_macos_adapter.py         # 无 ChemDraw 的 macOS Adapter 单元测试（7 项）
        └── test_macos_adapter_integration.py # 真实 ChemDraw 集成测试（3 项，需 ChemDraw 运行时）
```

设计约束执行情况：

- 公共层（`adapters/chemdraw/__init__.py`、`base.py`、`models.py`、`exceptions.py`）不出现 AppleScript、osascript、UTI、Bundle ID 等平台细节。
- macOS 平台细节（Bundle ID、UTI 映射、AppleScript 脚本、窗口置前、osascript 执行与错误分类）全部封装在 `adapters/chemdraw/macos/applescript_adapter.py` 内部。
- 仅使用 Python 标准库，未引入第三方依赖。
- 未实现 MCP Server、RDKit Adapter、MOE Adapter、Windows/Linux 实现。
- 未修改已有实验报告；`docs/chemdraw-adapter-interface.md` 仅追加第 12 节并同步相关描述。

## 2. 公共接口与实现情况

### 2.1 统一结果与模型

- `AdapterResult[T]`：包含 `success`、`data`、`error`、`metadata`，通过 `AdapterResult.ok(...)` / `AdapterResult.fail(...)` 构造，保证成功时 `data` 非空且 `error is None`，失败时 `data is None` 且 `error` 非空。
- `ErrorCode` 稳定错误码共 10 个：`ADAPTER_ERROR`、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`FILE_OPERATION`、`WORKSPACE_VIOLATION`、`UNSUPPORTED_FORMAT`、`SELECTION_EMPTY`、`DOCUMENT_TARGET`、`CAPABILITY_NOT_SUPPORTED`、`USER_INTERACTION_REQUIRED`。
- 内部异常层（`AdapterError` 及各子类）只在 Adapter 内部抛出与传播；公共方法统一捕获并转换为 `AdapterResult.fail(AdapterErrorInfo, metadata)`。公开错误消息不包含平台原始 stderr 文本，原始错误只用于内部分类。
- `OperationMetadata` 记录 `operation`、`duration_ms`、`target_path`、`warnings`。
- `DocumentHandle(token, path, display_name)`：`token` 为 Adapter 生成 `uuid4().hex`，非 `document 1` 等平台索引；`path` 为规范化绝对路径；冻结不可变。
- `SelectionInfo`：五项属性（`smiles`、`molecular_formula`、`molecular_weight`、`exact_mass`、`elemental_analysis`），保留空字符串原始值而非转为 `None`。
- `ExportedFile`：`path`、`format`、`size_bytes`、`sha256`、`validated`、`validation_summary`。
- `CleanOutcome`：`scope`、`document_path`、`command_accepted`、`layout_changed`；成功执行 clean 只表示命令被接受（`command_accepted=True`），`layout_changed` 保持 `None`，不承诺布局变化。
- `AvailabilityInfo`：`available`、`installed`、`running`、`responsive`、`version`、`capabilities`、`reason`。
- `Format`：`cdxml`、`mol`、`sdf`、`pdf`；`Capability` 10 项，仅包含已验证能力。

### 2.2 各公共方法实现摘要

| 方法 | 实现要点 |
| --- | --- |
| `check_availability()` | 本地检查应用目录与 `Info.plist` 版本（`22.0.0.22`）；用 `pgrep -f` 判断进程是否运行；仅当已运行时发送 `get version` 轻量只读探测（默认 5s 超时）。未安装返回 `available=False, reason=not_installed`；未运行返回 `available=False, reason=not_running`，不发送 AppleScript、不自动冷启动。返回固定的 10 项能力清单。 |
| `open_document(path)` | `WorkspacePolicy.resolve_for_open` 规范化并校验位于 workspace 内、文件存在；仅允许 `.cdxml`；确认 ChemDraw 可用；打开前查询现有文档，拒绝同路径已打开（`already_open`）与同名冲突（`name_conflict`），不接管用户已打开文档；`activate` 后通过 argv 传递路径打开；对比打开前后文档列表，要求恰好新增 1 个文档、路径匹配、显示名唯一；生成 `uuid4().hex` token 登记 `_managed` 并返回句柄。 |
| `save_document(document, output_path, format, overwrite=False)` | 校验句柄已登记且身份一致；`coerce_format` 与扩展名校验；`WorkspacePolicy.resolve_for_write` 确保输出位于 `intermediate`/`output`、不覆盖 `input`、不等于源文件、默认 `overwrite=False` 拒绝已存在文件（`output_exists`）、拒绝 `../` 与符号链接逃逸；操作前重新验证受管文档；通过 argv 传递文档名、目标路径、UTI 执行 `save ... in POSIX file ... as ...`；对导出文件做格式特征校验并计算大小与 SHA-256；保存导出后不改变 `DocumentHandle` 原始身份（仍绑定源副本路径）。 |
| `read_selection(document)` | 校验句柄与文档身份；逐项调用 5 个只读属性脚本，stdout 仅去除行尾换行，保留原始字符串。仅当 3 个文本均为 `""` 且 2 个数值均为 `0.0` 时判定无选区并返回 `SELECTION_EMPTY`（`reason=all_properties_empty_default`），否则成功返回并针对空属性追加 `empty_property:<field>` 警告。任一底层读取失败则整体失败。 |
| `select_all(document)` | 校验句柄与文档身份；`activate`、将目标文档窗口置前、等待 0.3s 并校验 `name of document 1` 与目标一致（否则 `frontmost_mismatch`）；执行 `do command "selectAll"`。 |
| `clean_document(document)` | 校验句柄与文档身份；置前并校验前台文档；执行 `clean d`；执行后再次校验受管文档仍可唯一确认；返回 `CleanOutcome(scope="document", command_accepted=True, layout_changed=None)`。 |
| `clean_selection(document)` | 始终附带警告 `clean_selection_verified_for_select_all_only`；校验句柄与文档身份；置前并校验前台文档；先按统一无选区判定读取 selection 并要求非空，执行前再次确认前台文档名一致；执行 `clean (selection of d)`；执行后校验受管文档；返回 `CleanOutcome(scope="selection", command_accepted=True, layout_changed=None)`。 |
| `close_document(document)` | 仅允许关闭本 Adapter 登记句柄；操作前读文档 `modified`：`None` 则返回 `USER_INTERACTION_REQUIRED`（`modified_state_unknown`）；`True` 时警告 `discarded_unsaved_changes`；始终显式 `close d saving no`（不保存策略）；关闭超时或异常超时转为 `USER_INTERACTION_REQUIRED`（`close_timeout_possible_dialog`）；关闭后重新查询文档列表，目标仍存在则返回 `USER_INTERACTION_REQUIRED`（`document_still_open_after_close`）；成功确认文档消失后从 `_managed` 移除句柄。不提供退出应用或批量关闭用户文档能力。 |

### 2.3 文件安全策略（`WorkspacePolicy`）

- `workspace/input` 只读；`workspace/intermediate` 与 `workspace/output` 可写。
- 所有路径先 `expanduser().resolve()`，再基于 `Path.is_relative_to` 判定边界；`../` 与符号链接逃逸在解析后被拒绝。
- 打开路径必须位于 workspace 内且为存在的普通文件。
- 写入路径必须在 `intermediate` 或 `output`；写入 `input` 一律返回 `WORKSPACE_VIOLATION`（即使 `overwrite=True`）。
- 输出路径等于源文档路径一律拒绝（`source_overwrite_forbidden`）。
- 默认 `overwrite=False` 拒绝已存在文件（`FILE_OPERATION` / `output_exists`）；目录、缺失父目录分别拒绝（`output_is_directory`、`parent_not_found`）。

## 3. macOS Adapter 实现方式

- 通过 `subprocess.run(["osascript", "-e", script, "--", *args], capture_output=True, text=True, timeout=...)` 调用，捕获 `stdout`、`stderr`、`returncode`，默认超时 30s，探测超时 5s。
- 所有动态文档名、输出路径、UTI 均通过 `on run argv` 参数传入，不拼接进 AppleScript 源码，避免特殊字符导致命令注入。
- 使用已验证 Bundle ID：`com.perkinelmer.ChemDraw.22`；已验证 UTI 映射：
  - `cdxml` → `com.perkinelmer.cdxml`
  - `mol` → `com.mdli.molfile`
  - `sdf` → `com.mdli.sketchfile`
  - `pdf` → `com.adobe.pdf`
- 关键实测细节：`open` 需将 `(POSIX file targetPath) as alias` 先绑定为变量再打开；`save d in POSIX file targetPath as targetType`（另存）后文档 `modified` 会变为 `true`，因此关闭 modified 文档使用显式 `saving no` 并以警告记录丢弃未保存修改。
- 文档查询脚本输出 `id | name | path | modified`，解析为内部 `_DocumentRecord`；`modified` 支持 `true/false/yes/no/1/0`，无法解析时记为 `None`。
- 错误分类：权限/自动化提示（`-1743` 等）→ `USER_INTERACTION_REQUIRED`；超时（`-1712`/timed out）→ `OPERATION_TIMEOUT`；应用未运行（`-600`）→ `APPLICATION_UNAVAILABLE`；目标缺失（`-1728`/Can't get/Invalid index）→ 按场景映射 `DOCUMENT_TARGET` 或 `FILE_OPERATION`；其余 → `ADAPTER_ERROR`，公开消息不暴露 stderr 原文。
- 前台操作统一执行：`activate` → 将目标窗口置前 → 等待 0.3s → `name of document 1` 校验；不一致返回 `DOCUMENT_TARGET` / `frontmost_mismatch`。
- 导出基础校验（内部 `_validate_export`）：CDXML 要求 XML 声明、XML 可解析且根节点为 `CDXML`；MOL 要求 `V2000`/`V3000`、`M  END` 且行数 ≥ 5；SDF 要求版本标记、`M  END` 且至少 1 个 `$$$$`；PDF 要求 `%PDF-` 文件头且包含 `%%EOF`。

## 4. 真实执行结果（macOS / ChemDraw 22.0.0.22）

测试环境：macOS 26.6.2 arm64，ChemDraw 22.0.0.app，Bundle ID `com.perkinelmer.ChemDraw.22`，实测版本 `22.0.0.22`。所有集成测试只使用 `workspace/intermediate/` 下的测试副本，未操作用户原有文档；测试结束后已关闭全部受管测试文档。

成功运行（集成测试 run_id：`1797426240_371f96` 与 `1797426246_18a028`）关键结果：

| 方法 | 真实结果 |
| --- | --- |
| `check_availability` | `success=True`，`available=True`、`installed=True`、`running=True`、`responsive=True`、`version=22.0.0.22`，能力清单 10 项包含 `open_document`、`export.cdxml/mol/sdf/pdf`、`selection.read`、`selection.select_all`、`clean.document`、`clean.selection`、`document.close`；耗时约 50.5ms，仅轻量只读探测。 |
| `open_document` | 打开测试副本 `workspace/intermediate/adapter_it_1797426246_18a028.cdxml` 成功（约 1067.6ms），返回 `DocumentHandle`，路径为规范化副本路径、显示名与文件名一致、token 唯一；再次打开同一路径失败：`DOCUMENT_TARGET` / `reason=already_open`，未返回新句柄。 |
| `read_selection`（无选区） | `success=False`，`SELECTION_EMPTY` / `SelectionEmptyError`，`reason=all_properties_empty_default`。 |
| `select_all` | 成功（约 923.3ms），无错误。 |
| `read_selection`（全选后） | 成功（约 648.6ms）。SMILES 为 5 组分原始字符串（含立体化学标记 `/C=C(Cl)/Cl`、`@/@@`）；Molecular Formula=`C110H95Cl10N5O15`；Molecular Weight=`2081.49`；Exact Mass=`2075.37099439`；Elemental Analysis=`C, 63.47; H, 4.60; Cl, 17.03; N, 3.36; O, 11.53`。 |
| `save_document` 导出 MOL | 成功，输出 `workspace/output/adapter_it_1797426246_18a028_export.mol`，13,915 字节，SHA-256 `f93d7c5b3fc4aebfc70d7b02f74af7c3788892fa9e0e1930ba393f5cbe3c59bc`，`validated=True`（V2000 + `M  END`）。同输出未开启 `overwrite` 再次保存失败：`FILE_OPERATION` / `reason=output_exists`，原 MOL 哈希未变。 |
| `save_document` 导出 clean 前 CDXML | 成功，输出 `..._before.cdxml`，33,404 字节，SHA-256 `f9b8dbc045f59953e197fdf024ab6f9282ddcd418550e0c205e9472318a36056`，`validated=True`，XML 可解析。 |
| `clean_document` | 成功（约 1122.9ms），返回 `CleanOutcome(scope='document', command_accepted=True, layout_changed=None)`，`document_path` 指向测试副本。 |
| `save_document` 导出 clean 后 CDXML | 成功，输出 `..._clean.cdxml`，33,437 字节，SHA-256 `ad4c5b1c2a2de8d0d7ec54b96745139974da61b52e476fd6ebe7eeda8ef3b7bc`，`validated=True`。独立 XML 布局比较：atoms 140→140、bonds 150→150、位置变化 >1e-4 的原子 140/140，证明布局确实发生变化（Adapter 自身仍不将 `layout_changed` 标为 True）。 |
| `clean_selection`（无选区） | 失败：`SELECTION_EMPTY` / `SelectionEmptyError`，细节 `reason=all_properties_empty_default`；警告包含 `clean_selection_verified_for_select_all_only`。 |
| `clean_selection`（全选后） | 成功，返回 `CleanOutcome(scope='selection', command_accepted=True, layout_changed=None)`；警告包含 `clean_selection_verified_for_select_all_only`。导出 `workspace/output/adapter_it_1797426240_371f96_selection_clean.cdxml` 成功：33,447 字节，SHA-256 `aeebb3b234b7fc73e77d8e4b0235f6305c1f46edf9edd51612d9123a76ef709d`，`validated=True`。 |
| 原始输入未被覆盖 | 测试前后 `workspace/input/chemdraw_test_input.cdxml` 与测试副本 SHA-256 均保持 `57ed3478a547699c3398f41ac07b944419b568644ff928da0d406aaf6c616c44`（32,474 字节）。 |
| `close_document`（modified 文档） | 成功，`modified=True` 时带有警告 `discarded_unsaved_changes`；执行 `saving no` 后无交互弹窗。随后重新打开同一路径成功且获得不同 token，证明旧文档确实关闭；重新打开未修改文档后关闭成功且无 `discarded_unsaved_changes` 警告。 |

说明：SDF 与 PDF 的 UTI 映射和导出特征校验有单元测试覆盖，且此前 M2 实验已在 ChemDraw 中验证过对应输出；本次 M4-B 真实集成测试实际执行的文件导出为 MOL 与 CDXML，未再次执行 SDF/PDF 真实导出。

集成测试首次运行曾出现 2 项失败（打开后查询时序/旧状态导致未确认到新增文档或文档暂时不可见），当时未修改代码，重新运行 3 项全部通过；该现象提示 ChemDraw 自动化打开/查询存在时序敏感性，需在后续接入时加重试或更稳健的同步策略。

## 5. 单元测试结果

命令：

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
PYTHONPATH=. python3 -m unittest \
  tests.adapter.chemdraw.test_models \
  tests.adapter.chemdraw.test_workspace_security \
  tests.adapter.chemdraw.test_macos_adapter -v
```

结果：`Ran 30 tests in 0.014s`，`OK`（全部通过，不依赖 ChemDraw）。

- `test_models.py`（12 项）：格式与扩展名映射、格式参数校验、输出扩展名校验、`AdapterResult` 不变量、`DocumentHandle` token 与不可变性、`SelectionInfo` 保留空原始值、`CleanOutcome` 分离命令接受与布局变化、`AvailabilityInfo` 与能力集合、10 个稳定错误码、异常到 `AdapterErrorInfo` 映射、details/retryable 覆盖、`WorkspaceViolationError` 继承关系。
- `test_workspace_security.py`（11 项）：workspace 内打开/写入边界、workspace 外拒绝、`../` 与符号链接逃逸拒绝、缺失/目录/目录输出拒绝、默认不覆盖与 `overwrite=True` 允许、源路径等于输出拒绝、input 只读拒绝、父目录缺失拒绝。
- `test_macos_adapter.py`（7 项）：UTI 映射精确匹配、能力清单仅含已验证能力且不含 molecule/local_selection/cold_start/launch/rdkit、文档列表解析（含科学计数法 id、modified 解析、非法行忽略）、四种格式导出校验正反例、未安装时不调用 ChemDraw 的可用性检查、stderr 分类与不泄露原始平台错误、无 ChemDraw 时公共接口越界/非 CDXML/未登记句柄安全失败与 `clean_selection` 固定警告、公共方法签名不暴露平台参数。

## 6. 未实现或暂不支持的能力

- 未实现 MCP Server（按任务要求不在本阶段范围内）。
- 未实现 RDKit Adapter、MOE Adapter。
- 未提供 Windows/Linux 实现。
- 未实现自动冷启动 ChemDraw：应用未运行时 `check_availability` 返回 `available=False, reason=not_running`，其他操作返回 `APPLICATION_UNAVAILABLE`。
- 未实现局部 selection 的 clean、molecule clean、molecule 级导出等未经真实验证的细粒度能力；`clean_selection` 仅对已验证的全选场景声明支持，并固定附带 `clean_selection_verified_for_select_all_only` 警告。
- 不支持打开 CDXML 以外的格式（MOL/SDF/PDF 仅作为导出格式）。
- 未实现“接管用户已打开的同路径文档”；检测到同路径已打开直接拒绝。
- 未实现退出 ChemDraw 或批量关闭用户文档的能力。
- 未实现导出后布局变化的自动判定（`layout_changed` 始终保持 `None`，集成测试仅用独立 XML 比较验证样例布局确有变化）。

## 7. 当前架构限制与风险

1. **依赖前台与界面状态**：`selectAll`、`clean` 等命令依赖 ChemDraw 前台窗口，要求 `activate` + 窗口置前校验；系统权限弹窗、锁屏或窗口焦点变化可能导致 `USER_INTERACTION_REQUIRED` 或 `frontmost_mismatch`。
2. **时序敏感性**：首次集成运行出现打开后文档列表短暂为空/不稳定的情况；当前通过查询文档列表确认新增文档，尚无带退避的重试机制，真实批量或高负载场景下可能偶发 `document_target_mismatch` 或 `target_not_found`。
3. **仅验证 ChemDraw 22.0.0**：Bundle ID、应用路径、UTI、AppleScript 行为均针对 `/Applications/ChemDraw 22.0.0.app` 与版本 `22.0.0.22` 验证；其他版本可能需要调整映射与验证。
4. **文档身份基于显示名 + 路径**：AppleScript 不提供稳定跨操作文档对象引用；句柄使用 Adapter 自生成 token，运行时通过文档列表中的显示名唯一性与路径匹配来定位。若用户在同一 ChemDraw 中打开同名文档或手动重命名/另存，受管文档校验会失败并拒绝操作（保守失败，不会误改其他文档）。
5. **`modified` 语义受 ChemDraw 行为影响**：`save ... in ... as ...` 另存后文档 `modified=true`；`close_document` 采用显式 `saving no` 并警告丢弃未保存更改。此策略在当前版本实测无弹窗，但未来版本若改变 `save`/`close` 行为，可能触发 `USER_INTERACTION_REQUIRED`。
6. **单实例假设**：Adapter 实例内 `_managed` 注册表仅跟踪本实例打开的文档；同一进程创建多个 Adapter 实例或并发操作时缺少跨实例协调。
7. **导出后源副本保持不变**：`save_document` 只导出副本，不修改源副本；保存后句柄仍绑定原副本路径，符合已确认决策，但若调用方期望后续操作针对导出文件，需要重新打开。
8. **无跨平台实现**：公共接口已抽象，但 `macos` 外无实现；非 macOS 环境无法运行。

## 8. 后续建议

1. **MCP 接入**：当前 8 个公共方法、稳定错误码、统一 `AdapterResult`、句柄与路径安全策略已具备被 MCP Server 薄封装的条件；建议在 MCP 层只做参数校验、结果序列化与工具描述映射，不泄露平台细节，不新增未验证能力。
2. **增强时序稳健性**：为 `open_document` 后的文档列表确认增加短间隔重试上限；区分“打开失败”和“查询暂时不一致”，并在日志/元数据中记录重试次数。
3. **补充 SDF/PDF 真实集成覆盖**：在 M4-B 基础上将 SDF/PDF 导出纳入真实集成测试，保持只使用 workspace 测试副本。
4. **明确多实例/并发策略**：后续可引入进程级锁或显式单实例约束，避免多个 Adapter 实例同时操作 ChemDraw 前台窗口。
5. **版本适配层**：如需支持其他 ChemDraw 版本，建议将 Bundle ID、应用路径与 UTI 映射配置化，并通过 `check_availability` 启动时校验，而不是在公共接口暴露平台参数。
6. **人工交互场景演练**：在受控环境验证权限弹窗、`modified` 关闭弹窗等场景确实返回 `USER_INTERACTION_REQUIRED` 且不产生悬挂状态，再决定是否调整超时与重试策略。
