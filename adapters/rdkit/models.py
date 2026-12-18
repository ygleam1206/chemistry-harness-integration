"""RDKit Adapter 公共数据模型（仅包含纯 Python 可序列化数据）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from adapters.chemdraw.models import ExportedFile


@dataclass(frozen=True)
class RDKitAvailabilityInfo:
    """RDKit 可用性与能力清单。"""

    available: bool
    version: str | None
    capabilities: tuple[str, ...]
    reason: str | None = None


@dataclass(frozen=True)
class MoleculeInfo:
    """分子基础信息与规范化表示。"""

    molecule_id: str
    canonical_smiles: str
    molecular_formula: str
    molecular_weight: float
    exact_mass: float
    atom_count: int
    heavy_atom_count: int
    bond_count: int
    has_3d_coords: bool
    source: str
    source_path: str | None = None
    record_index: int | None = None
    record_count: int = 1
    properties: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MoleculeCollection:
    """SDF 等可含多条记录文件的读取结果。"""

    source_path: str
    record_count: int
    records: tuple[MoleculeInfo, ...]
    invalid_record_indices: tuple[int, ...] = ()


@dataclass(frozen=True)
class ConversionResult:
    """结构转换结果：规范化 SMILES 与可选导出文件。"""

    molecule_info: MoleculeInfo
    canonical_smiles: str
    exported_file: ExportedFile | None = None


@dataclass(frozen=True)
class ConformerResult:
    """三维构象生成结果。"""

    molecule_id: str
    canonical_smiles: str
    molecular_formula: str
    molecular_weight: float
    seed: int
    method: str
    conformer_id: int
    num_atoms: int
    num_heavy_atoms: int
    num_bonds: int
    hydrogens_added: bool
    has_3d_coords: bool
    status: str
    output_path: str | None = None
    exported_file: ExportedFile | None = None


@dataclass(frozen=True)
class OptimizationResult:
    """MMFF 力场优化结果。

    注：RDKit ForceField.Minimize 不暴露实际迭代次数，iterations 保持 None，
    同时返回 status_code（0=收敛，1=达到迭代上限）与 max_iterations。
    """

    molecule_id: str
    canonical_smiles: str
    molecular_formula: str
    force_field: str
    supported: bool
    status: str
    converged: bool
    initial_energy: float | None
    energy: float | None
    energy_unit: str
    status_code: int | None
    iterations: int | None
    max_iterations: int
    output_path: str | None = None
    exported_file: ExportedFile | None = None
