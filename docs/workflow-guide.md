# 端到端工作流指南：`chemdraw_to_3d_workflow`

工作流把 ChemDraw 中的结构导出为 SMILES，经 RDKit 生成三维构象并执行 MMFF 力场优化，最终导出经过验证的 SDF，同时生成包含每一步输入、输出、起止时间、耗时、状态与错误的任务报告。

## 1. 入口

- Python：`workflows.chemdraw_to_3d.run_chemdraw_to_3d_workflow(...)`
- CLI：`python3 -m workflows.chemdraw_to_3d --input <cdxml> [options]`
- 工作流只通过 Tools 层（`ChemDrawToolset` / `RDKitToolset`）调用 Adapter，不直接写 AppleScript 或 RDKit 代码。

### 参数

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `input_path`（CLI `--input`，必填） | — | workspace 内的 CDXML 输入路径（相对路径按项目根目录解析） |
| `output_path`（CLI `--output`） | `workspace/output/chemdraw_to_3d_<runid>.sdf` | 最终输出 SDF 路径 |
| `seed`（CLI `--seed`） | `42` | ETKDG 随机种子，可复现 |
| `force_field`（CLI `--force-field`） | `MMFF94` | `MMFF94` 或 `MMFF94s` |
| `max_iterations`（CLI `--max-iterations`） | `200` | MMFF 最大迭代次数 |
| `overwrite`（CLI `--overwrite`） | `False` | 是否允许覆盖已有输出与报告（仍受 workspace 安全策略约束） |
| `component_index`（CLI `--component-index`） | `None` | 多组分 SMILES 时只选择第 N 个组分（按 `.` 分隔，从 0 开始）；默认全部组分 |
| `report_path`（CLI `--report`） | `<output_stem>_report.json`（与输出同目录） | 报告 JSON 路径 |
| `workspace_root` / `chemdraw_tools` / `rdkit_tools` | 默认指向项目 workspace 与真实 Tools | 便于测试/自定义注入 |

### 使用示例

```bash
cd /Users/grace/Desktop/chemistry-harness-integration

# 默认参数，完整运行
python3 -m workflows.chemdraw_to_3d \
  --input workspace/input/chemdraw_test_input.cdxml \
  --output workspace/output/my_result.sdf

# 指定力场、迭代次数与种子，并覆盖已有输出
python3 -m workflows.chemdraw_to_3d \
  --input workspace/input/chemdraw_test_input.cdxml \
  --output workspace/output/my_result.sdf \
  --seed 42 --force-field MMFF94s --max-iterations 1000 --overwrite

# 多组分样本只取第一个组分做 3D 优化
python3 -m workflows.chemdraw_to_3d \
  --input workspace/input/chemdraw_test_input.cdxml \
  --output workspace/output/component0.sdf --component-index 0
```

CLI 会把完整报告 JSON 打印到 stdout；成功退出码 `0`，失败退出码 `1`。

Python 调用：

```python
from workflows import run_chemdraw_to_3d_workflow

report = run_chemdraw_to_3d_workflow(
    "workspace/input/chemdraw_test_input.cdxml",
    "workspace/output/result.sdf",
    seed=42,
    force_field="MMFF94",
    max_iterations=200,
)
print(report["success"], report["report_path"])
```

## 2. 执行步骤

共 13 个受记录的步骤（`PLANNED_STEPS`）：

| # | 步骤名 | 调用工具/动作 | 说明 |
| --- | --- | --- | --- |
| 1 | `check_chemdraw_availability` | `chemdraw_check_availability` | 检查 ChemDraw 可用性；不可用则终止 |
| 2 | `check_rdkit_availability` | `RDKitToolset.check_availability` | 检查 RDKit 可用性；不可用则终止 |
| 3 | `open_document` | `chemdraw_open_document` | 打开 CDXML，保存受管 `document_token` |
| 4 | `select_all` | `chemdraw_select_all` | 选中全部结构 |
| 5 | `read_selection` | `chemdraw_read_selection` | 读取选区 SMILES 等属性 |
| 6 | `validate_smiles` | 工作流内部校验 | 校验 SMILES 非空；按 `component_index` 选择组分 |
| 7 | `rdkit_parse_smiles` | `rdkit_parse_smiles` | RDKit 解析并确认结构合法 |
| 8 | `rdkit_get_molecule_info` | `rdkit_get_molecule_info` | 获取分子式、分子量、原子/键数等基础信息 |
| 9 | `rdkit_generate_3d_conformer` | `rdkit_generate_3d_conformer` | ETKDGv3 生成 3D，写入 `intermediate/chemdraw_to_3d_<runid>_3d.sdf` |
| 10 | `rdkit_optimize_conformer` | `rdkit_optimize_conformer` | MMFF94/MMFF94s 优化，写入 `intermediate/chemdraw_to_3d_<runid>_optimized.sdf` |
| 11 | `rdkit_export_sdf` | `rdkit_export_molecule` | 导出最终 SDF，写入 `molecule_id`、`SMILES`、`force_field`、`optimization_status`、`optimization_energy_kcal_mol` 等属性 |
| 12 | `verify_output` | `rdkit_read_molecule` + 校验 | 验证输出存在、非空、不等于输入、输入 SHA 未变，并能重新解析且含 3D 坐标与必要属性 |
| 13 | `close_document` | `chemdraw_close_document` | 在 `finally` 中安全关闭本轮打开的受管文档 |

失败与安全策略：

- 任一步骤失败（返回 `success=false`、校验失败或抛出未预期异常），后续步骤不再执行，在报告中标记为 `skipped`（`tool`、`input`、`output` 为 `null`，`error` 为 `null`）；
- 已打开的受管文档一定尝试关闭，即使流程提前失败；关闭成功后令牌释放；
- 不覆盖原始输入：输入文件在流程前后计算 SHA-256 并在 `verify_output` 校验，若流程期间发生变化则步骤失败；
- 输出与报告写入仍遵循 `WorkspacePolicy`（仅 `intermediate`/`output` 可写、默认不覆盖、禁止写入 `input`）。

## 3. 任务报告

返回值为 Python 字典，同时写入 `report_path`（UTF-8 JSON）。主要字段：

```json
{
  "workflow": "chemdraw_to_3d_workflow",
  "run_id": "<时间戳>_<随机串>",
  "success": true,
  "input_path": "/.../workspace/...",
  "output_path": "/.../workspace/output/result.sdf",
  "parameters": {
    "seed": 42,
    "force_field": "MMFF94",
    "max_iterations": 200,
    "overwrite": false,
    "component_index": null
  },
  "started_at": "...",
  "finished_at": "...",
  "duration_ms": 4700.0,
  "steps": [
    {
      "name": "open_document",
      "status": "success",
      "tool": "chemdraw_open_document",
      "input": {"path": "..."},
      "output": {"success": true, "data": {}, "metadata": {}},
      "started_at": "...",
      "ended_at": "...",
      "duration_ms": 1361.0,
      "error": null
    }
  ],
  "result": {
    "chemdraw_availability": {},
    "rdkit_availability": {},
    "selection": {"smiles": "..."},
    "molecule_info": {},
    "conformer": {},
    "optimization": {},
    "export": {},
    "verification": {
      "reparsed_successfully": true,
      "has_3d_coords": true,
      "properties": {}
    },
    "input_unchanged": true,
    "input_sha256": "...",
    "output_size_bytes": 20472,
    "output_sha256": "..."
  },
  "error": null,
  "report_path": "/.../result_report.json"
}
```

- 步骤状态：`success` / `failed` / `skipped`；
- `report["error"]`：首个失败步骤的错误信息（`code`、`category`、`message`、`retryable`、`details`），全部成功时为 `null`；
- 即使流程失败，仍会尝试写入报告（例如 `success=false`、失败步骤的错误与已执行步骤记录）。

## 4. 输出位置

- 输入：`workspace/input/`（只读）或用户提供的 workspace 内路径；
- 中间产物：`workspace/intermediate/chemdraw_to_3d_<runid>_3d.sdf`、`workspace/intermediate/chemdraw_to_3d_<runid>_optimized.sdf`；
- 最终输出：`--output` 指定路径（默认 `workspace/output/chemdraw_to_3d_<runid>.sdf`）；
- 报告：默认与输出同目录的 `<output_stem>_report.json`。

## 5. 真实运行结果（样本文件）

对 `workspace/input/chemdraw_test_input.cdxml`（5 组分样本）使用默认参数（seed=42、MMFF94、max_iterations=200）真实运行：

- 总耗时约 4.7 秒，13 个步骤全部成功；
- 5 组分合并 SMILES 共 235 原子 / 245 键（加氢后），分子式 `C110H95Cl10N5O15`，分子量约 `2081.52`；
- MMFF94 在 200 次迭代内**未收敛**：`status="not_converged"`、`converged=false`、`status_code=1`、能量约 `376.859 kcal/mol`（如实记录，不伪造收敛）；
- 输出 SDF 20,472 字节，1 条记录，重新解析成功，`has_3d_coords=true`，属性包含 `molecule_id`、`SMILES`、`MolecularFormula`、`force_field=MMFF94`、`optimization_status=not_converged`、`optimization_energy_kcal_mol`；
- 原始输入与副本 SHA-256 均保持不变；
- 证据文件保留在 `workspace/output/workflow_it_result.sdf` 与 `workspace/output/workflow_it_result_report.json`。

> 提示：多组分样本结构较大，默认 200 次迭代容易未收敛。可增大 `--max-iterations`（如 1000），或使用 `--component-index N` 对单个组分生成 3D 与优化；未收敛属于 `success=true` 的有效流程结果，但 SDF 与报告会明确标记 `not_converged`。

## 6. 已知限制

- RDKit `ForceField.Minimize` 不暴露实际迭代次数，`optimization.iterations` 为 `null`；可通过 `status_code`（0=收敛，1=达到上限）、`converged`、`max_iterations` 判断；
- 某些元素/结构不被 MMFF 支持时，`rdkit_optimize_conformer` 步骤失败并返回 `CAPABILITY_NOT_SUPPORTED` / `mmff_params_unavailable`，后续步骤标记 `skipped`，工作流 `success=false`，不会伪造优化结果；
- ChemDraw 不可用时流程在第 1 步失败并跳过所有依赖步骤；
- 工作流一次处理一个输入 CDXML；批量任务可循环调用或通过 `component_index` 拆分。

## 7. 测试

```bash
python3 -m unittest tests.workflows.test_workflow -v
```

- 真实集成测试：需要 ChemDraw 与 RDKit 可用（不可用则跳过），使用 `workspace/intermediate/` 测试副本运行完整流程并校验报告、SDF、属性与输入不变；
- 单元测试：注入 Fake Tools 验证失败后停止依赖步骤、已打开文档安全关闭、报告仍落盘；ChemDraw 不可用时全部后续步骤 `skipped`；CLI `--help` 无 `RuntimeWarning`。
