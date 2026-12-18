# ChemDraw Adapter 统一接口契约设计（M4-A）

> 本文档仅定义统一接口契约与架构方案，不包含完整 Adapter 实现，不创建 MCP Server，不引入新依赖，不修改既有实验脚本与报告。设计依据是 M1–M3 真实验证结果：
>
> - `docs/chemdraw-applescript-runtime-test.md`
> - `docs/chemdraw-file-io-test.md`
> - `docs/chemdraw-selection-test.md`
> - `docs/chemdraw-clean-test.md`

## 1. 设计目标

为 ChemDraw 定义跨平台的统一能力接口，并将 macOS 平台的自动化细节隔离在 macOS 适配器内部：

1. **统一能力语义**：上层 tools / workflows 面向“打开文档、导出格式、读取 selection、执行 selectAll、clean 文档/选区、关闭受管文档”等业务能力编程，不感知平台命令。
2. **平台隔离**：AppleScript、`osascript`、UTI、ChemDraw Bundle ID、窗口前置操作等只出现在 `adapters/chemdraw/macos/` 内部；公共接口只使用逻辑格式名（`cdxml` / `mol` / `sdf` / `pdf`）与统一结果对象。
3. **安全优先**：所有操作必须显式指定目标 `DocumentHandle`，不得默认操作“第一个 document”，不得关闭用户原有文档，不得覆盖输入文件，文件写入限制在项目 `workspace/` 内。
4. **如实表达失败**：不使用空字符串、`None` 或“伪成功”掩盖失败；区分无选区、属性为空、平台命令失败、超时、文件错误、格式不支持、能力不支持。
5. **基于已验证事实设计**：只把已验证的能力放进公共接口；未验证的局部 selection、molecule clean、冷启动、RDKit 语义比对不列为已支持能力。
6. **面向未来 MCP 稳定**：未来 MCP Server 只作为上层协议转换层，不要求修改 Adapter 核心接口。

本次只产出本设计文档，等待审查后再开始编码。

## 2. 整体架构图

```text
┌──────────────────────────────────────────────────────────────────────┐
│ 上层调用方（未来 tools / workflows / MCP Server）                    │
│  - 只依赖 ChemDrawAdapter、统一 Result、逻辑格式名、DocumentHandle     │
│  - 不出现 AppleScript / osascript / UTI / bundle id / 窗口命令         │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ 统一方法调用
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ adapters/chemdraw/base.py                                            │
│  - ChemDrawAdapter 抽象接口                                          │
│  - AdapterResult / AdapterErrorInfo / OperationMetadata              │
│  - DocumentHandle / AvailabilityInfo / SelectionInfo / ExportedFile  │
│  - Format（逻辑格式名）、错误码、异常类层级                            │
│  - 文件安全策略的公共约定与可复用纯 Python 校验                        │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ 继承/实现
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ adapters/chemdraw/macos/applescript_adapter.py                       │
│  （本次不实现，仅设计职责边界）                                       │
│  - 检查应用安装/运行/版本响应                                         │
│  - osascript 调用封装、超时与错误分类                                 │
│  - AppleScript 脚本生成与转义                                         │
│  - UTI 映射（cdxml/mol/sdf/pdf → 已验证的 macOS 类型标识符）          │
│  - 文档句柄注册表：路径/名称/运行时 id 校验                           │
│  - activate + 窗口置前 + 最前文档身份校验                             │
│  - 导出文件基础格式校验                                              │
│  - workspace 路径安全检查与防覆盖检查                                 │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ Apple Events（仅 macOS 内部）
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│ ChemDraw 22.0.0 (macOS)                                              │
│  - 已运行、已授权时才可用；遇到 TCC/Gatekeeper/激活提示立即停止并报错  │
└──────────────────────────────────────────────────────────────────────┘
```

### 2.1 依赖规则

- `base.py` 只使用 Python 标准库，不导入 macOS 实现，不包含 AppleScript 字符串、UTI、应用路径。
- `macos/applescript_adapter.py` 实现 `ChemDrawAdapter` 的全部公共方法；平台私有细节不得出现在返回值的数据字段、错误码或公共异常消息中。
- 上层 tools / workflows 不得直接调用 AppleScript，也不得直接引用 macOS 模块内部常量。
- 不提前创建 Windows / Linux 空适配器目录或空实现。

## 3. 接口清单及参数说明

### 3.1 公共类与枚举（`base.py` 契约草图）

以下为设计契约示意，不是本次要提交的实现代码：

```python
Format = Literal["cdxml", "mol", "sdf", "pdf"]
Capability = Literal[
    "open_document",
    "export.cdxml",
    "export.mol",
    "export.sdf",
    "export.pdf",
    "selection.read",
    "selection.select_all",
    "clean.document",
    "clean.selection",
    "document.close",
]
```

只把 M1–M3 已验证的导出格式列入逻辑格式集合；其他格式（SVG、CDX、RXN、SMILES 等）未验证，不进入公共 `Format` 契约。

### 3.2 `ChemDrawAdapter` 公共方法

| 方法 | 参数 | 说明 |
| --- | --- | --- |
| `check_availability()` | 无 | 轻量级只读检查 ChemDraw 是否安装、运行且可响应；返回已安装/运行/只读通信状态与能力清单。不做 clean 等修改操作，不自动冷启动；诊断型方法，正常“未运行”返回 `success=True` 且 `available=False`。 |
| `open_document(path)` | `path: Path` 必填 | 在 workspace 内打开一份 CDXML 文件副本/输入，返回 `DocumentHandle`。当前仅支持 CDXML；未验证的打开格式返回 `UnsupportedFormatError`。 |
| `save_document(document, output_path, format, *, overwrite=False)` | `document: DocumentHandle` 必填；`output_path: Path` 必填；`format: Format` 必填；`overwrite: bool` 默认 `False` | 将目标文档当前内存状态导出为指定逻辑格式的新文件。不改变传入 handle 的源文档身份，不接受 UTI/MIME 参数。 |
| `read_selection(document)` | `document: DocumentHandle` 必填 | 读取目标文档当前 selection 的结构属性（SMILES、分子式、分子量、精确质量、元素分析）。无选区时返回 `SELECTION_EMPTY`，不返回空数据伪成功。 |
| `select_all(document)` | `document: DocumentHandle` 必填 | 对目标文档执行全选（已验证的唯一创建 selection 方式）。执行前必须把目标文档窗口置前并校验最前文档身份。 |
| `clean_document(document)` | `document: DocumentHandle` 必填 | 对目标文档执行二维布局整理（Clean Up Structure）。仅修改 ChemDraw 内存中的文档状态，不自动保存。 |
| `clean_selection(document)` | `document: DocumentHandle` 必填 | 对目标文档当前非空 selection 执行二维布局整理。当前仅验证了 `select_all` 形成全选后的场景；局部 selection 未验证。 |
| `close_document(document)` | `document: DocumentHandle` 必填 | 仅关闭由当前 Adapter 打开并登记的文档句柄；关闭前查询 `modified`，始终采用显式不保存策略（`saving no`），若 modified 为 true 在 metadata 记录 `discarded_unsaved_changes` 并校验关闭后文档消失；若出现超时/交互提示迹象则返回 `USER_INTERACTION_REQUIRED`，不擅自继续或重试。绝不关闭未登记的用户原有文档。 |

方法签名示意：

```python
class ChemDrawAdapter(ABC):
    @abstractmethod
    def check_availability(self) -> AdapterResult[AvailabilityInfo]: ...

    @abstractmethod
    def open_document(self, path: Path) -> AdapterResult[DocumentHandle]: ...

    @abstractmethod
    def save_document(
        self,
        document: DocumentHandle,
        output_path: Path,
        format: Format,
        *,
        overwrite: bool = False,
    ) -> AdapterResult[ExportedFile]: ...

    @abstractmethod
    def read_selection(self, document: DocumentHandle) -> AdapterResult[SelectionInfo]: ...

    @abstractmethod
    def select_all(self, document: DocumentHandle) -> AdapterResult[None]: ...

    @abstractmethod
    def clean_document(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]: ...

    @abstractmethod
    def clean_selection(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]: ...

    @abstractmethod
    def close_document(self, document: DocumentHandle) -> AdapterResult[None]: ...
```

### 3.3 暂时不提供的公共方法

以下能力未验证，**不进入公共接口**，也不在文档中暗示支持：

- 选择单个分子、局部范围选择、按坐标/框选；`select_next_structure` 等运行时命令未验证；
- `clean_molecule` / 对 molecule 对象执行 clean；
- 写入、构造或持久化 selection；
- 读取 selection 的 `bounds`、`contents`、`picture`、`characters`；
- 打开 MOL/SDF/PDF 等其他格式（仅验证过打开 CDXML，且未验证 `open ... as`）；
- 任何批量打开/批量清理的复合 API（由上层循环调用基础方法，不在 Adapter 内隐式批处理）。

## 4. 统一结果对象与各方法返回结构

### 4.1 通用结果包装

所有公共方法返回统一 `AdapterResult[T]`：

```python
@dataclass(frozen=True)
class AdapterErrorInfo:
    code: ErrorCode                    # 稳定错误码，见第 5 节
    category: str                      # 对应异常类名，如 "SelectionEmptyError"
    message: str                       # 面向调用方的可读说明，不含平台脚本源码
    retryable: bool                    # 是否可安全重试（仅参考，不代表无条件重试）
    details: Mapping[str, object] = field(default_factory=dict)

@dataclass(frozen=True)
class OperationMetadata:
    operation: str                     # 如 "open_document" / "save_document"
    duration_ms: float
    target_path: str | None = None     # 目标文档或输出文件路径（若适用）
    warnings: tuple[str, ...] = ()     # 如 "partial selection not verified" 一类非致命提示

@dataclass(frozen=True)
class AdapterResult(Generic[T]):
    success: bool
    data: T | None
    error: AdapterErrorInfo | None
    metadata: OperationMetadata
```

结果不变量：

- `success=True` 时 `error` 必须为 `None`；`data` 仅在无返回值的 void 操作（`select_all`、`close_document`）上允许为 `None`。
- `success=False` 时 `error` 必须非 `None`，`data` 必须为 `None`；不把部分数据伪装成成功。
- `metadata` 无论成功失败都返回（失败也记录耗时、目标路径与警告）。
- AppleScript 源码、`osascript` 原始 stderr、UTI 字符串等平台诊断信息保留在 macOS 实现内部日志/`details` 的抽象描述中，不进入公共数据结构字段；公共 `error.message` 使用逻辑格式名与业务语言。
- 结果对象为纯数据类，后续 MCP Server 可直接序列化映射，无需修改 Adapter 核心接口。

### 4.2 数据对象

```python
@dataclass(frozen=True)
class AvailabilityInfo:
    available: bool                     # 对当前已验证能力而言是否可用
    installed: bool                     # 应用是否存在
    running: bool                       # 进程是否已运行
    responsive: bool                    # 版本探测是否有响应
    version: str | None                 # 如 "22.0.0.22"；无法探测时为 None
    capabilities: frozenset[Capability]
    reason: str | None = None           # 不可用原因，如 "not_running" / "probe_timeout"

@dataclass(frozen=True)
class DocumentHandle:
    token: str                          # Adapter 内部签发的不透明句柄，不是 document index/id
    path: Path                          # 打开时校验过的规范化绝对路径（源文件）
    display_name: str                   # 文档显示名，仅用于展示/诊断

@dataclass(frozen=True)
class SelectionInfo:
    smiles: str                         # ChemDraw 返回的原始字符串，不做规范化/改写
    molecular_formula: str
    molecular_weight: float
    exact_mass: float
    elemental_analysis: str

@dataclass(frozen=True)
class ExportedFile:
    path: Path
    format: Format
    size_bytes: int
    sha256: str
    validated: bool
    validation_summary: Mapping[str, object]   # 基础格式特征检查结果

@dataclass(frozen=True)
class CleanOutcome:
    scope: Literal["document", "selection"]
    document_path: str
    command_accepted: bool          # True = ChemDraw 接受 clean 命令且执行后目标文档仍可定位
    layout_changed: bool | None = None
    # layout_changed=None 表示 Adapter 未比较布局（不声称布局发生变化）；
    # 调用方如需判断布局变化，应在 clean 前后分别导出并自行比较。
    # clean 仅是二维绘图布局整理，不包含三维构象优化/能量最小化语义。
```

关于 `SelectionInfo` 的字段约定（对应“区分没有选中对象 / 读取成功但属性为空”）：

- **没有选中对象**：方法整体失败，`success=False`，`error.code="SELECTION_EMPTY"`，`data=None`；
- **有选中对象且读取成功，但某个属性为空**：`success=True`，`data.smiles=""` 等保留 ChemDraw 原始空字符串/`0.0`，并通过 `metadata.warnings` 标明该字段为空（如 `"empty_property:smiles"`）；空属性不是失败，也不会被改写成 `None`；
- **底层读取失败**：方法整体失败，`success=False`，`error.code` 为 `OPERATION_TIMEOUT` / `ADAPTER_ERROR` / `USER_INTERACTION_REQUIRED` 等，`data=None`，与空属性严格区分；
- `None` 在 `SelectionInfo` 字段中不使用，字段只在成功时存在；
- macOS 实现中“无选区”的判定依据已验证行为：无选区时五个属性调用均返回 `rc=0`，三个文本属性为空字符串、两个数值属性为 `0.0`；全部呈现该空默认形态时判定 `SELECTION_EMPTY`。选中非化学对象（如文本图元）的返回行为未验证，后续若需要支持应补充实验，不在本次契约中推断。

### 4.3 各方法返回结构

| 方法 | 成功时 `data` | 主要失败场景与 `error.code` | 备注 |
| --- | --- | --- | --- |
| `check_availability()` | `AvailabilityInfo` | `success=False` 仅用于检查过程自身异常：`ADAPTER_ERROR`（正常“未安装/未运行/无响应”返回 `success=True` 且 `data.available=False`、`reason` 说明） | 不自动声称冷启动可用；当前设计为应用未运行即 `available=False`，不擅自拉起触发系统提示 |
| `open_document(path)` | `DocumentHandle` | `APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`FILE_OPERATION`（不存在/不是文件/读取失败）、`WORKSPACE_VIOLATION`（不在 workspace 内）、`UNSUPPORTED_FORMAT`（非 `.cdxml`）、`DOCUMENT_TARGET`（打开后无法唯一确认匹配路径的新文档）、`USER_INTERACTION_REQUIRED` | 不提供“打开任意第一个文档”回退；不改变源文件 |
| `save_document(document, output_path, format, overwrite=False)` | `ExportedFile` | `DOCUMENT_TARGET`（handle 失效/路径不匹配）、`UNSUPPORTED_FORMAT`（format 非法/扩展名不匹配）、`WORKSPACE_VIOLATION`（输出越界或指向 input/source）、`FILE_OPERATION`（目标已存在且 `overwrite=False`、写入失败、导出后基础校验失败）、`OPERATION_TIMEOUT`、`APPLICATION_UNAVAILABLE`、`USER_INTERACTION_REQUIRED` | 逻辑格式由调用方传入；UTI 仅在 macOS 内部映射；导出成功后 handle 仍绑定源文档路径（保存是导出快照，不重绑 handle） |
| `read_selection(document)` | `SelectionInfo` | `SELECTION_EMPTY`、`DOCUMENT_TARGET`、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`ADAPTER_ERROR`、`USER_INTERACTION_REQUIRED` | 任一属性底层调用失败则整体失败，不返回半成品；有选区但字段空则成功并保留空值 |
| `select_all(document)` | `None` | `DOCUMENT_TARGET`（handle 失效或置前后最前文档身份校验失败）、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`USER_INTERACTION_REQUIRED` | 执行前激活应用、置前目标测试文档窗口并校验最前文档名/路径；校验不通过不执行选择 |
| `clean_document(document)` | `CleanOutcome(scope="document", command_accepted=True, layout_changed=None)` | `DOCUMENT_TARGET`、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`USER_INTERACTION_REQUIRED`、`ADAPTER_ERROR` | `success=True` 只表示命令被接受且文档仍可定位；`layout_changed` 默认 `None`（不声称布局变化），不自动保存 |
| `clean_selection(document)` | `CleanOutcome(scope="selection", command_accepted=True, layout_changed=None)` | `SELECTION_EMPTY`（执行前检测无选区）、`DOCUMENT_TARGET`、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`USER_INTERACTION_REQUIRED`、`ADAPTER_ERROR` | 仅验证 `select_all` 全选场景；metadata 固定带 `clean_selection_verified_for_select_all_only` 警告，不承诺局部 selection 行为 |
| `close_document(document)` | `None` | `DOCUMENT_TARGET`、`USER_INTERACTION_REQUIRED`（关闭过程超时/疑似弹窗/关闭后文档仍在）、`OPERATION_TIMEOUT`、`APPLICATION_UNAVAILABLE` | 仅关闭受管测试文档；查询 `modified` 并显式 `saving no`，modified=true 时 metadata 带 `discarded_unsaved_changes` 警告；绝不关闭未登记文档、不提供退出/批量关闭 |

## 5. 异常分类

### 5.1 异常层级与错误码

```text
AdapterError (code=ADAPTER_ERROR)
├── ApplicationUnavailableError     (APPLICATION_UNAVAILABLE)
├── OperationTimeoutError           (OPERATION_TIMEOUT)
├── FileOperationError              (FILE_OPERATION)
│   └── WorkspaceViolationError     (WORKSPACE_VIOLATION)
├── UnsupportedFormatError          (UNSUPPORTED_FORMAT)
├── SelectionEmptyError             (SELECTION_EMPTY)
├── DocumentTargetError             (DOCUMENT_TARGET)
├── CapabilityNotSupportedError     (CAPABILITY_NOT_SUPPORTED)
└── UserInteractionRequiredError    (USER_INTERACTION_REQUIRED)
```

### 5.2 为什么区分这些异常

异常类与错误码是 Adapter 内部及测试中使用的强类型错误模型；公共方法在边界处捕获并转换为 `AdapterResult.error`，不向工具调用方泄漏平台异常细节。区分的依据是**调用方需要采取不同的处理动作**：

| 异常类 / 错误码 | 触发场景（基于已验证实验现象） | 调用方应如何处理 | 默认 `retryable` |
| --- | --- | --- | --- |
| `AdapterError` / `ADAPTER_ERROR` | 未归类的底层执行异常、AppleScript 执行失败但非超时/权限类、结果解析异常 | 记录诊断信息并报告；不要用空值继续业务 | `False` |
| `ApplicationUnavailableError` / `APPLICATION_UNAVAILABLE` | 应用不存在、未运行、版本探测失败、冷启动未验证导致不可用 | 提示启动/检查 ChemDraw；当前不自动声明冷启动支持 | `True`（应用恢复后） |
| `OperationTimeoutError` / `OPERATION_TIMEOUT` | `osascript` 超时（如错误 `-1712`）、等待操作响应超时；实验中曾出现 `open` 超时后调用激活才处理排队的文档 | 不得对修改类操作盲目重试；先重新查询当前文档列表/状态，确认真实副作用后再决定 | `False`（默认；需重新检查状态） |
| `FileOperationError` / `FILE_OPERATION` | 输入不存在/不可读、输出目录不存在、目标已存在且未允许覆盖、导出写入失败、导出后基础格式校验失败 | 修正路径/权限/输出名；如需覆盖由调用方显式决定 | 条件性 |
| `WorkspaceViolationError` / `WORKSPACE_VIOLATION` | 路径解析（含符号链接/`..`）后越出 workspace 可写目录；输出指向 input；试图覆盖源文档 | 拒绝执行并修改请求路径；不得绕过策略 | `False` |
| `UnsupportedFormatError` / `UNSUPPORTED_FORMAT` | 导出格式不在 `cdxml/mol/sdf/pdf`，或输出扩展名与逻辑格式不匹配；打开非 CDXML 文件 | 改用已验证格式；不要猜测其他 UTI/MIME | `False` |
| `SelectionEmptyError` / `SELECTION_EMPTY` | 无选中对象时读取 selection，或对空 selection 执行 clean | 先调用 `select_all`（或在人工操作场景提示用户）；不要把空选区当空结构 | `False` |
| `DocumentTargetError` / `DOCUMENT_TARGET` | 打开后无法唯一匹配实际打开的文档路径；handle 非本 Adapter 管理/已关闭/身份不匹配；操作前最前文档身份校验失败 | 停止操作并检查目标文档，禁止回退到 `document 1` 或同名的用户文档 | `False` |
| `CapabilityNotSupportedError` / `CAPABILITY_NOT_SUPPORTED` | 当前平台适配器未实现该能力（面向未来 Windows/Linux 实现），或调用未纳入已验证范围的能力 | 根据 `AvailabilityInfo.capabilities` 降级或提示不支持；绝不伪造成功 | `False` |
| `UserInteractionRequiredError` / `USER_INTERACTION_REQUIRED` | 检测到 TCC/辅助功能/自动化授权、Gatekeeper、激活或系统确认提示等需要人工处理的信号 | 立即停止并报告人工处理；不得绕过、不得修改系统安全设置 | `False` |

补充说明：

- 超时不一定意味着没有副作用：M3 实验观察到 ChemDraw 未激活时 `open` 事件可能超时排队，激活后多个文档才一起出现。因此 `OperationTimeoutError` 默认不自动重试，尤其是 `open_document`、`clean_*`、`save_document` 这类可能已产生副作用的操作。
- `AdapterError` 与具体子类区分，是为了让调用方既能统一捕获基类，又能针对“可恢复的不可用/超时/文件/格式/选区/目标/权限”分支处理；不把所有问题压成 generic failure。
- `CapabilityNotSupportedError` 与 `UnsupportedFormatError` 分开：前者表示平台能力集合缺失（可能在另一平台可用），后者表示格式契约本身不在当前支持列表或打开/导出格式组合不支持。

## 6. 文件安全策略

### 6.1 文档身份与句柄

1. **禁止默认操作第一个 document**：所有读取/修改方法签名都要求 `DocumentHandle`，不存在隐式“当前文档”或 `document 1` 回退。
2. **打开后核验**：`open_document` 先记录操作前文档列表，再执行打开，随后查询文档列表，要求**恰好新增一个**规范化路径等于请求路径的文档，才签发 `DocumentHandle`；无法确认时返回 `DocumentTargetError`，不把任何已有文档当作新文档使用。
3. **操作前复核句柄**：每次操作前校验 handle 属于当前 Adapter 实例的受管文档注册表、文档仍存在、其显示名/路径与注册信息一致；不匹配则 `DocumentTargetError`，不尝试按名称模糊匹配其他文档。
4. **窗口前置与最前文档校验**：`select_all` 等待执行最前文档选择命令，`clean_selection` 依赖目标文档的 selection。macOS 实现必须：
   - 先激活应用；
   - 将目标测试文档的窗口通过标准 `window` 的 `index` 置为 1；
   - 等待窗口顺序刷新并校验最前文档名称/路径与 handle 一致；
   - 校验失败立即返回 `DocumentTargetError`，不调用 `selectAll`/clean/读取命令。
   这是 M3 中实际踩过的坑：未激活应用时打开可能超时，且新开文档不一定是 `document 1`；校验失败必须终止，绝不能猜测。
5. **不得关闭用户原有文档**：`close_document` 只接受本 Adapter 登记的句柄，只按句柄解析出的文档身份关闭且始终使用显式 `saving no` 策略；关闭前查询 `modified`，如存在未保存修改，metadata 必须标明 `discarded_unsaved_changes`，并验证关闭后该文档已消失；如关闭过程超时或出现疑似交互弹窗/关闭后文档仍在，返回 `UserInteractionRequiredError`/`USER_INTERACTION_REQUIRED`，不得继续或重试。不提供 `close_all`，不提供 `quit`，不得关闭未登记的 `Untitled Document-1` 或其他用户文档。实验/测试清理时必须在打开前后比对文档列表确认。
6. **不接管已有文档**：`open_document` 在打开前检查文档列表；若目标规范化路径对应的文档已经打开，直接返回 `DocumentTargetError`（`already_open`），不调用打开命令、不接管已有文档执行选择/clean。若打开后无法唯一确认新增文档且路径匹配，或结果出现歧义，同样返回 `DocumentTargetError`，不猜测操作其他文档。

### 6.2 路径与写入范围

以 Adapter 初始化时配置的 `workspace_root`（默认项目 `workspace/`）为准：

| 区域 | 权限 | 说明 |
| --- | --- | --- |
| `workspace/input/` | 只读 | 用户输入/测试输入；禁止写入、禁止覆盖 |
| `workspace/intermediate/` | 可写（默认） | 测试副本/中间文件 |
| `workspace/output/` | 可写（默认） | 导出结果 |
| workspace 之外 | 禁止 | 打开/写入均拒绝，返回 `WorkspaceViolationError` 或 `FileOperationError` |

具体规则：

1. 所有输入/输出路径先经 `Path.resolve()` 规范化，防止 `..` 或符号链接逃逸；规范化后必须位于允许的根目录下。
2. 打开仅接受已存在且为普通文件的路径；路径在 workspace 之外拒绝，避免误开用户文档。
3. `save_document` 的目标必须位于可写区域（默认 `intermediate/` 或 `output/`）；`overwrite=False` 时目标已存在直接 `FileOperationError`（`OUTPUT_ALREADY_EXISTS`），不覆盖任何已有输出。
4. **任何情况下不得覆盖目标文档的源文件路径或 `workspace/input/` 下任何文件**；即使 `overwrite=True` 也只允许覆盖已存在的派生输出文件（位于可写区域且不是任何已打开文档的源路径），指向源/输入一律 `WorkspaceViolationError`。
5. 输出扩展名必须与逻辑格式匹配：`cdxml→.cdxml`、`mol→.mol`、`sdf→.sdf`、`pdf→.pdf`；不匹配返回 `UnsupportedFormatError`。
6. 导出完成后 Adapter 在返回成功前做基础校验（存在、非空、扩展名、CDXML XML 可解析根元素；MOL/SDF 的 V2000/V3000 与结束标记/记录分隔；PDF 的 `%PDF-` 头与 EOF），校验失败返回 `FileOperationError`（`EXPORT_VALIDATION_FAILED`），不把失败文件报为成功。PDF 仅展示用途，不承诺结构可往返。
7. `clean_document` / `clean_selection` 只修改内存文档状态，不自动保存、不重命名；需要保留 clean 前后结果时，由调用方在 clean 前后分别以不同输出名调用 `save_document`，绝不覆盖输入或已有输出。
8. **保存不重绑句柄**：M3 实测 macOS 保存另存后，打开中的文档仍绑定原源文件路径；因此 `save_document` 是“导出当前状态的快照”，传入的 `DocumentHandle.path` 仍指向源副本，不自动变成输出路径。该契约避免调用方误以为后续 clean 会作用到输出文件或反之。
9. **遇到系统交互立即停止**：若出现 TCC/自动化授权、Gatekeeper、激活或系统确认提示的迹象，返回 `UserInteractionRequiredError`，不尝试绕过或修改系统设置。

## 7. 跨平台适配策略

### 7.1 属于 ChemDraw 通用能力的接口

以下接口语义跨平台一致，由 `base.py` 统一约束：

- 检查应用可用性并声明平台能力集合；
- 打开 workspace 内文档并返回受管句柄；
- 将当前文档状态导出为逻辑格式 `cdxml`、`mol`、`sdf`、`pdf`（具体支持子集由平台 capabilities 声明）；
- 读取当前 selection 的 5 项结构属性；
- `select_all` 建立全选；
- 对 document / 当前选区执行二维 `clean`；
- 仅关闭 Adapter 自己管理的文档句柄。

统一约束包括：`AdapterResult` 结构、错误码与异常层级、逻辑格式名、`DocumentHandle` 语义、workspace 安全策略、禁止默认第一个文档、禁止覆盖输入、不得关闭用户文档。

### 7.2 只属于 macOS 的实现细节

以下内容不得进入公共接口，只能存在于 `adapters/chemdraw/macos/`：

- AppleScript 脚本模板与字符串转义、`osascript` 子进程调用与超时；
- Bundle ID `com.perkinelmer.ChemDraw.22`、应用路径、`ChemDraw.sdef` 解析；
- 运行时 `do command "selectAll"` 的使用与命令状态查询；
- 应用激活、`window` 的 `index` 置前与 `document 1` 身份校验实现方式；
- UTI 映射：
  - `cdxml` → `com.perkinelmer.cdxml`
  - `mol` → `com.mdli.molfile`
  - `sdf` → `com.mdli.sketchfile`
  - `pdf` → `com.adobe.pdf`
- MIME 被拒绝（error -50）的规避细节、AppleScript 错误码解析与权限/Gatekeeper 模式识别；
- 打开文档列表解析（文档 id 文本可能为科学计数法等平台细节）。

### 7.3 未来 Windows / Linux 实现需要遵守的约束

1. 必须实现同一个 `ChemDrawAdapter` 接口并返回同样的 `AdapterResult`、数据对象和错误码，不得引入平台专属参数或返回平台命令对象。
2. `DocumentHandle.token` 仍是各平台内部登记的不透明句柄；调用方始终只用 handle 操作，不依赖平台窗口索引。
3. 文件安全规则保持一致：workspace 范围读写隔离、默认不覆盖、不写 input、不关闭用户原有文档、clean 等修改操作有明确目标。
4. **能力不完全一致时如实表达不支持**：
   - `check_availability().data.capabilities` 只列出该平台实际实现且验证过的能力；
   - 未实现的方法/格式返回 `success=False`，错误码 `CAPABILITY_NOT_SUPPORTED` 或 `UNSUPPORTED_FORMAT`，不返回伪成功、空数据或默认值；
   - 不得用“假装 clean 成功”或“返回空 SelectionInfo”来掩盖缺失能力；
   - 若平台能力后续经实验补齐，只需新增能力声明与内部实现，公共方法签名保持不变。
5. 遇到该平台的授权/安全弹窗同样映射为 `UserInteractionRequiredError`，不绕过。
6. 平台诊断细节仅保存在内部日志中，不填入公共数据字段。

### 7.4 面向 MCP 的稳定性

- MCP Server 未来只作为薄适配层：将 `ChemDrawAdapter` 方法映射为工具调用，将 `AdapterResult` 序列化为 MCP 响应；根据 `AvailabilityInfo.capabilities` 决定暴露哪些工具。
- Adapter 核心接口不包含 MCP 协议概念（如 tool name、SSE、session），因此未来接入 MCP 不需要修改 `base.py` 方法签名或数据对象。
- 本次不实现 MCP Server。

## 8. 已验证能力与未验证能力

### 8.1 已验证并纳入本契约的能力

| 能力 | 验证结论 | 所在实验报告 |
| --- | --- | --- |
| macOS AppleScript 通信与版本读取 | 已运行状态下可读取版本 `22.0.0.22` | M1 报告 |
| 打开 CDXML 测试副本并确认文档路径 | `open POSIX file` 成功，文档列表路径匹配 | M2 报告 |
| 导出 CDXML / MOL / SDF / PDF | 使用已验证 UTI 成功；MIME 被拒绝（-50）；基础校验通过 | M2 报告 |
| 无选区读取属性行为 | 5 个属性调用 rc=0；文本为空字符串、数值为 `0.0`；不回退整个文档 | M3-A 报告 |
| `selectAll` 创建 selection | 通过声明的 `do` 触发运行时命令 `selectAll`，rc=0 | M3-A 报告 |
| 读取 selection 五项属性 | SMILES、分子式、分子量、精确质量、元素分析均读取成功 | M3-A 报告 |
| 对 document 执行 clean | `clean d` rc=0，0.130 s，导出文件可解析 | M3-B 报告 |
| 对 selection 执行 clean | `clean (selection of d)` rc=0（selectAll 全选场景） | M3-B 报告 |
| clean 的二维布局效果与连接表保持 | 140/140 原子坐标变化、平均位移 34.498；原子/键/键级连接表一致 | M3-B 报告 |
| 关闭受管测试文档 | 仅关闭指定测试文档；用户 `Untitled Document-1` 保持打开 | M2/M3 报告 |
| 窗口前置与最前文档防护 | `activate` + 窗口 `index=1` 置前 + 校验后才执行选择 | M3 报告 |

### 8.2 未验证、不纳入公共已支持能力的内容

1. **冷启动**：ChemDraw 未运行时自动拉起、Gatekeeper/TCC/激活提示行为（M1/M3 均在应用已运行时验证）；因此当前 `check_availability` 设计为未运行即 `available=False`，不声明自动启动能力。
2. **打开其他格式 / `open ... as`**：仅验证 CDXML 自动识别打开；MOL/SDF/PDF 打开、显式指定类型均未验证。
3. **局部 selection**：单选某个分子、局部框选、按结构选择、`selectNextStructure` 等未验证；因此只提供 `select_all`，不提供局部选择方法。
4. **`clean_selection` 的任意选区语义**：仅验证了 `select_all` 全选后的 clean；局部 selection 下的效果与安全条件未验证，报告中明确限制。
5. **molecule 对象 clean / 省略 direct-parameter 调用 clean**：sdef 声明 `molecule` 响应 `clean`、参数可省略，但运行时未验证；不提供 `clean_molecule`，不承诺无参 clean 行为。
6. **selection 其他属性与写入**：`bounds`、`contents`、`picture`、`characters` 未测试；selection 写入/构造未测试。
7. **RDKit 语义级 SMILES 比对与 MOE 往返**：本机未安装 RDKit/MOE；clean 前后 SMILES 原始字符串存在 `/`→`\` 差异（偕二氯乙烯基），仅以 CDXML 连接表证明连接关系不变，未做外部 toolkit 规范化等价验证。
8. **其他导出格式**：SVG、CDX、RXN、SMILES 等 UTI 未验证，不纳入 `Format`。
9. **批量循环稳定性 / 错误恢复**：连续多文件打开/导出、超时后排队副作用清理、并发调用等未系统验证；本轮设计中保守按单次受控操作设计。
10. **授权等级限制**：ChemDraw 授权等级（Prime/Professional 等）对导出/clean 的限制未确认。
11. **选中非化学对象时的属性行为**：空选区判定依赖已验证的“空默认返回形态”，对非分子图元选区不推断。

## 9. 后续实现顺序

本次不写实现代码；审查通过后建议按以下顺序落地，每一步先有对应测试再进行下一步：

1. **`base.py` 契约层**
   - 定义 `Format`、`Capability`、`ErrorCode`、异常层级、`AdapterResult`、`OperationMetadata` 及所有数据对象；
   - 实现不依赖操作系统的纯 Python 路径/覆盖策略校验函数；
   - 用假 Adapter / 单元测试验证结果不变量与错误映射（无需启动 ChemDraw）。
2. **macOS 低层执行器与可用性检查**
   - 封装 `osascript` 执行、超时、错误分类、权限/交互提示识别；
   - 实现 `check_availability`（安装/运行/版本响应/能力清单），初始不自动拉起；
   - 测试覆盖：应用未运行、超时、正常响应。
3. **文档注册表与打开/关闭**
   - 实现打开前/后文档列表比对、路径规范化、handle 签发与操作前身份校验；
   - 实现 `open_document`、`close_document`，补充窗口置前与最前文档校验基础设施；
   - 在 `workspace/intermediate/` 副本上测试，确认用户原有文档不被操作。
4. **格式映射与导出**
   - macOS 内部维护逻辑格式 → 已验证 UTI 映射；
   - 实现 `save_document`：输出范围校验、防覆盖、防写 input/source、导出后基础格式校验、`ExportedFile` 摘要；
   - 测试四种格式及覆盖拒绝、越界路径拒绝。
5. **selection 与 clean**
   - 实现 `read_selection`（无选区检测、五属性读取、空属性保留与警告）；
   - 实现 `select_all`（激活 + 置前 + 身份校验）；
   - 实现 `clean_document`、`clean_selection`（执行前选区检测）；
   - 在测试层增加 clean 前后导出对比辅助（CDXML 连接表/坐标比较），作为测试工具而非公共 API。
6. **集成与回归**
   - 基于 `workspace/` 测试副本跑完整链路：可用性 → 打开 → 选择 → 属性 → clean → 导出 → 重新打开 → 关闭；
   - 验证错误码、超时、清理行为与“不关闭用户文档”回归测试；
   - 之后再评估 tools / MCP 封装任务，不反向修改 Adapter 核心接口。

## 10. 示例调用流程

以下为契约示意，实际实现类名/构造方式由编码阶段决定；调用方只持有 `ChemDrawAdapter` 抽象类型，不直接依赖 macOS 内部模块。

### 10.1 打开 → 导出 → 关闭（最小链路）

```python
adapter: ChemDrawAdapter = get_chemdraw_adapter()  # 未来由平台工厂/依赖注入提供

availability = adapter.check_availability()
if not availability.success or not availability.data.available:
    raise RuntimeError(
        f"ChemDraw 不可用: {availability.data.reason if availability.data else availability.error.message}"
    )

opened = adapter.open_document(WORKSPACE / "input" / "chemdraw_test_input.cdxml")
if not opened.success:
    # 根据 opened.error.code 分支处理：
    # WORKSPACE_VIOLATION / UNSUPPORTED_FORMAT / DOCUMENT_TARGET / OPERATION_TIMEOUT ...
    handle_document_error(opened.error)
    return

doc = opened.data

exported = adapter.save_document(
    doc,
    WORKSPACE / "output" / "chemdraw_test_output.cdxml",
    format="cdxml",
    overwrite=False,
)
if not exported.success:
    # FILE_OPERATION(OUTPUT_ALREADY_EXISTS / EXPORT_VALIDATION_FAILED) 等
    handle_save_error(exported.error)
else:
    print(exported.data.path, exported.data.size_bytes, exported.data.sha256)

closed = adapter.close_document(doc)
if not closed.success:
    handle_close_error(closed.error)
```

### 10.2 全选 → 读取属性 → clean → 导出前后快照

```python
# 0) 假设 doc 是通过 open_document 打开并校验过的测试副本句柄

# 1) 先读取一次：无选区应返回 SELECTION_EMPTY，而不是空 data
before_sel = adapter.read_selection(doc)
if not before_sel.success and before_sel.error.code == "SELECTION_EMPTY":
    # 正常业务分支：当前没有选中对象
    pass
elif not before_sel.success:
    # AppleScript 失败 / 超时 / 目标文档错误等
    handle_backend_error(before_sel.error)

# 2) clean 前导出独立快照
before_export = adapter.save_document(
    doc,
    WORKSPACE / "output" / "chemdraw_clean_before.cdxml",
    format="cdxml",
)

# 3) 创建 selection 并读取结构属性
selection_action = adapter.select_all(doc)
if not selection_action.success:
    handle_document_error(selection_action.error)

selection = adapter.read_selection(doc)
if selection.success:
    info = selection.data
    # 读取成功但属性为空时：success=True 且 info.smiles == "" 等
    # 与无选区（SELECTION_EMPTY）和底层失败（success=False 其他 code）明确区分
    print(info.smiles, info.molecular_formula, info.molecular_weight, info.exact_mass)
elif selection.error.code == "SELECTION_EMPTY":
    ...
else:
    handle_backend_error(selection.error)

# 4) clean 后导出另一份快照，不覆盖 before_export 或输入文件
cleaned = adapter.clean_document(doc)
if cleaned.success:
    after_export = adapter.save_document(
        doc,
        WORKSPACE / "output" / "chemdraw_clean_after.cdxml",
        format="cdxml",
    )
    # 如需验证布局/连接表变化，由上层或测试工具比较两份输出；
    # Adapter 的 CleanOutcome 只表示命令被接受，不声称三维优化或必然布局改变

adapter.close_document(doc)
```

### 10.3 统一结果对象示例

**无选区失败结果：**

```json
{
  "success": false,
  "data": null,
  "error": {
    "code": "SELECTION_EMPTY",
    "category": "SelectionEmptyError",
    "message": "目标文档当前没有选中对象，无法读取 selection 属性",
    "retryable": false,
    "details": {}
  },
  "metadata": {
    "operation": "read_selection",
    "duration_ms": 0.21,
    "target_path": "/.../workspace/intermediate/chemdraw_selection_test.cdxml",
    "warnings": []
  }
}
```

**有选区但某属性为空仍为成功：**

```json
{
  "success": true,
  "data": {
    "smiles": "",
    "molecular_formula": "C2H6O",
    "molecular_weight": 46.07,
    "exact_mass": 46.0419,
    "elemental_analysis": ""
  },
  "error": null,
  "metadata": {
    "operation": "read_selection",
    "duration_ms": 0.12,
    "target_path": "/.../workspace/intermediate/chemdraw_selection_test.cdxml",
    "warnings": ["empty_property:smiles", "empty_property:elemental_analysis"]
  }
}
```

> 注：上述第二个示例仅用于说明“成功但部分属性为空”的契约表达（至少已有非空属性证明存在选中对象）；在已验证行为中，“五个字段全空/全 0”的形态被 macOS 实现判定为无选区并返回 `SELECTION_EMPTY`。若未来遇到真的选中了非化学对象且全属性为空，需另行实验重新定义判定规则，而非在当前契约中猜测。

## 11. 原设计决策与待确认问题（已由第 12 节确认）

以下为设计阶段列出的待确认问题与可选策略，保留作为决策记录；M4-B 已确认的实施决策见第 12 节。

1. **统一 Result 与异常类的关系**  
   本文设计为：异常层级存在于 Adapter 内部与测试层，公共方法统一返回 `AdapterResult`，把异常映射为 `error.code/category`，不向 tools 层抛出平台异常。若希望公共调用同时支持“抛出异常模式”，需要另行约定，但不建议混用两种返回风格。

2. **`clean_selection` 的调用约束**  
   目前仅验证了 `select_all` 全选后的 selection clean。有两种策略：
   - 策略 A（本文倾向）：保留 `clean_selection` 公共方法，但能力说明和 metadata 明确“仅验证 selectAll 全选场景”，不承诺局部 selection；
   - 策略 B（更严格）：要求同一 Adapter 会话内先成功调用 `select_all` 才能调用 `clean_selection`，否则拒绝。  
   策略 B 更保守，但可能影响未来人工局部选择的使用方式，需要人工决定是否采用，或先补做局部 selection 实验。

3. **冷启动与自动拉起**  
   `check_availability` 当前设计为应用未运行即 `available=False`，不尝试拉起以避免未验证的 Gatekeeper/TCC/激活弹窗。需要确认是否坚持此策略，还是另行安排用户在场时验证冷启动后再决定是否支持启动。

4. **可写目录范围与 `overwrite` 语义**  
   本文建议默认仅允许写 `workspace/intermediate/` 与 `workspace/output/`，`workspace/input/` 只读；默认禁止覆盖，`overwrite=True` 也只能覆盖可写区域的派生文件，永远不可覆盖源文档/输入。需要确认是否希望允许写整个 workspace，或将 `overwrite=True` 也禁用（始终要求新文件名）。

5. **保存后 handle 身份**  
   依据 M3 实测，`save as` 后文档仍绑定原源路径；本文设计 `save_document` 不重绑 handle。如果上层期望“另存后 handle 指向新文件”，会与已验证的平台行为产生语义冲突，需要明确确认采用“导出快照、源句柄不变”。

6. **无选区检测规则**  
   目前无专门的 `has_selection` 字典属性验证，macOS 实现只能依据五个属性的空默认形态判定无选区。对非化学对象选中场景存在潜在误判，需要决定当前是否接受该限制，或安排补充实验（如验证 `bounds` / `contents`）。

7. **clean 成功语义与效果验证位置**  
   本文把 `CleanOutcome` 限定为“命令被接受、目标仍可定位”，不自动承诺布局变化，也不自动比较前后文件；前后对比建议放在测试工具或上层 workflow。需要确认是否接受，还是希望 Adapter 提供可选的“导出前后对比辅助结果”（会增加接口复杂度，且仍不等于三维/化学语义验证）。

8. **是否允许打开已由用户打开的同一路径文档**  
   当前未验证该行为；本文选择保守失败（无法唯一确认新文档即 `DOCUMENT_TARGET`），不接管已有文档。需要确认后续是否补实验以支持该场景。


## 12. M4-B 已确认实施决策

以下决策已根据任务要求确认，并作为实现与测试的约束（不删除、不改变前文实验结论）：

1. **内部异常与外部 `AdapterResult` 的关系**  
   Adapter 内部（尤其是 macOS 实现）使用 `AdapterError` 及其子类作为强类型异常模型；公共方法边界统一捕获 `AdapterError` 并转换为 `AdapterResult(success=False, data=None, error=AdapterErrorInfo(...))`，未知异常统一映射为 `ADAPTER_ERROR` 且不泄漏平台原始脚本/错误文本。对外不抛平台异常，也不混用“返回 Result + 抛异常”两种风格；错误码使用稳定枚举，不把平台原始错误文本当作错误码。

2. **`clean_selection` 只验证了全选场景**  
   保留 `clean_selection` 公共方法，但明确其已验证范围仅限 `select_all` 形成全选后的 selection；局部 selection 未验证、不得宣传为已支持。每次 `clean_selection` 返回的 metadata 携带固定警告 `clean_selection_verified_for_select_all_only`，不承诺任意选区行为。

3. **暂不自动冷启动**  
   `check_availability` 与所有业务方法不会通过 AppleScript 自动拉起未运行的 ChemDraw。未运行即返回不可用（`installed=True, running=False, available=False, reason="not_running"`），由人工决定是否启动；冷启动路径仍未验证。

4. **目录权限与覆盖规则**  
   `workspace/input/` 只读；`workspace/intermediate/` 与 `workspace/output/` 可写；workspace 之外禁止打开与写入。默认不覆盖文件；`overwrite=True` 也不能覆盖 `input` 或目标文档源文件路径；所有路径先规范化并检查目录边界，防止 `../`、符号链接逃逸。

5. **保存导出后不改变 `DocumentHandle` 的原始身份**  
   `save_document` 是导出当前内存状态的快照；导出后 `DocumentHandle` 仍绑定最初打开并登记的源文档路径，不重绑到输出文件。已有 M3 实测依据：另存后文档仍与原源路径关联。

6. **无选区检测采取保守策略**  
   按已验证行为，只有当五个属性读取调用全部成功且呈现空默认形态（三个文本属性为空字符串、两个数值属性为 `0.0`）时才判定为 `SELECTION_EMPTY`；任一属性读取底层失败则整体失败，不判定为空选区；只要存在非空/非零属性就按有选区成功返回并保留空字段及 `empty_property:*` 警告。对选中非化学对象等未验证情况不猜测。

7. **clean 执行成功与布局发生变化分别表达**  
   `CleanOutcome.command_accepted=True` 仅表示 ChemDraw 接受命令且执行后目标文档仍可定位；`CleanOutcome.layout_changed` 默认 `None`，表示 Adapter 未验证布局是否变化、不声称变化幅度或三维优化效果。调用方如需判断布局变化，应在 clean 前后分别导出并比较。

8. **不接管用户已经打开的同路径文档**  
   `open_document` 打开前查询文档列表，若目标规范化路径已经在打开列表中，直接返回 `DocumentTargetError`（reason `already_open`），不调用打开命令、不把已有文档登记为受管句柄；若打开后无法唯一确认新增文档且路径匹配，也返回 `DocumentTargetError`，不猜测操作其他文档。

9. **`close_document` 明确处理未保存修改和交互提示**  
   仅允许关闭本 Adapter 登记的受管文档；关闭前查询文档 `modified` 状态，始终使用显式 `saving no`（不保存修改）策略；若 `modified=True`，metadata 带警告 `discarded_unsaved_changes`，关闭后验证文档确实从文档列表消失。若出现超时、权限/交互提示特征或关闭后文档仍存在，返回 `USER_INTERACTION_REQUIRED`，不重试、不继续关闭；不提供退出 ChemDraw 或批量关闭用户文档能力。

10. **`check_availability` 只做轻量级只读检测**  
    仅做本地只读检查（应用包/Info.plist 读取、进程运行状态查询）以及应用已运行时的轻量只读版本查询；不执行 clean、导出、打开文档等任何修改操作，不自动冷启动。已运行且版本查询成功才返回 `available=True, responsive=True`；未运行时不发送 AppleScript 查询。
