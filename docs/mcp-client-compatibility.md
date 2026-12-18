# MCP Server Agent 无关性与客户端兼容性说明

本文档记录 Chemistry Harness MCP Server 的 Agent 无关性检查结果、当前 MCP 协议兼容情况、15 个工具清单、通用 STDIO 启动方式、不同 MCP Client 的配置差异、客户端耦合风险评估，以及未来 Streamable HTTP 传输的改造范围评估。

## 1. Agent 无关性检查结果

检查方式：静态扫描运行时代码 + 真实 STDIO 协议握手/工具列表/工具调用 + 跨工作目录启动验证。

| 检查项 | 结论 | 依据 |
| --- | --- | --- |
| 是否依赖 Qoder / Claude / 其他 Agent 框架 | 否 | `mcp_server/`、`tools/`、`adapters/`、`harness/`、`workflows/` 内无 `qoder`、`claude`、`anthropic`、`openai`、`cursor`、`langchain`、`fastmcp` 等引用；仅依赖官方 `mcp` SDK、`pydantic`、标准库与 RDKit |
| 是否通过标准 MCP 协议暴露全部工具 | 是 | 真实 STDIO 客户端 `initialize` 后 `list_tools()` 返回 15 个工具（8 ChemDraw + 7 RDKit），协议版本由 SDK 协商为 `2025-11-25` |
| 是否包含客户端专用业务逻辑 | 否 | `mcp_server/server.py` 仅注册工具、定义 Pydantic Schema、转发 Tools 层返回、兜底异常；日志固定写 stderr |
| 是否依赖项目根目录及内部模块 | 是（服务自身代码） | 依赖 `adapters`、`tools`、`harness`；启动时不需要 ChemDraw 已响应，但运行 ChemDraw/RDKit 工具需要对应软件/库可用 |
| 是否依赖特定客户端启动方式 | 否 | 标准 STDIO 子进程模式：任意 MCP Client 按 `command` + `args` 启动即可；已验证在 `cwd=/tmp` 下仅通过 `PYTHONPATH` 也能启动并列出 15 个工具 |
| 是否写死客户端配置路径/环境变量 | 否 | 仅读取通用环境变量 `CHEMISTRY_HARNESS_WORKSPACE`、`CHEMISTRY_HARNESS_LOG_LEVEL` |

> 说明：仓库中 `examples/qoder_mcp_config.json` 和文档中的 Qoder 示例只是**一个客户端的配置样例**，不参与服务端运行逻辑；服务端不感知调用者身份。

## 2. 当前 MCP 协议兼容情况

- SDK：官方 Python `mcp 2.3.0`，服务端使用 `mcp.server.mcpserver.MCPServer`。
- 服务信息：`name="chemistry-harness"`、`version="0.1.0"`，STDIO 传输。
- 协商协议版本：MCP 客户端初始化握手返回 `protocol_version=2025-11-25`（由官方客户端/服务端 SDK 协商，不硬编码在业务代码）。
- 服务端能力：`tools`（`list_changed=false`）；未注册 prompts/resources，符合当前工具服务定位。
- 工具描述：15 个工具均提供 `description` 与由 Pydantic `Annotated[type, Field(...)]` 生成的 `inputSchema`（JSON Schema object，`required`/`properties`/默认值明确；可选参数为 `string|null` 等合法 JSON Schema 联合类型）。
- 返回结果：
  - 成功/业务失败均返回标准 `CallToolResult`：同时包含 `TextContent`（JSON 文本）与 `structuredContent`（对象，字段 `success`、`data`、`error`、`metadata`）；
  - 业务失败（如非法 SMILES、RDKit 力场不支持、文件不存在）属于正常工具执行结果：`isError=false`，JSON 内 `success=false` 与结构化 `error{code, category, message, retryable, details}`；
  - 参数类型校验失败或调用未知工具由 MCP SDK 返回 `isError=true` 的错误结果（协议层错误，不影响其他工具）；
  - 未处理异常由 `mcp_server/server.py` 兜底为 `success=false`、`code=ADAPTER_ERROR`、`category=UnhandledToolError`，不会使服务器崩溃。
- 日志：仅通过 `harness/logging_config.py` 写 stderr；STDOUT 只用于 MCP 协议帧，无额外 `print`。
- 已知 Schema 约束：`rdkit_convert_molecule`、`rdkit_generate_3d_conformer`、`rdkit_get_molecule_info` 的 `smiles`/`input_path` 二选一规则在运行时校验（`ambiguous_source` / `missing_source`），Schema 层未使用 `oneOf` 强制；对任何符合 MCP 的客户端都可正常获得结构化错误。`format`、`force_field` 等枚举值以字符串加说明形式给出，同样由运行时校验。

## 3. 15 个工具清单

### ChemDraw（8 个）

| 工具 | 必填参数 | 可选参数 | 说明 |
| --- | --- | --- | --- |
| `chemdraw_check_availability` | 无 | 无 | 检查 ChemDraw 安装、运行、响应与已验证能力 |
| `chemdraw_open_document` | `path` | 无 | 打开 workspace 内 CDXML，返回 `document_token` |
| `chemdraw_read_selection` | `document_token` | 无 | 读取当前选区 SMILES、分子式、分子量、精确质量、元素分析 |
| `chemdraw_select_all` | `document_token` | 无 | 置前并全选 |
| `chemdraw_clean_document` | `document_token` | 无 | 文档级二维布局 clean |
| `chemdraw_clean_selection` | `document_token` | 无 | 选区 clean（仅验证全选场景，附带警告） |
| `chemdraw_save_document` | `document_token`, `output_path`, `format` | `overwrite=false` | 导出 cdxml/mol/sdf/pdf 到 intermediate 或 output |
| `chemdraw_close_document` | `document_token` | 无 | 关闭受管文档，成功令牌失效 |

### RDKit（7 个）

| 工具 | 必填参数 | 可选参数（默认值） | 说明 |
| --- | --- | --- | --- |
| `rdkit_parse_smiles` | `smiles` | 无 | 解析 SMILES，返回规范化 SMILES 与基础信息 |
| `rdkit_read_molecule` | `input_path` | `record_index=0`, `all_records=false` | 读取 MOL/SDF 指定记录或全部记录及属性 |
| `rdkit_get_molecule_info` | 无（`smiles` 或 `input_path` 二选一） | `smiles=null`, `input_path=null`, `record_index=0` | 获取基础分子信息 |
| `rdkit_convert_molecule` | 无（`smiles` 或 `input_path` 二选一） | `output_path=null`, `output_format=null`, `record_index=0`, `overwrite=false`, `molecule_id=null` | 规范化并可选导出 MOL/SDF |
| `rdkit_generate_3d_conformer` | 无（`smiles` 或 `input_path` 二选一） | `seed=42`, `output_path=null`, `output_format=null`, `record_index=0`, `overwrite=false`, `molecule_id=null` | ETKDGv3 3D 构象生成 |
| `rdkit_optimize_conformer` | `input_path` | `output_path=null`, `output_format=null`, `force_field="MMFF94"`, `max_iterations=200`, `record_index=0`, `overwrite=false`, `molecule_id=null` | MMFF94/MMFF94s 优化 |
| `rdkit_export_molecule` | `output_path` | `smiles=null`, `input_path=null`, `record_index=0`, `output_format=null`, `overwrite=false`, `molecule_id=null`, `force_field=null`, `optimization_status=null`, `energy=null` | 导出 MOL/SDF 并写入分子标识与优化属性 |

> `RDKitToolset.check_availability` 为工作流内部辅助方法，不注册为 MCP 工具。

## 4. 通用 STDIO 启动命令

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
python3 -m mcp_server
```

- 进程通过 STDIN/STDOUT 交换 JSON-RPC MCP 消息；日志输出到 STDERR；支持任何 MCP Client 通过子进程方式启动。
- 若客户端支持配置 `cwd`：将 `cwd` 设为项目根目录即可，`args` 为 `["-m", "mcp_server"]`。
- 若客户端不支持 `cwd` 或从其他目录启动：必须设置 `env.PYTHONPATH` 为项目根目录（已验证 `cwd=/tmp` 可正常启动并调用工具），并使用 Python 解释器绝对路径。
- 可用环境变量：
  - `PYTHONPATH`：项目根目录（未设置 `cwd` 时必需）；
  - `CHEMISTRY_HARNESS_WORKSPACE`：覆盖 workspace 根目录（默认 `<项目>/workspace`，需包含可写 `intermediate`/`output` 子目录）；
  - `CHEMISTRY_HARNESS_LOG_LEVEL`：stderr 日志级别（默认 `INFO`）。

### 启动依赖梳理

```
mcp_server/__main__.py
  └─ mcp_server/server.py（mcp.server.mcpserver.MCPServer、pydantic）
       ├─ harness.config / harness.logging_config / harness.serialization
       ├─ adapters.chemdraw（仅公共模型/异常/策略；ErrorCode）
       └─ tools
            ├─ tools.chemdraw_tools → adapters.chemdraw.macos.MacOSAppleScriptAdapter
            │    （导入模块常量，不执行 osascript；工具调用时才访问 /Applications/ChemDraw 22.0.0.app）
            └─ tools.rdkit_tools → adapters.rdkit（导入时 try-import rdkit，缺失时降级为不可用）
```

- 运行时外部依赖：Python 3.11+、`mcp 2.3.0`、`pydantic`；ChemDraw 工具需要 macOS 与 ChemDraw 22；RDKit 工具需要 `rdkit`。
- 启动时不会创建工作区目录；若 workspace 目录不存在，写文件类工具会返回 `parent_not_found`（工作流入口会调用 `ensure_workspace_dirs` 创建）。

## 5. 客户端配置要求

### 通用配置结构（适用于采用 `mcpServers` 约定的客户端）

示例文件：[`examples/mcp_stdio_config.json`](../examples/mcp_stdio_config.json)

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

通用调整项：

1. `command`：改为本机 `which python3` 的绝对路径（或虚拟环境解释器）；不要依赖客户端继承的模糊 PATH。
2. `args`：固定 `["-m", "mcp_server"]`。
3. `cwd`：项目根目录（若客户端支持该字段）；不支持时设置 `env.PYTHONPATH` 为项目根目录。
4. `env`：可附加 `CHEMISTRY_HARNESS_WORKSPACE`、`CHEMISTRY_HARNESS_LOG_LEVEL`。
5. 合并而非覆盖：如果客户端已有其他服务器，将 `chemistry-harness` 条目加入其 `mcpServers`。

### 不同 MCP Client 的配置差异

> 以下路径为各客户端常见默认位置，具体以本机客户端版本文档/界面为准；服务端无需做任何改动。

| 客户端 | 配置文件位置（常见） | 顶层字段 | STDIO 配置要点 |
| --- | --- | --- | --- |
| Qoder | `~/.qoder/mcp.json`（或 MCP 设置界面） | `mcpServers` | 使用通用配置；示例见 `examples/qoder_mcp_config.json`；在 MCP 面板重载 |
| Claude Desktop | macOS：`~/Library/Application Support/Claude/claude_desktop_config.json` | `mcpServers` | 仅支持本地 STDIO 配置（桌面版）；完全复用通用 JSON，重启应用生效 |
| Cursor | 项目 `.cursor/mcp.json` 或全局 `~/.cursor/mcp.json` | `mcpServers` | 使用通用配置；可在 Cursor MCP 面板验证工具列表 |
| VS Code（MCP 扩展/Agent 模式） | 工作区 `.vscode/mcp.json` | `servers`（非 `mcpServers`） | 每个条目增加 `"type": "stdio"`，字段为 `command`/`args`/`env`；`cwd` 支持情况以版本为准，必要时用 `PYTHONPATH` |
| 其他通用 MCP Client / SDK | 由客户端自行配置 | 视客户端 | 只要能以子进程启动并读写 STDIO 即可；SDK 侧等价于 `StdioServerParameters(command=..., args=["-m","mcp_server"], env={...}, cwd=...)` |

VS Code 示例（仅展示结构差异）：

```json
{
  "servers": {
    "chemistry-harness": {
      "type": "stdio",
      "command": "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3",
      "args": ["-m", "mcp_server"],
      "env": {
        "PYTHONPATH": "/Users/grace/Desktop/chemistry-harness-integration"
      }
    }
  }
}
```

## 6. 当前架构中可能存在的客户端耦合与风险

1. **运行时代码无 Agent/客户端耦合**：没有客户端专用分支、User-Agent 判断、专用协议字段或专用输出格式。
2. **文档/示例层的偏向（非业务逻辑）**：此前示例与指南以 Qoder 为主；现已补充通用 `examples/mcp_stdio_config.json` 与本文档，Qoder 示例保留为兼容参考。
3. **传输方式偏单一**：`mcp_server/server.py:main()` 固定 `server.run(transport="stdio")`，只支持本地 STDIO；远程客户端无法直接接入（未来 HTTP 评估见第 7 节）。
4. **进程内状态与多客户端共享**：
   - `ChemDrawToolset._handles` 与 `document_token` 映射保存在服务进程内存中，未按 MCP session 隔离；STDIO 模式下通常“一个客户端一个服务进程”，问题不突出；若未来一个服务进程服务多个客户端（HTTP/多 session），令牌可能跨会话可见，需要在会话结束时清理或按 session 存储；
   - 多个客户端若同时连接同一台机器上的 ChemDraw，会共享同一个 GUI 应用（前台窗口、选区、当前文档）和同一个 workspace（`CHEMISTRY_HARNESS_WORKSPACE`）；并发执行 ChemDraw 操作可能相互干扰，写同名输出时默认 `overwrite=false` 会报 `output_exists`；
   - RDKit 工具相对无状态，但输出文件同样受 shared workspace 约束。
5. **平台依赖而非 Agent 依赖**：ChemDraw 工具绑定 macOS + ChemDraw 22；RDKit 工具跨平台。客户端运行位置必须能通过子进程访问服务端所在机器（STDIO 即同机）。
6. **启动路径依赖**：依赖项目根目录可被 Python 导入（`cwd` 或 `PYTHONPATH`），以及 Python 解释器绝对路径；这是部署配置项，可在客户端配置中解决，不需要改服务端。
7. **资源与超时**：ChemDraw 工具可能耗时数秒（激活窗口、读取选区），部分客户端默认工具超时较短时需要客户端侧调大超时；服务端自身按命令设置超时并返回结构化错误。

## 7. 未来 Streamable HTTP 传输评估（本次不实现）

当前 `mcp 2.3.0` 的 `MCPServer` 已内置 HTTP 传输支持，实测可用 API：

```python
server.run(transport="streamable-http", host="127.0.0.1", port=8000, ...)
# 或
starlette_app = server.streamable_http_app(streamable_http_path="/mcp", json_response=False, stateless_http=False, ...)
# 或
await server.run_streamable_http_async(host="127.0.0.1", port=8000, streamable_http_path="/mcp", ...)
```

环境已安装 `uvicorn 0.58.0`、`starlette 1.10.0`（由 mcp 依赖带入，建议未来显式写入 `requirements.txt`）。

### 需要修改的范围

| 范围 | 具体改动 | 是否需要改业务功能 |
| --- | --- | --- |
| 启动入口 | 为 `mcp_server/__main__.py` 增加传输方式选择（如 `--transport {stdio,streamable-http}`、`--host`、`--port`、`--path`），默认保持 `stdio` 兼容现有客户端 | 否 |
| 服务创建 | `create_server()` 已返回 `MCPServer`，可直接复用；如需从环境变量读取配置，在 `main()` 解析即可 | 否 |
| 认证与访问控制 | 配置 `MCPServer(auth=..., token_verifier=...)`、Bearer/OAuth 或前置反向代理鉴权；设置 `transport_security` 限制 Host/Origin；默认仅监听 `127.0.0.1`，不要裸露公网 | 否（属于部署/安全层） |
| 会话与令牌状态 | 当前 `chemdraw.document_token` 在进程内全局字典；多 HTTP session 场景需按 MCP session/context 隔离，至少在连接断开/会话过期时安全关闭并清理该会话令牌，或在单会话限制下明确返回并发错误 | 不改变工具语义，但需调整 Tools 状态管理（中等） |
| 并发控制 | 对 ChemDraw 操作加进程级互斥锁/串行队列（GUI 单选区、单前台窗口）；限制 `max_sessions`、单 worker 运行；HTTP 下并发调用同一文档需被拒绝或排队；RDKit 调用避免阻塞事件循环 | 需增加并发/锁策略（中等） |
| 工作区与文件并发 | 多客户端共享 workspace 时要求输出使用唯一路径；默认禁止覆盖已存在文件；可选为每个会话/租户分配独立 `CHEMISTRY_HARNESS_WORKSPACE` | 否 |
| 测试 | 新增 HTTP 传输的初始化、list_tools、call_tool、session 隔离、认证拒绝等测试；保留现有 STDIO 测试 | 否 |
| 依赖与文档 | 显式列出 `uvicorn`/`starlette`；补充远程部署、TLS/反向代理、健康检查、防火墙说明 | 否 |

### 结论

- 传输层接入成本低：`MCPServer` 已具备 Streamable HTTP 能力，`create_server()` 与 15 个工具无需修改即可复用；
- 真正需要设计的是**远程安全与多客户端状态**：认证/授权/传输安全、`document_token` 会话隔离、ChemDraw GUI 操作串行化、单 worker 部署与共享 workspace 并发；
- 现有 STDIO 实现不存在 Agent 框架耦合，不需要为任何特定客户端修改工具逻辑。

## 8. 复现检查命令

```bash
cd /Users/grace/Desktop/chemistry-harness-integration
# 运行时代码客户端引用检查（应无输出）
grep -rniE 'qoder|claude|anthropic|openai|cursor|windsurf|vscode|agent[-_ ]?sdk|langchain|autogen|fastmcp' \
  --include='*.py' mcp_server tools adapters harness workflows

# MCP STDIO 协议测试（握手、15 工具列表与 Schema、成功/失败调用）
python3 -m unittest tests.mcp.test_mcp_server -v

# 跨 cwd 通用启动验证（示例）
cd /tmp
PYTHONPATH=/Users/grace/Desktop/chemistry-harness-integration \
  CHEMISTRY_HARNESS_WORKSPACE=/tmp/chem_harness_check \
  python3 -c "import mcp_server; print('import ok')"
```
