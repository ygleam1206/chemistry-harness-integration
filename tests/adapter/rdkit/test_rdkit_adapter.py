"""RDKit Adapter 单元测试。

使用临时 workspace 目录隔离测试文件，不触碰项目 workspace/input。
若环境未安装 RDKit，则跳过并明确说明。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw import ErrorCode, Format
from adapters.rdkit import RDKitAdapter
from harness.serialization import to_jsonable


class RDKitAdapterTests(unittest.TestCase):
    adapter: RDKitAdapter

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="rdkit_adapter_test_")
        cls.root = Path(cls._tmp.name).resolve()
        for name in ("input", "intermediate", "output"):
            (cls.root / name).mkdir(parents=True, exist_ok=True)
        cls.adapter = RDKitAdapter(workspace_root=cls.root)
        availability = cls.adapter.check_availability()
        if not availability.success or availability.data is None or not availability.data.available:
            cls._tmp.cleanup()
            raise unittest.SkipTest(f"RDKit 当前不可用，已跳过：{availability.error}")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def setUp(self) -> None:
        self.case_dir = Path(tempfile.mkdtemp(dir=self.root / "intermediate"))
        self.out_dir = Path(tempfile.mkdtemp(dir=self.root / "output"))

    # ------------------------------------------------------------------
    # 可用性与解析
    # ------------------------------------------------------------------

    def test_check_availability_reports_version_and_capabilities(self) -> None:
        result = self.adapter.check_availability()
        self.assertTrue(result.success)
        self.assertIsNone(result.error)
        assert result.data is not None
        self.assertTrue(result.data.available)
        self.assertIsNotNone(result.data.version)
        for cap in (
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
        ):
            self.assertIn(cap, result.data.capabilities)
        self.assertEqual(result.metadata.operation, "check_availability")

    def test_parse_smiles_valid_returns_basic_info(self) -> None:
        result = self.adapter.parse_smiles("OCC")
        self.assertTrue(result.success)
        self.assertIsNone(result.error)
        assert result.data is not None
        self.assertEqual(result.data.canonical_smiles, "CCO")
        self.assertEqual(result.data.molecular_formula, "C2H6O")
        self.assertAlmostEqual(result.data.molecular_weight, 46.069, places=2)
        self.assertAlmostEqual(result.data.exact_mass, 46.0419, places=3)
        self.assertEqual(result.data.atom_count, 3)
        self.assertEqual(result.data.heavy_atom_count, 3)
        self.assertEqual(result.data.bond_count, 2)
        self.assertFalse(result.data.has_3d_coords)
        self.assertEqual(result.data.source, "smiles")
        self.assertTrue(result.data.molecule_id)
        self.assertEqual(result.metadata.operation, "parse_smiles")

    def test_parse_smiles_invalid_and_empty_are_explicit_failures(self) -> None:
        invalid = self.adapter.parse_smiles("not_a_smiles")
        self.assertFalse(invalid.success)
        self.assertIsNone(invalid.data)
        assert invalid.error is not None
        self.assertEqual(invalid.error.code, ErrorCode.ADAPTER_ERROR)
        self.assertEqual(invalid.error.category, "MoleculeParseError")
        self.assertEqual(invalid.error.details.get("reason"), "invalid_smiles")

        empty = self.adapter.parse_smiles("   ")
        self.assertFalse(empty.success)
        assert empty.error is not None
        self.assertEqual(empty.error.details.get("reason"), "empty_smiles")

    # ------------------------------------------------------------------
    # 转换与读取
    # ------------------------------------------------------------------

    def test_convert_smiles_exports_mol_with_properties(self) -> None:
        out = self.case_dir / "ethanol.mol"
        result = self.adapter.convert_molecule(
            smiles="OCC",
            output_path=out,
            molecule_id="ethanol-test",
        )
        self.assertTrue(result.success, msg=str(result.error))
        assert result.data is not None
        self.assertEqual(result.data.canonical_smiles, "CCO")
        self.assertIsNotNone(result.data.exported_file)
        assert result.data.exported_file is not None
        self.assertEqual(result.data.exported_file.format, Format.MOL)
        self.assertTrue(result.data.exported_file.validated)
        self.assertEqual(result.data.exported_file.sha256.__len__(), 64)
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 0)

        read_back = self.adapter.read_molecule(out)
        self.assertTrue(read_back.success, msg=str(read_back.error))
        assert read_back.data is not None
        self.assertEqual(read_back.data.molecule_id, "ethanol-test")
        self.assertEqual(read_back.data.canonical_smiles, "CCO")
        self.assertEqual(read_back.data.molecular_formula, "C2H6O")
        self.assertEqual(read_back.data.source, "file")
        self.assertEqual(read_back.data.record_count, 1)
        # MOL 格式不支持 SD 属性块，仅通过标题行保留分子标识。
        self.assertEqual(read_back.data.properties, {})
        self.assertFalse(read_back.data.has_3d_coords)

    def test_export_molecule_writes_optimization_properties_to_sdf(self) -> None:
        out = self.out_dir / "props.sdf"
        result = self.adapter.export_molecule(
            out,
            smiles="CCO",
            molecule_id="ethanol-export",
            force_field="MMFF94",
            optimization_status="optimized",
            energy=-1.234567,
        )
        self.assertTrue(result.success, msg=str(result.error))
        assert result.data is not None
        self.assertEqual(result.data.format, Format.SDF)
        self.assertTrue(result.data.validated)

        info = self.adapter.read_molecule(out)
        self.assertTrue(info.success, msg=str(info.error))
        assert info.data is not None
        props = dict(info.data.properties)
        self.assertEqual(props.get("molecule_id"), "ethanol-export")
        self.assertEqual(props.get("SMILES"), "CCO")
        self.assertEqual(props.get("MolecularFormula"), "C2H6O")
        self.assertEqual(props.get("force_field"), "MMFF94")
        self.assertEqual(props.get("optimization_status"), "optimized")
        self.assertEqual(props.get("optimization_energy_kcal_mol"), "-1.23456700")

    def test_read_molecules_sdf_multi_record_and_mol_single_record(self) -> None:
        sdf_one = self.case_dir / "one.sdf"
        sdf_two = self.case_dir / "two.sdf"
        self.assertTrue(self.adapter.export_molecule(sdf_one, smiles="CCO", molecule_id="ethanol").success)
        self.assertTrue(self.adapter.export_molecule(sdf_two, smiles="C", molecule_id="methane").success)

        combined = self.case_dir / "combined.sdf"
        combined.write_text(
            sdf_one.read_text(encoding="utf-8").rstrip() + "\n" + sdf_two.read_text(encoding="utf-8"),
            encoding="utf-8",
        )

        collection = self.adapter.read_molecules(combined)
        self.assertTrue(collection.success, msg=str(collection.error))
        assert collection.data is not None
        self.assertEqual(collection.data.record_count, 2)
        self.assertEqual(len(collection.data.records), 2)
        self.assertEqual(collection.data.invalid_record_indices, ())
        self.assertEqual(collection.data.records[0].molecule_id, "ethanol")
        self.assertEqual(collection.data.records[1].molecule_id, "methane")
        self.assertEqual(collection.data.records[1].canonical_smiles, "C")

        second = self.adapter.read_molecule(combined, record_index=1)
        self.assertTrue(second.success, msg=str(second.error))
        assert second.data is not None
        self.assertEqual(second.data.canonical_smiles, "C")
        self.assertEqual(second.data.record_index, 1)
        self.assertEqual(second.data.record_count, 2)

        out_of_range = self.adapter.read_molecule(combined, record_index=5)
        self.assertFalse(out_of_range.success)
        assert out_of_range.error is not None
        self.assertEqual(out_of_range.error.details.get("reason"), "record_index_out_of_range")

        mol_single = self.case_dir / "single.mol"
        self.assertTrue(self.adapter.export_molecule(mol_single, smiles="CCO").success)
        mol_bad_index = self.adapter.read_molecule(mol_single, record_index=1)
        self.assertFalse(mol_bad_index.success)
        assert mol_bad_index.error is not None
        self.assertEqual(mol_bad_index.error.details.get("reason"), "invalid_record_index")

        mol_collection = self.adapter.read_molecules(mol_single)
        self.assertTrue(mol_collection.success)
        assert mol_collection.data is not None
        self.assertEqual(mol_collection.data.record_count, 1)
        self.assertEqual(len(mol_collection.data.records), 1)

    def test_read_molecule_rejects_unsupported_and_broken_files(self) -> None:
        cdxml = self.case_dir / "fake.cdxml"
        cdxml.write_text("<cdxml/>", encoding="utf-8")
        unsupported = self.adapter.read_molecule(cdxml)
        self.assertFalse(unsupported.success)
        assert unsupported.error is not None
        self.assertEqual(unsupported.error.code, ErrorCode.UNSUPPORTED_FORMAT)

        broken = self.case_dir / "broken.mol"
        broken.write_text("this is not a molfile\n", encoding="utf-8")
        bad_mol = self.adapter.read_molecule(broken)
        self.assertFalse(bad_mol.success)
        assert bad_mol.error is not None
        self.assertEqual(bad_mol.error.category, "MoleculeParseError")

        empty_sdf = self.case_dir / "empty.sdf"
        empty_sdf.write_text("", encoding="utf-8")
        bad_sdf = self.adapter.read_molecules(empty_sdf)
        self.assertFalse(bad_sdf.success)
        assert bad_sdf.error is not None
        self.assertEqual(bad_sdf.error.category, "MoleculeParseError")

    def test_get_molecule_info_requires_exactly_one_source(self) -> None:
        by_smiles = self.adapter.get_molecule_info(smiles="CCO")
        self.assertTrue(by_smiles.success)
        assert by_smiles.data is not None
        self.assertEqual(by_smiles.data.canonical_smiles, "CCO")

        source = self.case_dir / "src.sdf"
        self.assertTrue(self.adapter.export_molecule(source, smiles="CC", molecule_id="ethane").success)
        by_file = self.adapter.get_molecule_info(input_path=source)
        self.assertTrue(by_file.success)
        assert by_file.data is not None
        self.assertEqual(by_file.data.canonical_smiles, "CC")
        self.assertEqual(by_file.data.source, "file")

        both = self.adapter.get_molecule_info(smiles="CCO", input_path=source)
        self.assertFalse(both.success)
        assert both.error is not None
        self.assertEqual(both.error.details.get("reason"), "ambiguous_source")

        neither = self.adapter.get_molecule_info()
        self.assertFalse(neither.success)
        assert neither.error is not None
        self.assertEqual(neither.error.details.get("reason"), "missing_source")

    # ------------------------------------------------------------------
    # 三维构象
    # ------------------------------------------------------------------

    def test_generate_3d_conformer_with_seed_is_reproducible(self) -> None:
        out1 = self.case_dir / "etoh_3d_a.sdf"
        out2 = self.case_dir / "etoh_3d_b.sdf"
        res1 = self.adapter.generate_3d_conformer(smiles="CCO", seed=42, output_path=out1, molecule_id="ethanol-3d")
        res2 = self.adapter.generate_3d_conformer(smiles="CCO", seed=42, output_path=out2, molecule_id="ethanol-3d")
        for res in (res1, res2):
            self.assertTrue(res.success, msg=str(res.error))
            assert res.data is not None
            self.assertEqual(res.data.status, "generated")
            self.assertTrue(res.data.has_3d_coords)
            self.assertTrue(res.data.hydrogens_added)
            self.assertEqual(res.data.seed, 42)
            self.assertEqual(res.data.method, "ETKDGv3")
            self.assertEqual(res.data.num_heavy_atoms, 3)
            self.assertEqual(res.data.num_atoms, 9)
            self.assertIn(res.data.conformer_id, (0, 1))
            self.assertIsNotNone(res.data.exported_file)
            assert res.data.exported_file is not None
            self.assertTrue(res.data.exported_file.validated)

        info = self.adapter.read_molecule(out1)
        self.assertTrue(info.success)
        assert info.data is not None
        self.assertTrue(info.data.has_3d_coords)
        self.assertEqual(info.data.molecule_id, "ethanol-3d")
        self.assertEqual(info.data.properties.get("conformer_seed"), "42")
        self.assertEqual(info.data.properties.get("conformer_method"), "ETKDGv3")

        # 相同种子两次生成的坐标应一致（可复现）。
        from rdkit import Chem

        mol1 = Chem.SDMolSupplier(str(out1), removeHs=False, sanitize=True)[0]
        mol2 = Chem.SDMolSupplier(str(out2), removeHs=False, sanitize=True)[0]
        self.assertIsNotNone(mol1)
        self.assertIsNotNone(mol2)
        conf1 = mol1.GetConformer()
        conf2 = mol2.GetConformer()
        for idx in range(mol1.GetNumAtoms()):
            p1 = conf1.GetAtomPosition(idx)
            p2 = conf2.GetAtomPosition(idx)
            self.assertAlmostEqual(p1.x, p2.x, places=6)
            self.assertAlmostEqual(p1.y, p2.y, places=6)
            self.assertAlmostEqual(p1.z, p2.z, places=6)

    def test_generate_3d_conformer_rejects_invalid_seed(self) -> None:
        for bad_seed in (-1, 2**31, True):
            result = self.adapter.generate_3d_conformer(smiles="CCO", seed=bad_seed)
            self.assertFalse(result.success, msg=f"seed={bad_seed!r}")
            assert result.error is not None
            self.assertEqual(result.error.details.get("reason"), "invalid_seed")

    # ------------------------------------------------------------------
    # MMFF 优化
    # ------------------------------------------------------------------

    def _make_3d_input(self, smiles: str, name: str, *, seed: int = 42) -> Path:
        path = self.case_dir / name
        result = self.adapter.generate_3d_conformer(smiles=smiles, seed=seed, output_path=path)
        self.assertTrue(result.success, msg=f"3D generation failed for {smiles}: {result.error}")
        return path

    def test_optimize_conformer_mmff94_and_mmff94s(self) -> None:
        input_3d = self._make_3d_input("CCO", "opt_input.sdf")

        for ff_name in ("MMFF94", "MMFF94s"):
            out = self.case_dir / f"opt_{ff_name}.sdf"
            result = self.adapter.optimize_conformer(
                input_3d,
                output_path=out,
                force_field=ff_name,
                max_iterations=500,
            )
            self.assertTrue(result.success, msg=f"{ff_name}: {result.error}")
            self.assertIsNone(result.error)
            assert result.data is not None
            data = result.data
            self.assertEqual(data.force_field, ff_name)
            self.assertTrue(data.supported)
            self.assertEqual(data.energy_unit, "kcal/mol")
            self.assertIsNotNone(data.energy)
            self.assertIsNotNone(data.initial_energy)
            self.assertEqual(data.max_iterations, 500)
            self.assertEqual(data.status_code, 0)
            self.assertTrue(data.converged)
            self.assertEqual(data.status, "optimized")
            # RDKit ForceField.Minimize 不暴露实际迭代次数，不能伪造。
            self.assertIsNone(data.iterations)
            self.assertTrue(out.exists())

            info = self.adapter.read_molecule(out)
            self.assertTrue(info.success, msg=str(info.error))
            assert info.data is not None
            self.assertTrue(info.data.has_3d_coords)
            props = info.data.properties
            self.assertEqual(props.get("force_field"), ff_name)
            self.assertEqual(props.get("optimization_status"), "optimized")
            self.assertIn("optimization_energy_kcal_mol", props)
            self.assertEqual(props.get("optimization_converged"), "true")
            self.assertEqual(props.get("mmff_status_code"), "0")
            self.assertEqual(props.get("optimization_max_iterations"), "500")

    def test_optimize_conformer_not_converged_is_reported_honestly(self) -> None:
        input_3d = self._make_3d_input("CCO", "nc_input.sdf")
        out = self.case_dir / "nc_out.sdf"
        result = self.adapter.optimize_conformer(
            input_3d,
            output_path=out,
            force_field="MMFF94",
            max_iterations=1,
        )
        self.assertTrue(result.success, msg=str(result.error))
        assert result.data is not None
        data = result.data
        self.assertEqual(data.status_code, 1)
        self.assertFalse(data.converged)
        self.assertEqual(data.status, "not_converged")
        self.assertEqual(data.max_iterations, 1)
        self.assertIsNotNone(data.energy)
        info = self.adapter.read_molecule(out)
        self.assertTrue(info.success)
        assert info.data is not None
        self.assertEqual(info.data.properties.get("optimization_status"), "not_converged")
        self.assertEqual(info.data.properties.get("optimization_converged"), "false")
        self.assertEqual(info.data.properties.get("mmff_status_code"), "1")

    def test_optimize_conformer_unsupported_molecule_reports_capability_not_supported(self) -> None:
        # 有机锡化合物不被 MMFF 参数化支持；必须明确报告，不能伪造优化结果。
        input_3d = self._make_3d_input("CC[Sn](CC)(CC)CC", "tin_3d.sdf")
        out = self.case_dir / "tin_opt.sdf"
        result = self.adapter.optimize_conformer(input_3d, output_path=out, force_field="MMFF94")
        self.assertFalse(result.success)
        self.assertIsNone(result.data)
        assert result.error is not None
        self.assertEqual(result.error.code, ErrorCode.CAPABILITY_NOT_SUPPORTED)
        self.assertEqual(result.error.category, "ForceFieldUnsupportedError")
        self.assertEqual(result.error.details.get("reason"), "mmff_params_unavailable")
        self.assertEqual(result.error.details.get("force_field"), "MMFF94")
        self.assertFalse(out.exists(), "不支持的分子不应写出优化结果文件")

    def test_optimize_conformer_requires_3d_input(self) -> None:
        flat = self.case_dir / "flat.sdf"
        self.assertTrue(self.adapter.export_molecule(flat, smiles="CCO").success)
        result = self.adapter.optimize_conformer(flat)
        self.assertFalse(result.success)
        assert result.error is not None
        self.assertEqual(result.error.category, "ForceFieldOptimizationError")
        self.assertEqual(result.error.details.get("reason"), "no_3d_conformer")

    def test_optimize_conformer_validates_force_field_and_iterations(self) -> None:
        input_3d = self._make_3d_input("CCO", "validate_input.sdf")

        bad_ff = self.adapter.optimize_conformer(input_3d, force_field="UFF")
        self.assertFalse(bad_ff.success)
        assert bad_ff.error is not None
        self.assertEqual(bad_ff.error.details.get("reason"), "invalid_force_field")

        bad_iters = self.adapter.optimize_conformer(input_3d, max_iterations=0)
        self.assertFalse(bad_iters.success)
        assert bad_iters.error is not None
        self.assertEqual(bad_iters.error.details.get("reason"), "invalid_max_iterations")

    # ------------------------------------------------------------------
    # 路径安全与覆盖策略
    # ------------------------------------------------------------------

    def test_workspace_policy_blocks_input_outside_and_source_overwrite(self) -> None:
        input_dir = self.root / "input"
        out_in_input = input_dir / "out.mol"
        res = self.adapter.export_molecule(out_in_input, smiles="CCO")
        self.assertFalse(res.success)
        assert res.error is not None
        self.assertEqual(res.error.code, ErrorCode.WORKSPACE_VIOLATION)
        # input 不在可写目录（intermediate/output）内，WorkspacePolicy 拒绝写入。
        self.assertEqual(res.error.details.get("reason"), "not_writable_directory")
        self.assertFalse(out_in_input.exists())

        outside = self.root.parent / "outside_should_not_be_written.sdf"
        res = self.adapter.export_molecule(outside, smiles="CCO")
        self.assertFalse(res.success)
        assert res.error is not None
        self.assertEqual(res.error.code, ErrorCode.WORKSPACE_VIOLATION)
        self.assertEqual(res.error.details.get("reason"), "outside_workspace")
        self.assertFalse(outside.exists())

        source = self.case_dir / "source.mol"
        self.assertTrue(self.adapter.export_molecule(source, smiles="CCO").success)
        source_hash_before = source.read_bytes()
        same_path = self.adapter.export_molecule(source, input_path=source, overwrite=True)
        self.assertFalse(same_path.success)
        assert same_path.error is not None
        self.assertEqual(same_path.error.code, ErrorCode.WORKSPACE_VIOLATION)
        self.assertEqual(same_path.error.details.get("reason"), "source_overwrite_forbidden")
        self.assertEqual(source.read_bytes(), source_hash_before)

    def test_no_overwrite_by_default_and_overwrite_flag_allows_replacement(self) -> None:
        out = self.out_dir / "existing.sdf"
        first = self.adapter.export_molecule(out, smiles="CCO")
        self.assertTrue(first.success)
        assert first.data is not None

        second = self.adapter.export_molecule(out, smiles="CC")
        self.assertFalse(second.success)
        assert second.error is not None
        self.assertEqual(second.error.code, ErrorCode.FILE_OPERATION)
        self.assertEqual(second.error.details.get("reason"), "output_exists")
        # 未覆盖时内容保持不变。
        info = self.adapter.read_molecule(out)
        self.assertTrue(info.success)
        assert info.data is not None
        self.assertEqual(info.data.canonical_smiles, "CCO")

        replaced = self.adapter.export_molecule(out, smiles="CC", overwrite=True)
        self.assertTrue(replaced.success, msg=str(replaced.error))
        info_after = self.adapter.read_molecule(out)
        self.assertTrue(info_after.success)
        assert info_after.data is not None
        self.assertEqual(info_after.data.canonical_smiles, "CC")

    def test_unsupported_export_format_and_extension_are_rejected(self) -> None:
        res = self.adapter.export_molecule(self.out_dir / "out.xyz", smiles="CCO")
        self.assertFalse(res.success)
        assert res.error is not None
        self.assertEqual(res.error.code, ErrorCode.UNSUPPORTED_FORMAT)

        mismatch = self.adapter.export_molecule(
            self.out_dir / "mismatch.sdf",
            smiles="CCO",
            output_format="mol",
        )
        self.assertFalse(mismatch.success)
        assert mismatch.error is not None
        self.assertEqual(mismatch.error.code, ErrorCode.UNSUPPORTED_FORMAT)

        pdf = self.adapter.export_molecule(
            self.out_dir / "out.pdf",
            smiles="CCO",
            output_format="pdf",
        )
        self.assertFalse(pdf.success)
        assert pdf.error is not None
        self.assertEqual(pdf.error.code, ErrorCode.UNSUPPORTED_FORMAT)

    # ------------------------------------------------------------------
    # 结果可序列化
    # ------------------------------------------------------------------

    def test_results_are_json_serializable(self) -> None:
        out = self.out_dir / "serialize.sdf"
        results = [
            self.adapter.check_availability(),
            self.adapter.parse_smiles("CCO"),
            self.adapter.generate_3d_conformer(smiles="CCO", seed=7, output_path=out),
            self.adapter.optimize_conformer(out, max_iterations=200),
            self.adapter.read_molecule(out),
            self.adapter.get_molecule_info(smiles="CCO"),
        ]
        for result in results:
            payload = {
                "success": result.success,
                "data": to_jsonable(result.data),
                "error": to_jsonable(result.error),
                "metadata": to_jsonable(result.metadata),
            }
            text = json.dumps(payload, ensure_ascii=False)
            self.assertIsInstance(text, str)
            # 不应出现 RDKit Mol 或 Python 对象 repr。
            self.assertNotIn("<rdkit.Chem.rdchem.Mol", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
