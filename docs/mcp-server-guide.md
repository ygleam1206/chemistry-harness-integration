# MCP Server 使用指南

MCP Server 通过标准 STDIO 向任意 MCP Client / Agent（例如 Qoder、Claude Desktop、Cursor、VS Code 等）暴露 ChemDraw 与 RDKit 标准化工具。服务器只负责协议注册、参数 Schema 与结果转发，不包含 AppleScript 或 RDKit 计算逻辑，也不依赖任何特定 Agent 框架；日志只写 `stderr`，不会污染 STDIO 协议通道。Agent 无关性检查结果、各客户端配置差异与 Streamable HTTP 改造评估见 [`docs/mcp-client-compatibility.md`](mcp-client-compatibility.md)。

## 1. 前置条件

- Python 3.11+（当前环境 Python 3.14.0）
- 安装依赖：

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 -m pip install -r requirements.txt
```

`requirements.txt` 包含 `mcp>=2.3,<3`、`rdkit>=2026.9`、`pydantic>=2.0`、`numpy>=1.26`。

- ChemDraw 相关工具需要 macOS 上已安装并运行 ChemDraw 22；RDKit 工具仅依赖安装好的 RDKit 包。

## 2. 启动与停止

### 2.1 手动前台启动（STDIO）

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 -m mcp_server
```

- 服务器启动后等待 MCP 客户端通过 stdin/stdout 进行 JSON-RPC 通信，日志输出到 stderr。
- 不应在终端直接向普通终端交互输入内容来测试；推荐用任意支持 MCP STDIO 的客户端（Qoder、Claude Desktop、Cursor、VS Code 或官方 SDK 客户端）连接。
- 若客户端不支持 `cwd` 或从其他目录启动，可设置 `PYTHONPATH=/Users/grace/Desktop/chemistry-harness-integration`。

### 2.2 停止

- 由客户端管理进程时：在客户端的 MCP 面板中禁用/重载该服务器，或退出客户端，客户端会关闭子进程 stdin 使服务器退出。
- 前台手动运行时：按 `Ctrl-C`（服务器捕获 `KeyboardInterrupt` 后退出）。
- 如为残留进程：用 `ps aux | grep "mcp_server"` 找到 PID 后 `kill <PID>`。

## 3. 通用 STDIO 配置示例与客户端差异

仓库已提供客户端无关的通用示例 [`examples/mcp_stdio_config.json`](../examples/mcp_stdio_config.json)（Qoder 也可直接使用 [`examples/qoder_mcp_config.json`](../examples/qoder_mcp_config.json)，内容相同）：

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

通用使用步骤：

1. 确认 `command` 是你的 Python 解释器绝对路径（可用 `which python3` 查看）；若虚拟环境不同请替换；
2. 将上述 `chemistry-harness` 条目合并到客户端的 MCP 配置中（保留已有服务器），一般放在 `mcpServers` 字段下；
3. 重载 MCP 服务器；连接成功后应能看到 15 个工具（8 个 ChemDraw + 7 个 RDKit）；
4. 确保模块可导入：配置 `cwd` 指向项目根目录，或设置 `env.PYTHONPATH` 指向项目根目录。

常见客户端差异（详细说明见 [`docs/mcp-client-compatibility.md`](mcp-client-compatibility.md)）：

| 客户端 | 配置位置（常见） | 字段要点 |
| --- | --- | --- |
| Qoder | `~/.qoder/mcp.json` 或设置界面 | `mcpServers` |
| Claude Desktop | `~/Library/Application Support/Claude/claude_desktop_config.json` | `mcpServers`，重启应用生效 |
| Cursor | `.cursor/mcp.json` 或 `~/.cursor/mcp.json` | `mcpServers` |
| VS Code | `.vscode/mcp.json` | `servers`，条目内加 `"type": "stdio"` |
| 其他 MCP Client | 按客户端配置 | 只需支持以 `command` + `args` + `env` 启动 STDIO 子进程 |

## 4. 工具列表（15 个）

### ChemDraw Tools（8 个）

| 工具名 | 主要参数 | 说明 |
| --- | --- | --- |
| `chemdraw_check_availability` | 无 | 检查 ChemDraw 安装、运行、响应与已验证能力，只读轻量 |
| `chemdraw_open_document` | `path` | 打开 workspace 内 CDXML，返回 `document_token`；不会接管已打开的同路径文档 |
| `chemdraw_read_selection` | `document_token` | 读取当前选区的 SMILES、分子式、分子量、精确质量、元素分析 |
| `chemdraw_select_all` | `document_token` | 置前并全选 |
| `chemdraw_clean_document` | `document_token` | 执行文档级二维布局 clean；`layout_changed` 保持 `null` |
| `chemdraw_clean_selection` | `document_token` | 对选区执行 clean（仅验证全选场景，返回警告） |
| `chemdraw_save_document` | `document_token`, `output_path`, `format`, `overwrite=false` | 导出 `cdxml`/`mol`/`sdf`/`pdf` 到 intermediate 或 output |
| `chemdraw_close_document` | `document_token` | 关闭受管文档（不保存策略）；成功令牌失效 |

### RDKit Tools（7 个）

| 工具名 | 主要参数 | 说明 |
| --- | --- | --- |
| `rdkit_parse_smiles` | `smiles` | 解析 SMILES，返回规范化 SMILES、分子式、分子量、精确质量、原子数/键数 |
| `rdkit_read_molecule` | `input_path`, `record_index=0`, `all_records=false` | 读取 `.mol`/`.sdf` 的一条或全部记录及属性 |
| `rdkit_get_molecule_info` | `smiles` 或 `input_path`, `record_index=0` | 获取基础分子信息（二选一） |
| `rdkit_convert_molecule` | `smiles`/`input_path`, `output_path`, `output_format`, `record_index`, `overwrite`, `molecule_id` | 规范化并可选导出 MOL/SDF |
| `rdkit_generate_3d_conformer` | `smiles`/`input_path`, `seed=42`, `output_path`, `output_format`, `record_index`, `overwrite`, `molecule_id` | ETKDGv3 三维构象并可选导出 |
| `rdkit_optimize_conformer` | `input_path`, `output_path`, `force_field=MMFF94`, `max_iterations=200`, `record_index`, `overwrite`, `molecule_id` | MMFF94/MMFF94s 优化含 3D 坐标的分子文件 |
| `rdkit_export_molecule` | `output_path`, `smiles`/`input_path`, `output_format`, `record_index`, `overwrite`, `molecule_id`, `force_field`, `optimization_status`, `energy` | 导出 MOL/SDF 并写入分子标识与优化属性 |

> 说明：`RDKitToolset.check_availability` 作为工作流内部辅助存在，不注册为 MCP 工具；RDKit 可用性可通过调用 `rdkit_parse_smiles` 是否返回 `APPLICATION_UNAVAILABLE` 间接判断。

## 5. 返回格式与调用示例

所有工具返回纯 JSON 字典（在 MCP 响应的文本内容中）：

```json
{
  "success": true,
  "data": { "...": "..." },
  "error": null,
  "metadata": {
    "operation": "parse_smiles",
    "duration_ms": 1.2,
    "target_path": null,
    "warnings": [],
    "tool": "rdkit_parse_smiles"
  }
}
```

失败时返回 `success=false`、`data=null`、`error={code, category, message, retryable, details}`。工具业务失败属于正常的 MCP 调用结果（`isError=false`），不会使协议报错；未捕获异常由 Server 兜底为 `code=ADAPTER_ERROR`、`category=UnhandledToolError`。

### 典型调用序列（Agent 视角）

1. `chemdraw_check_availability` → 确认 ChemDraw 可用；
2. `chemdraw_open_document({"path": "workspace/input/chemdraw_test_input.cdxml"})` → 得到 `document_token`；
3. `chemdraw_select_all({"document_token": "..."})`；
4. `chemdraw_read_selection({"document_token": "..."})` → 取得 SMILES；
5. `rdkit_parse_smiles({"smiles": "CCO"})` → 确认结构有效并获取分子信息；
6. `rdkit_generate_3d_conformer({"smiles": "CCO", "seed": 42, "output_path": "workspace/intermediate/mol_3d.sdf"})`；
7. `rdkit_optimize_conformer({"input_path": "workspace/intermediate/mol_3d.sdf", "output_path": "workspace/intermediate/mol_opt.sdf", "force_field": "MMFF94", "max_iterations": 500})`；
8. `rdkit_export_molecule({"output_path": "workspace/output/mol_final.sdf", "input_path": "workspace/intermediate/mol_opt.sdf", "output_format": "sdf", "force_field": "MMFF94", "optimization_status": "optimized", "energy": -1.33})`；
9. `chemdraw_close_document({"document_token": "..."})`。

跨工具传递：ChemDraw 文档使用 `document_token`；RDKit 使用 workspace 内的文件路径，不返回 Python 对象。

## 6. 故障排查

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| 客户端无法连接 / 服务器立即退出 | `command` 路径错误；未安装 `mcp`；`cwd` 不在项目根目录 | 在终端执行 `cd <项目根目录> && python3 -m mcp_server` 看 stderr 输出；确认 `which python3` 与 `python3 -m pip show mcp` |
| 报 `ModuleNotFoundError: No module named 'mcp_server'` 或 `'adapters'` | 启动目录不对或缺少 `PYTHONPATH` | 配置中设置正确 `cwd`，并设置 `env.PYTHONPATH` 为项目根目录 |
| 工具返回 `APPLICATION_UNAVAILABLE` | ChemDraw 未安装/未运行，或 RDKit 未安装 | 启动 ChemDraw；执行 `python3 -c "import rdkit; print(rdkit.__version__)"`；`chemdraw_check_availability` 查看 `reason` |
| 工具返回 `WORKSPACE_VIOLATION` | 路径在 workspace 外或试图写入 `workspace/input` | 输入放在 `workspace/input` 或 `intermediate`，输出放在 `workspace/intermediate` 或 `workspace/output` |
| 工具返回 `FILE_OPERATION` / `output_exists` | 输出文件已存在且未允许覆盖 | 更换输出文件名或传 `overwrite=true`（仍不能覆盖源文件） |
| 客户端显示服务器输出异常/协议解析失败 | 有其他代码向 stdout 打印内容 | 确保日志只走 `harness/logging_config.py` 的 stderr logger；不要在工具方法中 `print` |
| 调用 ChemDraw 工具超时或需要用户交互 | ChemDraw 弹窗阻塞或未响应 | 查看 stderr 日志中的结构化错误；处理 ChemDraw 窗口后重试；关闭策略返回 `USER_INTERACTION_REQUIRED` 时需人工处理 |

## 7. 验证测试

```bash
python3 -m unittest tests.mcp.test_mcp_server -v
```

测试会真实以 STDIO 启动 `python3 -m mcp_server`，验证 initialize、15 个工具列表与 Schema、`rdkit_parse_smiles` 成功/失败、文件不存在错误，以及真实 `chemdraw_check_availability` 调用。
