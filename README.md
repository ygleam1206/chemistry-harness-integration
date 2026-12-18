# Chemistry Harness Integration

## 1. 项目定位

Chemistry Harness 是一套面向化学科研软件的自动化工具集，通过统一 Tools 层与 MCP Server 将科研软件能力暴露给任意支持 MCP 的客户端 / Agent（如 Qoder、Claude Desktop、Cursor、VS Code 等）。服务端与具体 Agent 框架解耦。

当前已交付的最小可用链路（MVP）：

```
MCP Client / Agent → MCP Server (STDIO) → Tools → Adapters → ChemDraw 22 / RDKit
```

已实现并真实验证的端到端工作流：**ChemDraw CDXML → 读取结构 SMILES → RDKit 解析 → ETKDGv3 生成三维构象 → MMFF94/MMFF94s 优化 → 导出有效 SDF → 输出验证与完整任务报告**。

MOE 目前在本机未安装且无授权/官方接口可验证，尚未实现 MOE Adapter，详见 [docs/moe-integration-status.md](docs/moe-integration-status.md)。

## 2. 架构概览

| 层 | 目录 | 职责 |
| --- | --- | --- |
| MCP Server | `mcp_server/` | 注册工具、定义参数 Schema、STDIO 传输、结果序列化与异常兜底；日志仅写 stderr |
| Tools | `tools/` | 面向 Agent 的纯 JSON 工具接口（ChemDraw 8 个 + RDKit 7 个）；管理 `document_token`，跨工具使用文件引用 |
| Adapters | `adapters/chemdraw/`、`adapters/rdkit/` | 封装 ChemDraw AppleScript 与 RDKit 计算；统一返回 `AdapterResult`，不向调用方暴露平台对象 |
| 工作流 | `workflows/` | 仅通过 Tools 编排端到端流程，记录每一步的输入、输出、起止时间、状态与错误 |
| 共享层 | `harness/` | 配置（路径/默认参数）、stderr 日志、JSON 序列化辅助 |
| 数据区 | `workspace/` | `input/` 只读、`intermediate/` 与 `output/` 可写；`WorkspacePolicy` 统一校验路径与覆盖规则 |

详细分层、公共契约与扩展方式见 [docs/system-architecture.md](docs/system-architecture.md)。

## 3. 目录结构

```
chemistry-harness-integration/
├── adapters/
│   ├── chemdraw/              # ChemDraw Adapter（macOS AppleScript 实现、公共模型与路径安全策略）
│   └── rdkit/                 # RDKit Adapter（解析/读取/转换/3D 构象/MMFF 优化/导出）
├── tools/
│   ├── chemdraw_tools.py      # ChemDrawToolset
│   └── rdkit_tools.py         # RDKitToolset
├── mcp_server/
│   ├── server.py              # MCPServer 与 15 个工具注册
│   └── __main__.py            # python3 -m mcp_server 入口
├── workflows/
│   └── chemdraw_to_3d.py      # chemdraw_to_3d_workflow 与 CLI
├── harness/                   # 配置、日志、序列化
├── workspace/
│   ├── input/                 # 原始输入（只读）
│   ├── intermediate/          # 中间产物
│   └── output/                # 最终输出与任务报告
├── tests/
│   ├── adapter/               # ChemDraw / RDKit Adapter 单元与集成测试
│   ├── tools/                 # Tools 层测试
│   ├── mcp/                   # MCP STDIO 协议测试
│   └── workflows/             # 工作流单元与真实集成测试
├── docs/                      # 架构、MCP/工作流/RDKit 指南、ChemDraw 记录、MOE 状态
├── examples/                  # mcp_stdio_config.json（通用）、qoder_mcp_config.json（Qoder 示例）
├── requirements.txt
└── README.md
```

## 4. 依赖

- macOS（ChemDraw 工具需要 macOS 上已安装并运行的 ChemDraw 22；RDKit 工具跨平台）
- Python 3.11+（当前环境 Python 3.14.0）
- Python 包（见 `requirements.txt`）：
  - `mcp>=2.3,<3`（当前 2.3.0，使用 `mcp.server.mcpserver.MCPServer`）
  - `rdkit>=2026.9`（当前 2026.09.3）
  - `pydantic>=2.0`（当前 2.12.4）
  - `numpy>=1.26`（当前 2.5.1）
- ChemDraw 22.0.0.22（已验证）

## 5. 安装

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 -m pip install -r requirements.txt
```

验证：

```bash
python3 -c "import rdkit, mcp; print(rdkit.__version__, mcp.__file__)"
```

## 6. MCP Server 通用 STDIO 启动与客户端配置

### 启动（STDIO）

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 -m mcp_server
```

- 协议通过 STDIN/STDOUT 传输，日志只写 STDERR，适用于任意支持 MCP STDIO 的客户端；
- 手动运行时按 `Ctrl-C` 停止；由客户端管理时在客户端的 MCP 面板禁用/重载即可；
- 启动后暴露 15 个工具（8 个 ChemDraw + 7 个 RDKit）。

### 通用配置

仓库提供客户端无关的通用示例 [`examples/mcp_stdio_config.json`](examples/mcp_stdio_config.json)：

```json
{
  "mcpServers": {
    "chemistry-harness": {
      "command": "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3",
      "args": ["-m", "mcp_server"],
      "cwd": "/Users/grace/Desktop/chemistry-harness-integration",
      "env": {
        "PYTHONPATH": "/Users/grace/Desktop/chemistry-harness-integration"
      }
    }
  }
}
```

按本机 `which python3` 调整 `command`；客户端不支持 `cwd` 时通过 `env.PYTHONPATH` 指向项目根目录。Qoder、Claude Desktop、Cursor、VS Code 等客户端的配置位置与字段差异、Agent 无关性检查结果及 Streamable HTTP 改造评估见 [docs/mcp-client-compatibility.md](docs/mcp-client-compatibility.md)；启动/停止、工具 Schema、调用示例与故障排查详见 [docs/mcp-server-guide.md](docs/mcp-server-guide.md)。

## 7. 工具列表

所有工具返回统一 JSON 字典：`{"success": bool, "data": ..., "error": {...}|null, "metadata": {...}}`，不返回 Python 对象或内部句柄。

### ChemDraw Tools（8 个）

`chemdraw_check_availability`、`chemdraw_open_document`、`chemdraw_read_selection`、`chemdraw_select_all`、`chemdraw_clean_document`、`chemdraw_clean_selection`、`chemdraw_save_document`、`chemdraw_close_document`

> 任务要求的 7 个工具均已包含；额外提供 `chemdraw_clean_selection`（对选区 clean，仅验证全选场景并附带警告）。

### RDKit Tools（7 个）

`rdkit_parse_smiles`、`rdkit_read_molecule`、`rdkit_get_molecule_info`、`rdkit_convert_molecule`、`rdkit_generate_3d_conformer`、`rdkit_optimize_conformer`、`rdkit_export_molecule`

> `RDKitToolset.check_availability` 仅作为工作流内部辅助，不注册为 MCP 工具。

参数与 Schema 详见 [docs/mcp-server-guide.md](docs/mcp-server-guide.md)；RDKit 行为细节见 [docs/rdkit-adapter-guide.md](docs/rdkit-adapter-guide.md)。

## 8. Workflow 使用

### CLI

```bash
cd /Users/grace/Desktop/chemistry-harness-integration

python3 -m workflows.chemdraw_to_3d \
  --input workspace/input/chemdraw_test_input.cdxml \
  --output workspace/output/my_result.sdf \
  --seed 42 \
  --force-field MMFF94 \
  --max-iterations 200
```

常用选项：

- `--overwrite`：允许覆盖已存在输出与报告；
- `--component-index N`：多组分 SMILES 时只选择第 N 个组分（从 0 开始）；
- `--report <path>`：指定报告 JSON 路径（默认 `<output_stem>_report.json`）。

CLI 将完整报告 JSON 打印到 stdout；成功退出码 `0`，失败退出码 `1`。

### Python

```python
from workflows import run_chemdraw_to_3d_workflow

report = run_chemdraw_to_3d_workflow(
    "workspace/input/chemdraw_test_input.cdxml",
    "workspace/output/result.sdf",
    seed=42,
    force_field="MMFF94",
    max_iterations=200,
)
```

流程步骤（13 步）：检查 ChemDraw/RDKit 可用性 → 打开 CDXML → 全选 → 读取 SMILES → 校验/选择组分 → RDKit 解析 → 获取分子信息 → ETKDG 生成 3D → MMFF 优化 → 导出 SDF → 验证输出 → 安全关闭文档。任一步骤失败即停止后续依赖步骤并标记 `skipped`，已打开文档仍在 `finally` 中关闭。详见 [docs/workflow-guide.md](docs/workflow-guide.md)。

## 9. 输出位置

- 输入：`workspace/input/` 只读；工作流不修改、不覆盖原始输入（执行前后校验 SHA-256）；
- 中间产物：`workspace/intermediate/chemdraw_to_3d_<runid>_3d.sdf`、`workspace/intermediate/chemdraw_to_3d_<runid>_optimized.sdf`；
- 最终 SDF：`--output` 指定路径，默认 `workspace/output/chemdraw_to_3d_<runid>.sdf`；
- 任务报告：`<output_stem>_report.json`（与输出同目录），包含每一步的输入、输出摘要、起止时间、耗时、状态、错误，以及最终验证结果；
- 真实运行样例证据：`workspace/output/workflow_it_result.sdf` 与 `workspace/output/workflow_it_result_report.json`。

SDF 至少保留属性：`molecule_id`、`SMILES`、`MolecularFormula`、`force_field`、`optimization_status`，优化成功时包含 `optimization_energy_kcal_mol`（kcal/mol），并附带 `optimization_converged`、`optimization_max_iterations`、`mmff_status_code` 等。

## 10. 已实现能力与限制

### 已实现并真实验证

- ChemDraw Adapter：可用性、打开 CDXML、选区读取、全选、文档/选区 clean、导出 CDXML/MOL/SDF/PDF、安全关闭（保留既有契约，无大规模重构）；
- RDKit Adapter：SMILES 解析与规范化、MOL/SDF 单/多条读取、分子基础信息、结构转换与属性保留、ETKDGv3 3D 构象（可复现 seed、按需加氢）、MMFF94/MMFF94s 优化（支持性检查、能量、收敛状态）；
- 统一 Tools 层：15 个纯 JSON 工具，令牌与文件引用管理；
- MCP Server：STDIO 启动、15 个工具注册与 Schema、统一异常兜底、日志写 stderr；
- 端到端工作流：真实运行成功，产出有效 SDF 与完整报告；
- 测试：
  - `python3 -m unittest tests.adapter.rdkit.test_rdkit_adapter -v`
  - `python3 -m unittest tests.tools.test_tools -v`
  - `python3 -m unittest tests.mcp.test_mcp_server -v`
  - `python3 -m unittest tests.workflows.test_workflow -v`

### 已知限制

- 5 组分样本在默认 `max_iterations=200` 下 MMFF94 **未收敛**（`status="not_converged"`、能量约 376.859 kcal/mol）；流程成功并如实标注状态。可增大 `--max-iterations` 或使用 `--component-index` 处理单组分；
- RDKit `ForceField.Minimize` 不返回实际迭代次数，结果中 `iterations=null`，用 `status_code`（0=收敛，1=达到上限）、`converged`、`max_iterations` 表达；
- 某些分子（如有机锡 `CC[Sn](CC)(CC)CC`、`[Hg]`、`[Pd]` 等）不被 MMFF 支持，优化明确返回 `CAPABILITY_NOT_SUPPORTED` / `mmff_params_unavailable`，不写输出、不伪造结果；
- MOL 格式不含 SD 属性块，仅通过标题行保留分子标识；需要完整属性请使用 SDF；
- ChemDraw 工具依赖 macOS 上运行的 ChemDraw 22；跨平台仅 RDKit 部分可用；
- 工作流一次处理一个 CDXML 输入。

## 11. MOE 状态

- 本机 `/Applications` 仅有 ChemDraw 22.0.0.app 与 ChemOffice+.app；无 MOE/Schrödinger/BIOVIA 安装；
- `~/Downloads/Moe` 仅有未完成的 `.downloading` 文件与安装教程视频，不是已安装软件；`moe`/`svl` 不在 PATH；无可用授权与官方接口可验证；
- 因此未实现 MOE Adapter、未注册 MOE 工具、未用 RDKit 冒充 MOE；已预留适配器/Tools 接口边界；
- 完整检查记录与未来集成前置条件见 [docs/moe-integration-status.md](docs/moe-integration-status.md)。

## 12. 文档索引

- [docs/system-architecture.md](docs/system-architecture.md) — 系统架构、分层职责、公共契约与扩展方式
- [docs/mcp-server-guide.md](docs/mcp-server-guide.md) — MCP Server 通用 STDIO 启动/停止、工具列表与排障
- [docs/mcp-client-compatibility.md](docs/mcp-client-compatibility.md) — Agent 无关性检查、15 工具清单、各 MCP Client 配置差异与 Streamable HTTP 评估
- [docs/workflow-guide.md](docs/workflow-guide.md) — 工作流参数、步骤、报告结构、真实运行结果与限制
- [docs/rdkit-adapter-guide.md](docs/rdkit-adapter-guide.md) — RDKit Adapter 方法、行为、错误码与测试
- [docs/moe-integration-status.md](docs/moe-integration-status.md) — MOE 环境检查结论与集成边界
- [docs/chemdraw-adapter-interface.md](docs/chemdraw-adapter-interface.md)、[docs/chemdraw-adapter-implementation.md](docs/chemdraw-adapter-implementation.md) — ChemDraw Adapter 既有接口与实现记录
