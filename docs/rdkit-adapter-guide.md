# RDKit Adapter 使用指南

RDKit Adapter 提供独立于 ChemDraw 的分子解析、读取、结构转换、三维构象生成、MMFF 力场优化与文件导出能力。它复用 ChemDraw Adapter 的公共结果模型、异常基类、稳定错误码与 `WorkspacePolicy`，不修改既有 ChemDraw 契约。

## 1. 模块位置

| 文件 | 职责 |
| --- | --- |
| `adapters/rdkit/adapter.py` | `RDKitAdapter` 实现与可选 RDKit 导入降级 |
| `adapters/rdkit/models.py` | `RDKitAvailabilityInfo`、`MoleculeInfo`、`MoleculeCollection`、`ConversionResult`、`ConformerResult`、`OptimizationResult` |
| `adapters/rdkit/exceptions.py` | `MoleculeParseError`、`ConformerGenerationError`、`ForceFieldUnsupportedError`、`ForceFieldOptimizationError` |
| `adapters/rdkit/__init__.py` | 包导出 |

默认 workspace 为项目下 `workspace/`，可在构造时传入 `workspace_root`（测试使用临时目录）。所有公共方法返回 `AdapterResult`，不会把 RDKit `Mol` 等对象暴露给调用方。

## 2. 可用性检查

```python
from adapters.rdkit import RDKitAdapter

adapter = RDKitAdapter()
result = adapter.check_availability()
# success=True; data=RDKitAvailabilityInfo(available, version, capabilities, reason)
```

- 仅执行最小 SMILES 解析探测，不生成构象或优化；
- RDKit 未安装时返回 `success=True, data.available=False, reason="rdkit_not_installed"`，并在其他方法中返回 `APPLICATION_UNAVAILABLE`；
- 声明能力：`parse_smiles`、`read_mol`、`read_sdf`、`get_molecule_info`、`convert_smiles`、`export.mol`、`export.sdf`、`conformer.generate_3d`、`optimize.mmff94`、`optimize.mmff94s`。

## 3. 公共方法

| 方法 | 说明 |
| --- | --- |
| `parse_smiles(smiles)` | 解析 SMILES，返回规范化 SMILES、分子式、分子量、精确质量、原子数、重原子数、键数、`has_3d_coords`、`molecule_id` |
| `read_molecule(input_path, record_index=0)` | 读取 `.mol`（仅 `record_index=0`）或 `.sdf` 指定记录；返回 `MoleculeInfo` 与 SDF 属性 |
| `read_molecules(input_path)` | 读取 `.mol` 或 `.sdf` 全部记录；返回 `MoleculeCollection`，无效记录索引记录在 `invalid_record_indices`；全部无效时报错 |
| `get_molecule_info(smiles=None, input_path=None, record_index=0)` | `smiles` 与 `input_path` 二选一，返回 `MoleculeInfo` |
| `convert_molecule(smiles=None, input_path=None, record_index=0, output_path=None, output_format=None, overwrite=False, molecule_id=None)` | 规范化结构并可选导出 `.mol` / `.sdf` |
| `generate_3d_conformer(smiles=None, input_path=None, record_index=0, seed=42, output_path=None, output_format=None, overwrite=False, molecule_id=None)` | ETKDGv3 三维构象生成，可选导出文件 |
| `optimize_conformer(input_path, *, output_path=None, output_format=None, force_field="MMFF94", max_iterations=200, record_index=0, overwrite=False, molecule_id=None)` | 对含三维坐标的分子文件执行 MMFF 优化，可选导出文件 |
| `export_molecule(output_path, *, smiles=None, input_path=None, record_index=0, output_format=None, overwrite=False, molecule_id=None, force_field=None, optimization_status=None, energy=None)` | 将 SMILES 或分子文件导出为 `.mol` / `.sdf`，写入分子标识、SMILES、分子式及可选优化属性 |

### 输入来源规则

- `smiles` 与 `input_path` 必须且只能提供一个；同时提供返回 `ADAPTER_ERROR` / `reason=ambiguous_source`，都未提供返回 `reason=missing_source`。
- 仅支持读取 `.mol` 与 `.sdf`；其他扩展名返回 `UNSUPPORTED_FORMAT`。
- SMILES 为空返回 `empty_smiles`；无法解析返回 `MoleculeParseError`、`reason=invalid_smiles`。

## 4. 三维构象生成

- 默认使用 RDKit `ETKDGv3`，`params.randomSeed = seed`（整数范围 `0 .. 2^31-1`，否则 `reason=invalid_seed`）；
- 输入无显式氢时自动 `Chem.AddHs`，返回 `hydrogens_added=True`；
- 首次嵌入失败时回退 `ETKDGv3 + useRandomCoords=True` 并标记 `method="ETKDGv3+random_coords"`；仍失败则返回 `ConformerGenerationError`、`reason=embedding_failed`；
- 相同分子与相同 seed 可复现坐标（测试 `test_generate_3d_conformer_with_seed_is_reproducible` 验证）；
- 输出的 SDF/MOL 属性包含 `molecule_id`、`SMILES`、`MolecularFormula`、`conformer_seed`、`conformer_method`。

## 5. MMFF 优化

- 仅接受 `MMFF94` 或 `MMFF94s`（大小写不敏感），其他值返回 `reason=invalid_force_field`；
- `max_iterations` 必须为正整数，否则 `reason=invalid_max_iterations`；
- 输入必须已有三维构象，否则返回 `ForceFieldOptimizationError`、`reason=no_3d_conformer`；
- 离子或常见小分子（如乙醇、盐类）可被 MMFF 支持；某些元素（如有机锡 `CC[Sn](CC)(CC)CC`、`[Hg]`、`[Pd]` 等）不被 MMFF 参数化支持：
  - `AllChem.MMFFHasAllMoleculeParams(mol)` 为 False 时返回失败，错误码 `CAPABILITY_NOT_SUPPORTED`、类别 `ForceFieldUnsupportedError`、`reason=mmff_params_unavailable`；
  - 明确不写输出文件、不伪造能量或成功状态；
- 使用 `AllChem.MMFFGetMoleculeProperties`、`AllChem.MMFFGetMoleculeForceField`、`ff.CalcEnergy()`、`ff.Minimize(maxIts=max_iterations)`；
- 状态定义：
  - `status_code == 0`：`converged=True`、`status="optimized"`；
  - `status_code == 1`：达到迭代上限未收敛，`converged=False`、`status="not_converged"`（流程仍可继续，但结果如实标注）；
- RDKit `ForceField.Minimize` 不返回实际迭代次数，因此 `iterations` 固定为 `None`，同时返回 `status_code`、`max_iterations` 与是否收敛；
- 导出属性包含：`molecule_id`、`SMILES`、`MolecularFormula`、`force_field`、`optimization_status`、`optimization_energy_kcal_mol`（成功时，单位 kcal/mol）、`optimization_converged`、`optimization_max_iterations`、`mmff_status_code`。

## 6. 导出与属性

- 支持 `.mol` 与 `.sdf`，`output_format` 省略时按扩展名推断；扩展名与格式不一致返回 `UNSUPPORTED_FORMAT`；
- 写入前经 `WorkspacePolicy.resolve_for_write` 校验（源路径也参与检查，禁止覆盖输入源）；
- 写入后由 Adapter 重新解析校验（MOL 用 `MolFromMolFile`，SDF 用 `SDMolSupplier` 至少 1 条有效记录），返回 `ExportedFile(path, format, size_bytes, sha256, validated=True, validation_summary)`；
- MOL 格式仅通过标题行保留分子标识（不包含 SD 属性块）；SDF 保留完整属性。MOL 重新读取时 `properties={}`，`molecule_id` 取自标题行。

## 7. 错误与错误码

| 场景 | `error.code` | `error.category` | `details.reason` |
| --- | --- | --- | --- |
| SMILES 为空 / 非法 | `ADAPTER_ERROR` | `MoleculeParseError` | `empty_smiles` / `invalid_smiles` |
| 文件不存在 | `FILE_OPERATION` | `FileOperationError` | `not_found` |
| 非法扩展名或格式 | `UNSUPPORTED_FORMAT` | `UnsupportedFormatError` | 视场景 |
| workspace 越界 / input 写入 / 覆盖源文件 | `WORKSPACE_VIOLATION` | `WorkspaceViolationError` | `outside_workspace` / `not_writable_directory` / `input_read_only` / `source_overwrite_forbidden` |
| 输出已存在且未允许覆盖 | `FILE_OPERATION` | `FileOperationError` | `output_exists` |
| 非法 seed / 力场 / 迭代次数 | `ADAPTER_ERROR` | `MoleculeParseError` / `ConformerGenerationError` / `AdapterError` | `invalid_seed` / `invalid_force_field` / `invalid_max_iterations` |
| 无三维构象 | `ADAPTER_ERROR` | `ForceFieldOptimizationError` | `no_3d_conformer` |
| 力场不支持 | `CAPABILITY_NOT_SUPPORTED` | `ForceFieldUnsupportedError` | `mmff_params_unavailable` / `mmff_properties_unavailable` |
| RDKit 未安装 | `APPLICATION_UNAVAILABLE` | `ApplicationUnavailableError` | `rdkit_not_installed` |

## 8. 测试

```bash
python3 -m unittest tests.adapter.rdkit.test_rdkit_adapter -v
```

覆盖：可用性、SMILES 正反例、MOL/SDF 单/多条读取、属性保留、ETKDG 与种子复现、MMFF94/MMFF94s 成功、未收敛如实报告、不支持元素明确失败、无 3D / 非法参数、workspace 安全策略、JSON 可序列化。
