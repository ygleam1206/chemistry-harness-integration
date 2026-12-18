"""RDKit 标准工具（面向 Agent 的纯 JSON 接口）。

跨工具分子传递使用明确的文件引用（workspace 内的 .mol/.sdf 路径），
不返回 RDKit Mol 对象或临时对象地址。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.chemdraw import AdapterResult
from adapters.rdkit import RDKitAdapter
from harness.config import get_workspace_root
from harness.serialization import result_to_dict


class RDKitToolset:
    """RDKit Tools 集合。"""

    TOOL_NAMES: tuple[str, ...] = (
        "rdkit_parse_smiles",
        "rdkit_read_molecule",
        "rdkit_get_molecule_info",
        "rdkit_convert_molecule",
        "rdkit_generate_3d_conformer",
        "rdkit_optimize_conformer",
        "rdkit_export_molecule",
    )

    def __init__(
        self,
        adapter: RDKitAdapter | None = None,
        workspace_root: Path | str | None = None,
    ) -> None:
        self.adapter = adapter or RDKitAdapter(
            workspace_root=workspace_root or get_workspace_root()
        )

    def check_availability(self) -> dict[str, Any]:
        """RDKit 可用性检查（供工作流与内部调用；不改变 Adapter 能力声明）。"""
        return self._serialize(
            self.adapter.check_availability(),
            "rdkit_check_availability",
        )

    def parse_smiles(self, smiles: str) -> dict[str, Any]:
        return self._serialize(
            self.adapter.parse_smiles(smiles),
            "rdkit_parse_smiles",
        )

    def read_molecule(
        self,
        input_path: str,
        record_index: int = 0,
        all_records: bool = False,
    ) -> dict[str, Any]:
        if all_records:
            result = self.adapter.read_molecules(input_path)
        else:
            result = self.adapter.read_molecule(input_path, record_index=record_index)
        return self._serialize(result, "rdkit_read_molecule")

    def get_molecule_info(
        self,
        smiles: str | None = None,
        input_path: str | None = None,
        record_index: int = 0,
    ) -> dict[str, Any]:
        return self._serialize(
            self.adapter.get_molecule_info(
                smiles=smiles,
                input_path=input_path,
                record_index=record_index,
            ),
            "rdkit_get_molecule_info",
        )

    def convert_molecule(
        self,
        input_path: str | None = None,
        smiles: str | None = None,
        output_path: str | None = None,
        output_format: str | None = None,
        record_index: int = 0,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> dict[str, Any]:
        return self._serialize(
            self.adapter.convert_molecule(
                smiles=smiles,
                input_path=input_path,
                record_index=record_index,
                output_path=output_path,
                output_format=output_format,
                overwrite=overwrite,
                molecule_id=molecule_id,
            ),
            "rdkit_convert_molecule",
        )

    def generate_3d_conformer(
        self,
        smiles: str | None = None,
        input_path: str | None = None,
        seed: int = 42,
        output_path: str | None = None,
        output_format: str | None = None,
        record_index: int = 0,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> dict[str, Any]:
        return self._serialize(
            self.adapter.generate_3d_conformer(
                smiles=smiles,
                input_path=input_path,
                record_index=record_index,
                seed=seed,
                output_path=output_path,
                output_format=output_format,
                overwrite=overwrite,
                molecule_id=molecule_id,
            ),
            "rdkit_generate_3d_conformer",
        )

    def optimize_conformer(
        self,
        input_path: str,
        output_path: str | None = None,
        output_format: str | None = None,
        force_field: str = "MMFF94",
        max_iterations: int = 200,
        record_index: int = 0,
        overwrite: bool = False,
        molecule_id: str | None = None,
    ) -> dict[str, Any]:
        return self._serialize(
            self.adapter.optimize_conformer(
                input_path,
                output_path=output_path,
                output_format=output_format,
                force_field=force_field,
                max_iterations=max_iterations,
                record_index=record_index,
                overwrite=overwrite,
                molecule_id=molecule_id,
            ),
            "rdkit_optimize_conformer",
        )

    def export_molecule(
        self,
        output_path: str,
        smiles: str | None = None,
        input_path: str | None = None,
        record_index: int = 0,
        output_format: str | None = None,
        overwrite: bool = False,
        molecule_id: str | None = None,
        force_field: str | None = None,
        optimization_status: str | None = None,
        energy: float | None = None,
    ) -> dict[str, Any]:
        return self._serialize(
            self.adapter.export_molecule(
                output_path,
                smiles=smiles,
                input_path=input_path,
                record_index=record_index,
                output_format=output_format,
                overwrite=overwrite,
                molecule_id=molecule_id,
                force_field=force_field,
                optimization_status=optimization_status,
                energy=energy,
            ),
            "rdkit_export_molecule",
        )

    @staticmethod
    def _serialize(result: AdapterResult[Any], tool_name: str) -> dict[str, Any]:
        return result_to_dict(result, tool_name=tool_name)
