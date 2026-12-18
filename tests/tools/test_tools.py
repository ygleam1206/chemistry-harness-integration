"""Tools 层测试。

ChemDrawToolset 使用 Fake Adapter 验证令牌管理与 JSON 序列化，不依赖真实 ChemDraw；
RDKitToolset 使用真实 RDKit Adapter（临时 workspace）验证 7 个工具与跨工具文件引用。
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw import (
    AdapterError,
    AdapterResult,
    AvailabilityInfo,
    Capability,
    ChemDrawAdapter,
    CleanOutcome,
    DocumentHandle,
    ErrorCode,
    ExportedFile,
    Format,
    OperationMetadata,
    SelectionInfo,
)
from adapters.rdkit import RDKitAdapter
from tools import ChemDrawToolset, RDKitToolset

REQUIRED_JSON_KEYS = {"success", "data", "error", "metadata"}


def _meta(operation: str) -> OperationMetadata:
    return OperationMetadata(operation=operation, duration_ms=0.01, target_path=None, warnings=())


class FakeChemDrawAdapter(ChemDrawAdapter):
    """仅用于工具层测试的内存 Fake。"""

    def __init__(self, *, open_fails: bool = False) -> None:
        self.open_fails = open_fails
        self.calls: list[str] = []
        self.handles: dict[str, DocumentHandle] = {}

    def check_availability(self) -> AdapterResult[AvailabilityInfo]:
        self.calls.append("check_availability")
        return AdapterResult.ok(
            AvailabilityInfo(
                available=True,
                installed=True,
                running=True,
                responsive=True,
                version="22.0.0.22",
                capabilities=frozenset({Capability.OPEN_DOCUMENT, Capability.SELECTION_READ}),
            ),
            _meta("check_availability"),
        )

    def open_document(self, path: Path | str) -> AdapterResult[DocumentHandle]:
        self.calls.append("open_document")
        if self.open_fails:
            error = AdapterError("文件不存在", details={"reason": "not_found"}).to_info()
            return AdapterResult.fail(error, _meta("open_document"))
        handle = DocumentHandle(token="tok-1", path=Path(path).resolve(), display_name=Path(path).name)
        self.handles[handle.token] = handle
        return AdapterResult.ok(handle, _meta("open_document"))

    def save_document(
        self,
        document: DocumentHandle,
        output_path: Path | str,
        format: Format | str,
        *,
        overwrite: bool = False,
    ) -> AdapterResult[ExportedFile]:
        self.calls.append("save_document")
        exported = ExportedFile(
            path=Path(output_path),
            format=Format(format) if isinstance(format, str) else format,
            size_bytes=123,
            sha256="0" * 64,
            validated=True,
            validation_summary={"valid": True},
        )
        return AdapterResult.ok(exported, _meta("save_document"))

    def read_selection(self, document: DocumentHandle) -> AdapterResult[SelectionInfo]:
        self.calls.append("read_selection")
        return AdapterResult.ok(
            SelectionInfo(
                smiles="CCO",
                molecular_formula="C2H6O",
                molecular_weight=46.069,
                exact_mass=46.0419,
                elemental_analysis="C 52.14; H 13.13; O 34.73",
            ),
            _meta("read_selection"),
        )

    def select_all(self, document: DocumentHandle) -> AdapterResult[None]:
        self.calls.append("select_all")
        return AdapterResult.ok(None, _meta("select_all"))

    def clean_document(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        self.calls.append("clean_document")
        return AdapterResult.ok(
            CleanOutcome(
                scope="document",
                document_path=str(document.path),
                command_accepted=True,
                layout_changed=None,
            ),
            _meta("clean_document"),
        )

    def clean_selection(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        self.calls.append("clean_selection")
        return AdapterResult.ok(
            CleanOutcome(
                scope="selection",
                document_path=str(document.path),
                command_accepted=True,
                layout_changed=None,
            ),
            _meta("clean_selection"),
            # 真实 Adapter 会附带警告；此处不验证警告文本。
        )

    def close_document(self, document: DocumentHandle) -> AdapterResult[None]:
        self.calls.append("close_document")
        self.handles.pop(document.token, None)
        return AdapterResult.ok(None, _meta("close_document"))


class ChemDrawToolsetTests(unittest.TestCase):
    def _assert_payload(self, payload: dict[str, Any], tool_name: str) -> None:
        self.assertTrue(REQUIRED_JSON_KEYS.issubset(payload.keys()), msg=str(payload.keys()))
        self.assertEqual(payload["metadata"]["tool"], tool_name)
        json.dumps(payload, ensure_ascii=False)

    def test_required_tool_names_exposed(self) -> None:
        for name in (
            "chemdraw_check_availability",
            "chemdraw_open_document",
            "chemdraw_read_selection",
            "chemdraw_select_all",
            "chemdraw_clean_document",
            "chemdraw_save_document",
            "chemdraw_close_document",
        ):
            self.assertIn(name, ChemDrawToolset.TOOL_NAMES)

    def test_token_lifecycle_serialization_and_cleanup(self) -> None:
        fake = FakeChemDrawAdapter()
        toolset = ChemDrawToolset(adapter=fake)

        avail = toolset.check_availability()
        self._assert_payload(avail, "chemdraw_check_availability")
        self.assertTrue(avail["success"])
        self.assertTrue(avail["data"]["available"])
        self.assertEqual(avail["data"]["version"], "22.0.0.22")
        self.assertIn("open_document", avail["data"]["capabilities"])

        opened = toolset.open_document("/tmp/demo.cdxml")
        self._assert_payload(opened, "chemdraw_open_document")
        self.assertTrue(opened["success"])
        token = opened["data"]["document_token"]
        self.assertEqual(token, "tok-1")
        self.assertNotIn("handle", json.dumps(opened))
        self.assertEqual(opened["data"]["display_name"], "demo.cdxml")

        for name, call in (
            ("chemdraw_select_all", lambda: toolset.select_all(token)),
            ("chemdraw_read_selection", lambda: toolset.read_selection(token)),
            ("chemdraw_clean_document", lambda: toolset.clean_document(token)),
            ("chemdraw_clean_selection", lambda: toolset.clean_selection(token)),
        ):
            payload = call()
            self._assert_payload(payload, name)
            self.assertTrue(payload["success"], msg=str(payload))

        self.assertEqual(
            toolset.read_selection(token)["data"]["smiles"],
            "CCO",
        )

        saved = toolset.save_document(token, "/tmp/out.mol", "mol")
        self._assert_payload(saved, "chemdraw_save_document")
        self.assertTrue(saved["success"])
        self.assertEqual(saved["data"]["format"], "mol")
        self.assertEqual(saved["data"]["sha256"], "0" * 64)

        closed = toolset.close_document(token)
        self._assert_payload(closed, "chemdraw_close_document")
        self.assertTrue(closed["success"])
        self.assertIn("close_document", fake.calls)

        # 关闭后令牌失效，不能继续操作。
        after_close = toolset.read_selection(token)
        self._assert_payload(after_close, "chemdraw_read_selection")
        self.assertFalse(after_close["success"])
        self.assertEqual(after_close["error"]["code"], ErrorCode.DOCUMENT_TARGET.value)
        self.assertEqual(after_close["error"]["details"]["reason"], "unknown_document_token")

    def test_invalid_and_unknown_tokens_return_structured_errors(self) -> None:
        toolset = ChemDrawToolset(adapter=FakeChemDrawAdapter())
        for bad_token, expected_reason in (("", "invalid_document_token"), ("missing-token", "unknown_document_token")):
            payload = toolset.select_all(bad_token)
            self._assert_payload(payload, "chemdraw_select_all")
            self.assertFalse(payload["success"])
            self.assertIsNone(payload["data"])
            self.assertEqual(payload["error"]["code"], ErrorCode.DOCUMENT_TARGET.value)
            self.assertEqual(payload["error"]["category"], "ToolInputError")
            self.assertEqual(payload["error"]["details"]["reason"], expected_reason)
        # None 等非字符串同样被拒绝。
        payload = toolset.clean_document(None)  # type: ignore[arg-type]
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error"]["details"]["reason"], "invalid_document_token")

    def test_failed_open_does_not_issue_token(self) -> None:
        fake = FakeChemDrawAdapter(open_fails=True)
        toolset = ChemDrawToolset(adapter=fake)
        opened = toolset.open_document("/tmp/missing.cdxml")
        self._assert_payload(opened, "chemdraw_open_document")
        self.assertFalse(opened["success"])
        self.assertIsNone(opened["data"])
        self.assertEqual(opened["error"]["code"], ErrorCode.ADAPTER_ERROR.value)
        self.assertEqual(toolset._handles, {})


class RDKitToolsetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="rdkit_tools_test_")
        cls.root = Path(cls._tmp.name).resolve()
        for name in ("input", "intermediate", "output"):
            (cls.root / name).mkdir(parents=True, exist_ok=True)
        cls.adapter = RDKitAdapter(workspace_root=cls.root)
        if not cls.adapter.check_availability().data.available:
            cls._tmp.cleanup()
            raise unittest.SkipTest("RDKit 当前不可用，已跳过工具层测试")
        cls.toolset = RDKitToolset(adapter=cls.adapter, workspace_root=cls.root)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _assert_payload(self, payload: dict[str, Any], tool_name: str) -> None:
        self.assertTrue(REQUIRED_JSON_KEYS.issubset(payload.keys()))
        self.assertEqual(payload["metadata"]["tool"], tool_name)
        text = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("<rdkit.Chem.rdchem.Mol", text)

    def test_tool_names(self) -> None:
        self.assertEqual(
            set(RDKitToolset.TOOL_NAMES),
            {
                "rdkit_parse_smiles",
                "rdkit_read_molecule",
                "rdkit_get_molecule_info",
                "rdkit_convert_molecule",
                "rdkit_generate_3d_conformer",
                "rdkit_optimize_conformer",
                "rdkit_export_molecule",
            },
        )
        # 可用性检查仅为工作流辅助，不在 7 个对 Agent 暴露的工具中。
        self.assertNotIn("rdkit_check_availability", RDKitToolset.TOOL_NAMES)

    def test_seven_tools_roundtrip_with_file_references(self) -> None:
        case_dir = Path(tempfile.mkdtemp(dir=self.root / "intermediate"))
        out_dir = Path(tempfile.mkdtemp(dir=self.root / "output"))

        check = self.toolset.check_availability()
        self._assert_payload(check, "rdkit_check_availability")
        self.assertTrue(check["success"])
        self.assertTrue(check["data"]["available"])

        parsed = self.toolset.parse_smiles("OCC")
        self._assert_payload(parsed, "rdkit_parse_smiles")
        self.assertTrue(parsed["success"])
        self.assertEqual(parsed["data"]["canonical_smiles"], "CCO")
        self.assertEqual(parsed["data"]["molecular_formula"], "C2H6O")

        malformed = self.toolset.parse_smiles("C1CC")
        self._assert_payload(malformed, "rdkit_parse_smiles")
        self.assertFalse(malformed["success"])
        self.assertIsNone(malformed["data"])
        self.assertEqual(malformed["error"]["category"], "MoleculeParseError")

        converted = self.toolset.convert_molecule(
            input_path=None,
            smiles="OCC",
            output_path=str(case_dir / "ethanol.mol"),
            molecule_id="ethanol-tool",
        )
        self._assert_payload(converted, "rdkit_convert_molecule")
        self.assertTrue(converted["success"], msg=str(converted))
        self.assertEqual(converted["data"]["canonical_smiles"], "CCO")
        self.assertTrue(converted["data"]["exported_file"]["validated"])

        info = self.toolset.get_molecule_info(input_path=str(case_dir / "ethanol.mol"))
        self._assert_payload(info, "rdkit_get_molecule_info")
        self.assertTrue(info["success"])
        self.assertEqual(info["data"]["molecule_id"], "ethanol-tool")
        self.assertEqual(info["data"]["canonical_smiles"], "CCO")

        conformer_path = case_dir / "ethanol_3d.sdf"
        generated = self.toolset.generate_3d_conformer(
            smiles="CCO",
            seed=42,
            output_path=str(conformer_path),
            molecule_id="ethanol-tool",
        )
        self._assert_payload(generated, "rdkit_generate_3d_conformer")
        self.assertTrue(generated["success"], msg=str(generated))
        self.assertTrue(generated["data"]["has_3d_coords"])
        self.assertEqual(generated["data"]["seed"], 42)
        self.assertTrue(conformer_path.exists())

        optimized_path = case_dir / "ethanol_opt.sdf"
        optimized = self.toolset.optimize_conformer(
            str(conformer_path),
            output_path=str(optimized_path),
            force_field="MMFF94s",
            max_iterations=500,
        )
        self._assert_payload(optimized, "rdkit_optimize_conformer")
        self.assertTrue(optimized["success"], msg=str(optimized))
        self.assertEqual(optimized["data"]["force_field"], "MMFF94s")
        self.assertTrue(optimized["data"]["supported"])
        self.assertIsNotNone(optimized["data"]["energy"])

        final_path = out_dir / "ethanol_final.sdf"
        exported = self.toolset.export_molecule(
            str(final_path),
            input_path=str(optimized_path),
            output_format="sdf",
            molecule_id="ethanol-tool",
            force_field=optimized["data"]["force_field"],
            optimization_status=optimized["data"]["status"],
            energy=optimized["data"]["energy"],
        )
        self._assert_payload(exported, "rdkit_export_molecule")
        self.assertTrue(exported["success"], msg=str(exported))
        self.assertTrue(exported["data"]["validated"])
        self.assertEqual(exported["data"]["format"], "sdf")

        read_back = self.toolset.read_molecule(str(final_path))
        self._assert_payload(read_back, "rdkit_read_molecule")
        self.assertTrue(read_back["success"], msg=str(read_back))
        self.assertEqual(read_back["data"]["molecule_id"], "ethanol-tool")
        self.assertTrue(read_back["data"]["has_3d_coords"])
        props = read_back["data"]["properties"]
        self.assertEqual(props.get("force_field"), "MMFF94s")
        self.assertEqual(props.get("optimization_status"), optimized["data"]["status"])
        self.assertIn("optimization_energy_kcal_mol", props)

        # all_records=True 走 read_molecules 路径。
        all_records = self.toolset.read_molecule(str(final_path), all_records=True)
        self._assert_payload(all_records, "rdkit_read_molecule")
        self.assertTrue(all_records["success"])
        self.assertEqual(all_records["data"]["record_count"], 1)
        self.assertEqual(len(all_records["data"]["records"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
