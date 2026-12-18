# 系统架构

本文档面向新加入的开发者，说明 Chemistry Harness 的分层职责、模块调用关系、公共契约与扩展方式。

## 1. 总体分层

```
Harness / Agent（Qoder 等）
        │  MCP 协议（STDIO）
        ▼
MCP Server          mcp_server/server.py
        │  调用 Toolset 方法，转换/兜底异常
        ▼
Tools 层            tools/chemdraw_tools.py、tools/rdkit_tools.py
        │  参数校验、document_token 管理、AdapterResult → JSON 字典
        ▼
Adapters 层         adapters/chemdraw/（macOS AppleScript）
                    adapters/rdkit/（RDKit 库）
        │
        ▼
外部软件 / 库        ChemDraw 22（macOS）、RDKit、以及未来的 MOE
```

横切共享层：

- `harness/config.py`：项目根目录、workspace 根目录、默认参数（seed / force field / max iterations）、workspace 目录创建。
- `harness/logging_config.py`：统一 logger `chemistry_harness`，日志固定输出到 `stderr`，避免污染 MCP STDIO。
- `harness/serialization.py`：`to_jsonable`、`result_to_dict`、`error_result`，保证对外只返回纯 JSON 类型。

工作流层：

- `workflows/chemdraw_to_3d.py`：仅通过 Tools 层编排 ChemDraw 与 RDKit，不直接调用 AppleScript 或 RDKit API；`workflows/__init__.py` 使用延迟导入，避免 `python -m` 时的 RuntimeWarning。

## 2. 目录结构

```
chemistry-harness-integration/
├── adapters/
│   ├── chemdraw/                 # 已验证的 ChemDraw Adapter（保持兼容，不大规模重构）
│   │   ├── base.py               # ChemDrawAdapter 抽象接口、WorkspacePolicy、格式/扩展名校验
│   │   ├── models.py             # AdapterResult、ErrorCode、DocumentHandle、ExportedFile、Format 等
│   │   ├── exceptions.py         # AdapterError 异常层级
│   │   └── macos/                # macOS AppleScript 实现
│   └── rdkit/                    # RDKit Adapter
│       ├── adapter.py            # 解析、读取、转换、3D 构象、MMFF 优化、导出
│       ├── models.py             # MoleculeInfo、ConformerResult、OptimizationResult 等
│       └── exceptions.py         # MoleculeParseError、ForceFieldUnsupportedError 等
├── tools/                        # 面向 Agent 的统一工具层
│   ├── chemdraw_tools.py
│   └── rdkit_tools.py
├── mcp_server/                   # MCP Server（STDIO）
│   ├── server.py
│   └── __main__.py
├── workflows/                    # 端到端工作流
│   └── chemdraw_to_3d.py
├── harness/                      # 共享配置、日志、序列化
├── workspace/                    # 运行数据目录
│   ├── input/                    # 只读输入
│   ├── intermediate/             # 中间产物
│   └── output/                   # 最终输出与报告
├── tests/                        # 单元 / 集成 / MCP / 工作流测试
├── docs/                         # 架构、指南、实验记录与 MOE 状态
├── examples/qoder_mcp_config.json
└── requirements.txt
```

## 3. 公共契约

### 3.1 AdapterResult

所有 Adapter 公共方法统一返回 `AdapterResult[T]`：

```python
AdapterResult(
    success: bool,
    data: T | None,              # 成功时的纯数据模型；失败时为 None
    error: AdapterErrorInfo | None,  # 失败时的结构化错误；成功时为 None
    metadata: OperationMetadata,     # operation、duration_ms、target_path、warnings
)
```

Adapter 不抛出未知异常给上层：已知异常（继承 `AdapterError`）转换为 `error`，未预期异常也会被包装为 `ADAPTER_ERROR`。Agent/Tools/MCP 不接触 RDKit `Mol`、AppleScript 返回值或内部句柄。

### 3.2 错误码

复用 ChemDraw Adapter 已定义的稳定 `ErrorCode`：

`ADAPTER_ERROR`、`APPLICATION_UNAVAILABLE`、`OPERATION_TIMEOUT`、`FILE_OPERATION`、`WORKSPACE_VIOLATION`、`UNSUPPORTED_FORMAT`、`SELECTION_EMPTY`、`DOCUMENT_TARGET`、`CAPABILITY_NOT_SUPPORTED`、`USER_INTERACTION_REQUIRED`。

### 3.3 Workspace 安全策略

`WorkspacePolicy`（`adapters/chemdraw/base.py`）被 ChemDraw 与 RDKit Adapter 共用：

- `workspace/input` 只读，不允许写入；
- 仅 `workspace/intermediate` 与 `workspace/output` 可写；
- workspace 之外的打开与写入一律拒绝；
- 默认不覆盖既有文件（`overwrite=False`）；
- 即使 `overwrite=True` 也不能覆盖输入源文件（`source_overwrite_forbidden`）；
- 所有路径先 `resolve`，防止 `../` 与符号链接逃逸。

### 3.4 跨调用引用

- ChemDraw 文档：Tools 层保存 `DocumentHandle`，对外只返回 `document_token`；关闭成功后令牌立即失效。
- RDKit 分子：跨工具传递使用 workspace 内的 `.mol` / `.sdf` 文件路径，不传递内存对象。
- MCP 返回统一为 JSON 字典：`{"success": bool, "data": ..., "error": {...} | None, "metadata": {...}}`。

## 4. 调用关系示例：端到端工作流

```
workflows.chemdraw_to_3d.run_chemdraw_to_3d_workflow
  ├─ ChemDrawToolset.check_availability → ChemDrawAdapter.check_availability
  ├─ RDKitToolset.check_availability    → RDKitAdapter.check_availability
  ├─ ChemDrawToolset.open_document      → ChemDrawAdapter.open_document（签发 token）
  ├─ ChemDrawToolset.select_all / read_selection
  ├─ RDKitToolset.parse_smiles / get_molecule_info
  ├─ RDKitToolset.generate_3d_conformer → intermediate/..._3d.sdf
  ├─ RDKitToolset.optimize_conformer    → intermediate/..._optimized.sdf
  ├─ RDKitToolset.export_molecule       → output/....sdf
  ├─ RDKitToolset.read_molecule         → 校验输出可解析与属性
  └─ ChemDrawToolset.close_document     → 释放 token（finally 中执行）
```

详细步骤、参数与报告格式见 `docs/workflow-guide.md`。

## 5. 日志与异常

- 日志只写 `stderr`（`harness/logging_config.py`），默认级别 `INFO`，可用 `CHEMISTRY_HARNESS_LOG_LEVEL` 覆盖。
- MCP Server 对每个工具调用包一层异常捕获：工具内部未处理异常记录堆栈到 stderr，并返回 `success=false`、`code=ADAPTER_ERROR`、`category=UnhandledToolError` 的 JSON 结果，不使协议崩溃。
- 工作流用 `run_step` 统一记录步骤的输入、输出摘要、起止时间、耗时、状态与错误；某一步失败后停止后续依赖步骤并标记 `skipped`。

## 6. 扩展新软件（以 MOE 为例）

1. 在 `adapters/<name>/` 实现 Adapter，复用 `AdapterResult`、`WorkspacePolicy` 与 `ErrorCode`，不返回平台对象；
2. 在 `tools/` 增加对应 Toolset，所有方法返回可序列化字典；
3. 在 `mcp_server/server.py` 注册工具并补充输入 Schema；
4. 在 `workflows/` 中通过 Tools 编排；
5. 增添单元/集成测试与文档。

MOE 当前未安装且无授权/接口可验证，因此尚未实现任何 MOE Adapter 或工具，详见 `docs/moe-integration-status.md`。

## 7. 相关文档

- `docs/chemdraw-adapter-interface.md`、`docs/chemdraw-adapter-implementation.md`：ChemDraw Adapter 接口与实现记录
- `docs/rdkit-adapter-guide.md`：RDKit Adapter 使用与行为说明
- `docs/mcp-server-guide.md`：MCP Server 通用 STDIO 启动、工具列表与排障
- `docs/mcp-client-compatibility.md`：Agent 无关性检查、各 MCP Client 配置差异与 Streamable HTTP 评估
- `docs/workflow-guide.md`：端到端工作流使用与报告字段
- `docs/moe-integration-status.md`：MOE 环境检查结论与集成边界
