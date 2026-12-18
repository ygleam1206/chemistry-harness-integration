"""RDKit Adapter：分子解析、结构转换、三维构象生成与 MMFF 力场优化。

本模块复用 ChemDraw Adapter 已定义的 AdapterResult、稳定错误码、异常基类与
WorkspacePolicy，不重复实现通用结果与路径安全逻辑。所有公共方法返回纯数据模型，
不返回 RDKit Mol 对象。
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from adapters.chemdraw.base import WorkspacePolicy, validate_output_extension
from adapters.chemdraw.exceptions import (
    AdapterError,
    ApplicationUnavailableError,
    FileOperationError,
    UnsupportedFormatError,
)
from adapters.chemdraw.models import (
    AdapterResult,
    ExportedFile,
    Format,
    OperationMetadata,
)

from .exceptions import (
    ConformerGenerationError,
    ForceFieldOptimizationError,
    ForceFieldUnsupportedError,
    MoleculeParseError,
)
from .models import (
    ConformerResult,
    ConversionResult,
    MoleculeCollection,
    MoleculeInfo,
    OptimizationResult,
    RDKitAvailabilityInfo,
)

try:  # pragma: no cover - 环境未安装 RDKit 时走降级路径
    import rdkit as _rdkit
    from rdkit import Chem
    from rdkit.Chem import AllChem, Descriptors, rdMolDescriptors

    _RDKIT_VERSION = getattr(_rdkit, "__version__", "unknown")
    _RDKIT_IMPORT_ERROR: str | None = None
except Exception as exc:  # pragma: no cover
    Chem = None  # type: ignore[assignment]
    AllChem = None  # type: ignore[assignment]
    Descriptors = None  # type: ignore[assignment]
    rdMolDescriptors = None  # type: ignore[assignment]
    _RDKIT_VERSION = None
    _RDKIT_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

RDKIT_CAPABILITIES: tuple[str, ...] = (
    "parse_smiles",
    "read_mol",
    "read_sdf",
    "get_molecule_info",
    "convert_smiles",
    "export.mol",
    "export.sdf",
    "conformer.generate_3d",
    "optimize.mmff94",
    "optimize.mmff94s",
)

_ALLOWED_FORCE_FIELDS = {
    "mmff94": "MMFF94",
    "mmff94s": "MMFF94s",
}
_ALLOWED_EXPORT_FORMATS = {Format.MOL, Format.SDF}


@dataclass(frozen=True)
class _LoadedMol:
    mol: Any
    source: str
    source_path: Path | None
    record_index: int
    record_count: int


class RDKitAdapter:
    """独立 RDKit Adapter（复用 ChemDraw Adapter 的公共结果与路径安全策略）。"""

    def __init__(self, workspace_root: Path | str | None = None) -> None:
        root = Path(workspace_root) if workspace_root is not None else Path(__file__).resolve().parents[2] / "workspace"
        self._workspace = WorkspacePolicy(root)

    # ------------------------------------------------------------------
    # 公共接口
    # ------------------------------------------------------------------

    def check_availability(self) -> AdapterResult[RDKitAvailabilityInfo]:
        operation = "check_availability"
        started = time.perf_counter()
        try:
            if _RDKIT_IMPORT_ERROR is not None:
                data = RDKitAvailabilityInfo(
                    available=False,
                    version=None,
                    capabilities=RDKIT_CAPABILITIES,
                    reason="rdkit_not_installed",
                )
                return self._ok(operation, started, data, None, [])

            # 轻量只读验证：解析一个最小分子，不执行构象生成或优化。
            probe = Chem.MolFromSmiles("C")
            if probe is None:
                raise AdapterError(
                    "RDKit 可用但基础解析探测失败",
                    details={"reason": "rdkit_probe_failed"},
                )
            data = RDKitAvailabilityInfo(
                available=True,
                version=_RDKIT_VERSION,
                capabilities=RDKIT_CAPABILITIES,
                reason=None,
            )
            return self._ok(operation, started, data, None, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, None, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "RDKit 可用性检查发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, None, [])

    def parse_smiles(self, smiles: str) -> AdapterResult[MoleculeInfo]:
        operation = "parse_smiles"
        started = time.perf_counter()
        try:
            self._require_rdkit()
            if not isinstance(smiles, str) or not smiles.strip():
                raise MoleculeParseError(
                    "SMILES 不能为空",
                    details={"reason": "empty_smiles"},
                )
            mol = Chem.MolFromSmiles(smiles.strip())
            if mol is None or mol.GetNumAtoms() == 0:
                raise MoleculeParseError(
                    "无法解析 SMILES",
                    details={"reason": "invalid_smiles", "smiles": smiles},
                )
            info = self._build_info(
                mol,
                source="smiles",
                source_path=None,
                record_index=None,
                record_count=1,
            )
            return self._ok(operation, started, info, None, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, None, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "解析 SMILES 发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, None, [])

    def read_molecule(
        self,
        input_path: Path | str,
        record_index: int = 0,
    ) -> AdapterResult[MoleculeInfo]:
        operation = "read_molecule"
        started = time.perf_counter()
        target: str | None = str(input_path)
        try:
            self._require_rdkit()
            resolved = self._workspace.resolve_for_open(input_path)
            target = str(resolved)
            fmt = self._infer_input_format(resolved)
            if not isinstance(record_index, int) or isinstance(record_index, bool) or record_index < 0:
                raise AdapterError(
                    "record_index 必须是非负整数",
                    details={"reason": "invalid_record_index", "record_index": record_index},
                )
            mol, count = self._read_file_record(resolved, fmt, record_index)
            info = self._build_info(
                mol,
                source="file",
                source_path=resolved,
                record_index=record_index,
                record_count=count,
            )
            return self._ok(operation, started, info, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "读取分子文件发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def read_molecules(self, input_path: Path | str) -> AdapterResult[MoleculeCollection]:
        operation = "read_molecules"
        started = time.perf_counter()
        target: str | None = str(input_path)
        try:
            self._require_rdkit()
            resolved = self._workspace.resolve_for_open(input_path)
            target = str(resolved)
            fmt = self._infer_input_format(resolved)
            if fmt is Format.MOL:
                mol, count = self._read_file_record(resolved, fmt, 0)
                records = (
                    self._build_info(
                        mol,
                        source="file",
                        source_path=resolved,
                        record_index=0,
                        record_count=count,
                    ),
                )
                collection = MoleculeCollection(
                    source_path=str(resolved),
                    record_count=count,
                    records=records,
                    invalid_record_indices=(),
                )
                return self._ok(operation, started, collection, target, [])

            supplier, count = self._make_sdf_supplier(resolved)
            records: list[MoleculeInfo] = []
            invalid: list[int] = []
            for idx in range(count):
                mol = supplier[idx]
                if mol is None:
                    invalid.append(idx)
                    continue
                records.append(
                    self._build_info(
                        mol,
                        source="file",
                        source_path=resolved,
                        record_index=idx,
                        record_count=count,
                    )
                )
            if not records:
                raise MoleculeParseError(
                    "SDF 文件中没有可解析的分子记录",
                    details={
                        "reason": "no_valid_sdf_records",
                        "record_count": count,
                        "invalid_record_indices": invalid,
                    },
                )
            collection = MoleculeCollection(
                source_path=str(resolved),
                record_count=count,
                records=tuple(records),
                invalid_record_indices=tuple(invalid),
            )
            return self._ok(operation, started, collection, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "读取多条分子记录发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def get_molecule_info(
        self,
        *,
        smiles: str | None = None,
        input_path: Path | str | None = None,
        record_index: int = 0,
    ) -> AdapterResult[MoleculeInfo]:
        operation = "get_molecule_info"
        started = time.perf_counter()
        target: str | None = str(input_path) if input_path is not None else None
        try:
            self._require_rdkit()
            loaded = self._load_source(smiles=smiles, input_path=input_path, record_index=record_index)
            info = self._build_info(
                loaded.mol,
                source=loaded.source,
                source_path=loaded.source_path,
                record_index=loaded.record_index if loaded.source == "file" else None,
                record_count=loaded.record_count,
            )
            target = str(loaded.source_path) if loaded.source_path else None
            return self._ok(operation, started, info, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "获取分子信息发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def convert_molecule(
        self,
        *,
        smiles: str | None = None,
        input_path: Path | str | None = None,
        record_index: int = 0,
        output_path: Path | str | None = None,
        output_format: str | Format | None = None,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> AdapterResult[ConversionResult]:
        operation = "convert_molecule"
        started = time.perf_counter()
        target: str | None = str(output_path) if output_path is not None else None
        try:
            self._require_rdkit()
            loaded = self._load_source(smiles=smiles, input_path=input_path, record_index=record_index)
            canonical = self._canonical_smiles(loaded.mol)
            mol_id = self._resolve_molecule_id(loaded.mol, canonical, molecule_id)
            info = self._build_info(
                loaded.mol,
                source=loaded.source,
                source_path=loaded.source_path,
                record_index=loaded.record_index if loaded.source == "file" else None,
                record_count=loaded.record_count,
                molecule_id=mol_id,
            )

            exported: ExportedFile | None = None
            if output_path is None:
                if output_format is not None:
                    raise AdapterError(
                        "未提供 output_path 时不能指定 output_format",
                        details={"reason": "output_path_required"},
                    )
            else:
                resolved_output, fmt = self._resolve_write_target(
                    output_path=output_path,
                    output_format=output_format,
                    source_path=loaded.source_path,
                    overwrite=overwrite,
                )
                target = str(resolved_output)
                mol = Chem.Mol(loaded.mol)
                formula = rdMolDescriptors.CalcMolFormula(mol)
                self._apply_properties(
                    mol,
                    molecule_id=mol_id,
                    canonical_smiles=canonical,
                    molecular_formula=formula,
                )
                exported = self._write_and_validate(
                    mol,
                    resolved_output,
                    fmt,
                )

            result = ConversionResult(
                molecule_info=info,
                canonical_smiles=canonical,
                exported_file=exported,
            )
            if target is None and loaded.source_path is not None:
                target = str(loaded.source_path)
            return self._ok(operation, started, result, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "转换分子结构发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def generate_3d_conformer(
        self,
        *,
        smiles: str | None = None,
        input_path: Path | str | None = None,
        record_index: int = 0,
        seed: int = 42,
        output_path: Path | str | None = None,
        output_format: str | Format | None = None,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> AdapterResult[ConformerResult]:
        operation = "generate_3d_conformer"
        started = time.perf_counter()
        target: str | None = str(output_path) if output_path is not None else None
        try:
            self._require_rdkit()
            if not isinstance(seed, int) or isinstance(seed, bool) or not (0 <= seed <= 2**31 - 1):
                raise ConformerGenerationError(
                    "随机种子必须是 0 到 2^31-1 之间的整数",
                    details={"reason": "invalid_seed", "seed": seed},
                )
            loaded = self._load_source(smiles=smiles, input_path=input_path, record_index=record_index)
            original_mol = loaded.mol
            canonical = self._canonical_smiles(original_mol)
            mol_id = self._resolve_molecule_id(original_mol, canonical, molecule_id)
            formula = rdMolDescriptors.CalcMolFormula(original_mol)
            molecular_weight = float(Descriptors.MolWt(original_mol))

            mol = Chem.Mol(original_mol)
            has_explicit_h = any(atom.GetAtomicNum() == 1 for atom in mol.GetAtoms())
            hydrogens_added = False
            if not has_explicit_h:
                mol = Chem.AddHs(mol)
                hydrogens_added = True

            method = "ETKDGv3"
            params = AllChem.ETKDGv3()
            params.randomSeed = int(seed)
            cid = AllChem.EmbedMolecule(mol, params)
            if cid == -1:
                method = "ETKDGv3+random_coords"
                params = AllChem.ETKDGv3()
                params.randomSeed = int(seed)
                params.useRandomCoords = True
                cid = AllChem.EmbedMolecule(mol, params)
            if cid == -1:
                raise ConformerGenerationError(
                    "ETKDG 三维构象生成失败",
                    details={
                        "reason": "embedding_failed",
                        "seed": seed,
                        "molecule_id": mol_id,
                    },
                )
            conformer = mol.GetConformer(cid)
            has_3d = bool(conformer.Is3D())
            if not has_3d:
                raise ConformerGenerationError(
                    "生成的构象不是三维坐标",
                    details={"reason": "conformer_not_3d", "seed": seed},
                )

            self._apply_properties(
                mol,
                molecule_id=mol_id,
                canonical_smiles=canonical,
                molecular_formula=formula,
                extra_properties={
                    "conformer_seed": str(seed),
                    "conformer_method": method,
                },
            )

            exported: ExportedFile | None = None
            if output_path is not None:
                resolved_output, fmt = self._resolve_write_target(
                    output_path=output_path,
                    output_format=output_format,
                    source_path=loaded.source_path,
                    overwrite=overwrite,
                )
                target = str(resolved_output)
                exported = self._write_and_validate(mol, resolved_output, fmt)

            result = ConformerResult(
                molecule_id=mol_id,
                canonical_smiles=canonical,
                molecular_formula=formula,
                molecular_weight=molecular_weight,
                seed=int(seed),
                method=method,
                conformer_id=int(cid),
                num_atoms=mol.GetNumAtoms(),
                num_heavy_atoms=mol.GetNumHeavyAtoms(),
                num_bonds=mol.GetNumBonds(),
                hydrogens_added=hydrogens_added,
                has_3d_coords=True,
                status="generated",
                output_path=str(exported.path) if exported else None,
                exported_file=exported,
            )
            if target is None and loaded.source_path is not None:
                target = str(loaded.source_path)
            return self._ok(operation, started, result, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "生成三维构象发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def optimize_conformer(
        self,
        input_path: Path | str,
        *,
        output_path: Path | str | None = None,
        output_format: str | Format | None = None,
        force_field: str = "MMFF94",
        max_iterations: int = 200,
        record_index: int = 0,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> AdapterResult[OptimizationResult]:
        operation = "optimize_conformer"
        started = time.perf_counter()
        target: str | None = str(output_path) if output_path is not None else str(input_path)
        try:
            self._require_rdkit()
            if not isinstance(max_iterations, int) or isinstance(max_iterations, bool) or max_iterations <= 0:
                raise AdapterError(
                    "max_iterations 必须是正整数",
                    details={"reason": "invalid_max_iterations", "max_iterations": max_iterations},
                )
            if not isinstance(force_field, str) or force_field.strip().lower() not in _ALLOWED_FORCE_FIELDS:
                raise AdapterError(
                    "不支持的力场名称；仅支持 MMFF94 与 MMFF94s",
                    details={
                        "reason": "invalid_force_field",
                        "force_field": force_field,
                        "supported_force_fields": list(_ALLOWED_FORCE_FIELDS.values()),
                    },
                )
            ff_name = _ALLOWED_FORCE_FIELDS[force_field.strip().lower()]

            loaded = self._load_source(smiles=None, input_path=input_path, record_index=record_index)
            target = str(loaded.source_path) if loaded.source_path else target
            mol = Chem.Mol(loaded.mol)
            if mol.GetNumConformers() == 0 or not any(conf.Is3D() for conf in mol.GetConformers()):
                raise ForceFieldOptimizationError(
                    "MMFF 优化需要三维构象；请先生成三维构象并保存为文件",
                    details={"reason": "no_3d_conformer"},
                )

            has_explicit_h = any(atom.GetAtomicNum() == 1 for atom in mol.GetAtoms())
            if not has_explicit_h:
                mol = Chem.AddHs(mol, addCoords=True)
            conf_id = mol.GetConformer().GetId()
            canonical = self._canonical_smiles(mol)
            mol_id = self._resolve_molecule_id(mol, canonical, molecule_id)
            formula = rdMolDescriptors.CalcMolFormula(mol)

            if not AllChem.MMFFHasAllMoleculeParams(mol):
                raise ForceFieldUnsupportedError(
                    "该分子不被 MMFF 力场支持，未执行优化",
                    details={
                        "reason": "mmff_params_unavailable",
                        "force_field": ff_name,
                        "molecule_id": mol_id,
                    },
                )
            props = AllChem.MMFFGetMoleculeProperties(mol, mmffVariant=ff_name)
            if props is None:
                raise ForceFieldUnsupportedError(
                    "无法为分子获取 MMFF 力场参数",
                    details={
                        "reason": "mmff_properties_unavailable",
                        "force_field": ff_name,
                        "molecule_id": mol_id,
                    },
                )
            ff = AllChem.MMFFGetMoleculeForceField(mol, props, confId=conf_id)
            if ff is None:
                raise ForceFieldOptimizationError(
                    "无法创建 MMFF 力场对象",
                    details={
                        "reason": "force_field_creation_failed",
                        "force_field": ff_name,
                    },
                )
            initial_energy = float(ff.CalcEnergy())
            status_code = int(ff.Minimize(maxIts=max_iterations))
            energy = float(ff.CalcEnergy())
            converged = status_code == 0
            status = "optimized" if converged else "not_converged"
            # RDKit ForceField.Minimize 不返回实际迭代次数，不能伪造；保留 None。

            exported: ExportedFile | None = None
            if output_path is not None:
                resolved_output, fmt = self._resolve_write_target(
                    output_path=output_path,
                    output_format=output_format,
                    source_path=loaded.source_path,
                    overwrite=overwrite,
                )
                target = str(resolved_output)
                self._apply_properties(
                    mol,
                    molecule_id=mol_id,
                    canonical_smiles=canonical,
                    molecular_formula=formula,
                    force_field=ff_name,
                    optimization_status=status,
                    energy=energy,
                    extra_properties={
                        "optimization_converged": str(converged).lower(),
                        "optimization_max_iterations": str(max_iterations),
                        "mmff_status_code": str(status_code),
                    },
                )
                exported = self._write_and_validate(mol, resolved_output, fmt)

            result = OptimizationResult(
                molecule_id=mol_id,
                canonical_smiles=canonical,
                molecular_formula=formula,
                force_field=ff_name,
                supported=True,
                status=status,
                converged=converged,
                initial_energy=initial_energy,
                energy=energy,
                energy_unit="kcal/mol",
                status_code=status_code,
                iterations=None,
                max_iterations=max_iterations,
                output_path=str(exported.path) if exported else None,
                exported_file=exported,
            )
            return self._ok(operation, started, result, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "MMFF 优化发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    def export_molecule(
        self,
        output_path: Path | str,
        *,
        smiles: str | None = None,
        input_path: Path | str | None = None,
        record_index: int = 0,
        output_format: str | Format | None = None,
        overwrite: bool = False,
        molecule_id: str | None = None,
        force_field: str | None = None,
        optimization_status: str | None = None,
        energy: float | None = None,
    ) -> AdapterResult[ExportedFile]:
        operation = "export_molecule"
        started = time.perf_counter()
        target: str | None = str(output_path)
        try:
            self._require_rdkit()
            loaded = self._load_source(smiles=smiles, input_path=input_path, record_index=record_index)
            resolved_output, fmt = self._resolve_write_target(
                output_path=output_path,
                output_format=output_format,
                source_path=loaded.source_path,
                overwrite=overwrite,
            )
            target = str(resolved_output)
            mol = Chem.Mol(loaded.mol)
            canonical = self._canonical_smiles(mol)
            mol_id = self._resolve_molecule_id(mol, canonical, molecule_id)
            formula = rdMolDescriptors.CalcMolFormula(mol)
            self._apply_properties(
                mol,
                molecule_id=mol_id,
                canonical_smiles=canonical,
                molecular_formula=formula,
                force_field=force_field,
                optimization_status=optimization_status,
                energy=energy,
            )
            exported = self._write_and_validate(mol, resolved_output, fmt)
            return self._ok(operation, started, exported, target, [])
        except AdapterError as exc:
            return self._fail(operation, started, exc, target, [])
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "导出分子文件发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target, [])

    # ------------------------------------------------------------------
    # 结果与内部辅助
    # ------------------------------------------------------------------

    @staticmethod
    def _ok(
        operation: str,
        started: float,
        data: object,
        target_path: str | None,
        warnings: list[str],
    ) -> AdapterResult:
        metadata = OperationMetadata(
            operation=operation,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            target_path=target_path,
            warnings=tuple(warnings),
        )
        return AdapterResult.ok(data, metadata)  # type: ignore[arg-type]

    @staticmethod
    def _fail(
        operation: str,
        started: float,
        error: AdapterError,
        target_path: str | None,
        warnings: list[str],
    ) -> AdapterResult:
        metadata = OperationMetadata(
            operation=operation,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            target_path=target_path,
            warnings=tuple(warnings),
        )
        return AdapterResult.fail(error.to_info(), metadata)  # type: ignore[arg-type]

    @staticmethod
    def _require_rdkit() -> None:
        if _RDKIT_IMPORT_ERROR is not None or Chem is None:
            raise ApplicationUnavailableError(
                "RDKit 未安装或无法导入",
                details={"reason": "rdkit_not_installed", "import_error": _RDKIT_IMPORT_ERROR},
            )

    def _infer_input_format(self, path: Path) -> Format:
        suffix = path.suffix.lower()
        if suffix == ".mol":
            return Format.MOL
        if suffix == ".sdf":
            return Format.SDF
        raise UnsupportedFormatError(
            "RDKit Adapter 仅支持读取 .mol 与 .sdf 文件",
            details={"actual_suffix": suffix, "supported_suffixes": [".mol", ".sdf"]},
        )

    def _make_sdf_supplier(self, path: Path) -> tuple[Any, int]:
        try:
            supplier = Chem.SDMolSupplier(str(path), removeHs=False, sanitize=True)
            count = len(supplier)
        except Exception as exc:  # noqa: BLE001
            raise MoleculeParseError(
                "无法读取 SDF 文件",
                details={"reason": "sdf_read_failed", "exception_type": type(exc).__name__},
            ) from exc
        if count <= 0:
            raise MoleculeParseError(
                "SDF 文件中没有分子记录",
                details={"reason": "empty_sdf", "path": str(path)},
            )
        return supplier, count

    def _read_file_record(self, path: Path, fmt: Format, record_index: int) -> tuple[Any, int]:
        if fmt is Format.MOL:
            if record_index != 0:
                raise AdapterError(
                    "MOL 文件只包含一条记录，record_index 必须为 0",
                    details={"reason": "invalid_record_index", "record_index": record_index},
                )
            try:
                mol = Chem.MolFromMolFile(str(path), removeHs=False, sanitize=True)
            except Exception as exc:  # noqa: BLE001
                raise MoleculeParseError(
                    "无法读取 MOL 文件",
                    details={"reason": "mol_read_failed", "exception_type": type(exc).__name__},
                ) from exc
            if mol is None:
                raise MoleculeParseError(
                    "MOL 文件无法解析为有效分子",
                    details={"reason": "invalid_mol_file", "path": str(path)},
                )
            return mol, 1

        supplier, count = self._make_sdf_supplier(path)
        if record_index >= count:
            raise AdapterError(
                "record_index 超出 SDF 记录数量范围",
                details={
                    "reason": "record_index_out_of_range",
                    "record_index": record_index,
                    "record_count": count,
                },
            )
        mol = supplier[record_index]
        if mol is None:
            raise MoleculeParseError(
                "SDF 指定记录无法解析为有效分子",
                details={
                    "reason": "invalid_sdf_record",
                    "record_index": record_index,
                    "record_count": count,
                },
            )
        return mol, count

    def _load_source(
        self,
        *,
        smiles: str | None,
        input_path: Path | str | None,
        record_index: int = 0,
    ) -> _LoadedMol:
        if smiles is not None and input_path is not None:
            raise AdapterError(
                "smiles 与 input_path 只能提供一个",
                details={"reason": "ambiguous_source"},
            )
        if smiles is None and input_path is None:
            raise AdapterError(
                "必须提供 smiles 或 input_path 之一",
                details={"reason": "missing_source"},
            )
        if smiles is not None:
            if not isinstance(smiles, str) or not smiles.strip():
                raise MoleculeParseError("SMILES 不能为空", details={"reason": "empty_smiles"})
            mol = Chem.MolFromSmiles(smiles.strip())
            if mol is None or mol.GetNumAtoms() == 0:
                raise MoleculeParseError(
                    "无法解析 SMILES",
                    details={"reason": "invalid_smiles", "smiles": smiles},
                )
            return _LoadedMol(
                mol=mol,
                source="smiles",
                source_path=None,
                record_index=0,
                record_count=1,
            )

        assert input_path is not None
        resolved = self._workspace.resolve_for_open(input_path)
        fmt = self._infer_input_format(resolved)
        if not isinstance(record_index, int) or isinstance(record_index, bool) or record_index < 0:
            raise AdapterError(
                "record_index 必须是非负整数",
                details={"reason": "invalid_record_index", "record_index": record_index},
            )
        mol, count = self._read_file_record(resolved, fmt, record_index)
        return _LoadedMol(
            mol=mol,
            source="file",
            source_path=resolved,
            record_index=record_index,
            record_count=count,
        )

    @staticmethod
    def _canonical_smiles(mol: Any) -> str:
        try:
            cleaned = Chem.RemoveHs(Chem.Mol(mol))
        except Exception:  # noqa: BLE001
            cleaned = mol
        try:
            return Chem.MolToSmiles(cleaned, canonical=True, isomericSmiles=True)
        except Exception as exc:  # noqa: BLE001
            raise MoleculeParseError(
                "无法生成规范化 SMILES",
                details={"reason": "canonical_smiles_failed", "exception_type": type(exc).__name__},
            ) from exc

    @staticmethod
    def _molecule_properties(mol: Any) -> dict[str, str]:
        try:
            return {str(name): str(mol.GetProp(name)) for name in mol.GetPropNames()}
        except Exception:  # noqa: BLE001
            return {}

    def _resolve_molecule_id(self, mol: Any, canonical: str, override: str | None) -> str:
        if override is not None:
            if not isinstance(override, str) or not override.strip():
                raise AdapterError(
                    "molecule_id 必须是非空字符串",
                    details={"reason": "invalid_molecule_id"},
                )
            return override.strip()
        props = self._molecule_properties(mol)
        existing = props.get("molecule_id")
        if existing:
            return existing
        # _Name 属于 RDKit 私有属性，不在 GetPropNames() 默认结果中；MOL 文件仅通过
        # 标题行保留分子名称，因此需要单独读取。
        title: str | None = None
        try:
            if mol.HasProp("_Name"):
                title = mol.GetProp("_Name")
        except Exception:  # noqa: BLE001
            title = None
        if title and title.strip():
            return title.strip()
        digest = hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:10]
        return f"mol-{digest}"

    def _build_info(
        self,
        mol: Any,
        *,
        source: str,
        source_path: Path | None,
        record_index: int | None,
        record_count: int,
        molecule_id: str | None = None,
    ) -> MoleculeInfo:
        canonical = self._canonical_smiles(mol)
        mol_id = self._resolve_molecule_id(mol, canonical, molecule_id)
        try:
            formula = rdMolDescriptors.CalcMolFormula(mol)
            molecular_weight = float(Descriptors.MolWt(mol))
            exact_mass = float(Descriptors.ExactMolWt(mol))
        except Exception as exc:  # noqa: BLE001
            raise MoleculeParseError(
                "无法计算分子基础信息",
                details={"reason": "descriptor_failed", "exception_type": type(exc).__name__},
            ) from exc
        has_3d = any(bool(conf.Is3D()) for conf in mol.GetConformers())
        return MoleculeInfo(
            molecule_id=mol_id,
            canonical_smiles=canonical,
            molecular_formula=formula,
            molecular_weight=molecular_weight,
            exact_mass=exact_mass,
            atom_count=mol.GetNumAtoms(),
            heavy_atom_count=mol.GetNumHeavyAtoms(),
            bond_count=mol.GetNumBonds(),
            has_3d_coords=has_3d,
            source=source,
            source_path=str(source_path) if source_path is not None else None,
            record_index=record_index,
            record_count=record_count,
            properties=self._molecule_properties(mol),
        )

    def _resolve_export_format(
        self,
        output_path: Path,
        output_format: str | Format | None,
    ) -> Format:
        if output_format is None:
            suffix = output_path.suffix.lower()
            inferred = {
                ".mol": Format.MOL,
                ".sdf": Format.SDF,
            }.get(suffix)
            if inferred is None:
                raise UnsupportedFormatError(
                    "RDKit 导出仅支持 .mol 与 .sdf",
                    details={
                        "reason": "unsupported_export_extension",
                        "actual_suffix": suffix,
                        "supported_formats": ["mol", "sdf"],
                    },
                )
            fmt = inferred
        else:
            raw = output_format.value if isinstance(output_format, Format) else str(output_format).strip().lower()
            try:
                fmt = Format(raw)
            except ValueError as exc:
                raise UnsupportedFormatError(
                    "RDKit 导出仅支持 mol 与 sdf",
                    details={"format": raw, "supported_formats": ["mol", "sdf"]},
                ) from exc
            if fmt not in _ALLOWED_EXPORT_FORMATS:
                raise UnsupportedFormatError(
                    "RDKit Adapter 不支持该导出格式",
                    details={"format": fmt.value, "supported_formats": ["mol", "sdf"]},
                )
        validate_output_extension(output_path, fmt)
        return fmt

    def _resolve_write_target(
        self,
        *,
        output_path: Path | str,
        output_format: str | Format | None,
        source_path: Path | None,
        overwrite: bool,
    ) -> tuple[Path, Format]:
        resolved = self._workspace.resolve_for_write(
            output_path,
            source_path=source_path,
            overwrite=overwrite,
        )
        fmt = self._resolve_export_format(resolved, output_format)
        return resolved, fmt

    @staticmethod
    def _apply_properties(
        mol: Any,
        *,
        molecule_id: str,
        canonical_smiles: str,
        molecular_formula: str,
        force_field: str | None = None,
        optimization_status: str | None = None,
        energy: float | None = None,
        extra_properties: dict[str, str] | None = None,
    ) -> None:
        mol.SetProp("_Name", molecule_id)
        mol.SetProp("molecule_id", molecule_id)
        mol.SetProp("SMILES", canonical_smiles)
        mol.SetProp("MolecularFormula", molecular_formula)
        if force_field is not None:
            mol.SetProp("force_field", force_field)
        if optimization_status is not None:
            mol.SetProp("optimization_status", optimization_status)
        if energy is not None:
            mol.SetProp("optimization_energy_kcal_mol", f"{energy:.8f}")
        if extra_properties:
            for key, value in extra_properties.items():
                mol.SetProp(str(key), str(value))

    def _write_molecule_file(self, mol: Any, path: Path, fmt: Format) -> None:
        try:
            if fmt is Format.MOL:
                Chem.MolToMolFile(mol, str(path))
            elif fmt is Format.SDF:
                writer = Chem.SDWriter(str(path))
                try:
                    writer.write(mol)
                finally:
                    writer.close()
            else:  # pragma: no cover - 已在格式解析阶段拒绝
                raise UnsupportedFormatError(
                    "RDKit 导出仅支持 mol 与 sdf",
                    details={"format": fmt.value},
                )
        except AdapterError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FileOperationError(
                "写入分子文件失败",
                details={"reason": "write_failed", "exception_type": type(exc).__name__},
            ) from exc

    def _validate_export_file(self, path: Path, fmt: Format) -> dict[str, object]:
        summary: dict[str, object] = {
            "valid": False,
            "format": fmt.value,
            "exists": path.exists(),
        }
        if not path.exists() or not path.is_file():
            summary["reason"] = "file_missing"
            return summary
        size = path.stat().st_size
        summary["size_bytes"] = size
        if size <= 0:
            summary["reason"] = "file_empty"
            return summary
        try:
            if fmt is Format.MOL:
                mol = Chem.MolFromMolFile(str(path), removeHs=False, sanitize=True)
                if mol is None:
                    summary["reason"] = "mol_parse_failed"
                    return summary
                summary["atom_count"] = mol.GetNumAtoms()
                summary["bond_count"] = mol.GetNumBonds()
                summary["has_3d_coords"] = any(conf.Is3D() for conf in mol.GetConformers())
                summary["valid"] = True
                return summary
            if fmt is Format.SDF:
                supplier = Chem.SDMolSupplier(str(path), removeHs=False, sanitize=True)
                total = len(supplier)
                valid_count = sum(1 for item in supplier if item is not None)
                summary["record_count"] = total
                summary["valid_record_count"] = valid_count
                if total >= 1 and valid_count >= 1:
                    summary["valid"] = True
                else:
                    summary["reason"] = "sdf_parse_failed"
                return summary
        except Exception as exc:  # noqa: BLE001
            summary["reason"] = f"parse_error: {type(exc).__name__}"
            return summary
        summary["reason"] = "unsupported_format"
        return summary

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _write_and_validate(self, mol: Any, path: Path, fmt: Format) -> ExportedFile:
        self._write_molecule_file(mol, path, fmt)
        validation = self._validate_export_file(path, fmt)
        if not validation.get("valid", False):
            raise FileOperationError(
                "导出分子文件校验失败",
                details={
                    "reason": "export_validation_failed",
                    "format": fmt.value,
                    "validation": validation,
                },
            )
        return ExportedFile(
            path=path,
            format=fmt,
            size_bytes=path.stat().st_size,
            sha256=self._sha256_file(path),
            validated=True,
            validation_summary=validation,
        )
