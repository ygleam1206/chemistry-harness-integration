# MOE 集成状态与环境检查记录

检查日期：2026-12-17  
目标机器：macOS（当前开发环境）

## 1. 环境检查结果

| 检查项 | 命令 / 路径 | 结果 |
| --- | --- | --- |
| `/Applications` 中的科研软件 | `ls /Applications` | 仅有 `ChemDraw 22.0.0.app`、`ChemOffice+.app`，无 MOE / Schrödinger / BIOVIA 应用 |
| 常见安装目录 | `/opt/schrodinger*`、`/Applications/Schrodinger*`、`/Applications/MOE*` | 均不存在 |
| 命令行入口 | `which moe`、`which svl` | 不存在（不在 `PATH` 中） |
| 下载目录 | `~/Downloads/Moe` | 仅存在未完成的下载文件 `MOE 2020.zip.baiduyun.p.downloading`、`MOE 2024.zip.baiduyun.p.downloading` 以及 `MOE 2024安装教程.mp4`，不是已安装软件 |
| 授权 / License | 未发现可用 MOE 授权或授权服务器配置 | 无法验证 |
| 官方接口 | 本机无 MOE 安装文档、SVL 运行时或命令行工具可检查 | 无法验证 |

## 2. 结论

当前机器**未安装可用的 MOE**，也没有可验证的授权与官方自动化接口。因此：

- 不实现 MOE Adapter，不注册任何 MOE 工具；
- 不使用 RDKit 或其他工具冒充 MOE 的计算结果；
- 不根据 Windows 示例或安装教程推断 macOS 上的官方支持方式；
- ChemDraw + RDKit 的最小可用链路不受影响，已独立完成并通过验收测试。

## 3. 未来真实集成的前置条件

在实现 MOE Adapter 之前，需要先在目标机器上确认以下事实（优先依据官方文档与实际安装验证）：

1. MOE 已安装且获得有效授权；
2. 官方支持目标平台（macOS / Linux / Windows）及对应的自动化入口：
   - 命令行批处理 / 无界面运行方式；
   - SVL 脚本执行方式（如 `moe -s`、SVL socket 或其他官方接口）；
   - 文件输入输出格式（`.mdb`、`.mol`、`.sdf` 等）；
3. 版本号、安装路径、可执行文件位置与许可证配置方式；
4. 可用的最小验证样例：读取一个结构文件并输出可解析结果。

## 4. 预留接口边界（设计草案，尚未实现）

后续可沿用现有分层新增 `adapters/moe/`，不修改已有 ChemDraw/RDKit 契约：

- `MoeAdapter`（或等价命名）建议能力：
  - `check_availability()`：返回安装、版本、授权与可响应状态；
  - `load_molecule(input_path)` / `run_svl(script_path, input_path, output_path)`；
  - `export_molecule(output_path, format)`，复用 `WorkspacePolicy`、`AdapterResult` 与既有错误码；
- Tools 层建议新增工具（当前**未注册**）：
  - `moe_check_availability`
  - `moe_run_svl`
  - `moe_convert_molecule`
  - `moe_export_molecule`
- MCP Server 在 MOE Adapter 通过真实验证后再注册上述工具，并补充集成测试；在此之前不向 Agent 暴露 MOE 能力，避免产生虚假能力声明。

## 5. 当前交付边界

- 已实现并验证：ChemDraw macOS Adapter（M4-B）、RDKit Adapter、统一 Tools 层、MCP Server（STDIO）、`chemdraw_to_3d_workflow` 端到端工作流。
- 未实现：MOE Adapter 与 MOE Tools（原因：本机未安装且无授权/接口可验证）。
