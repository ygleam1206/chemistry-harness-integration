"""chemdraw_to_3d 工作流测试。

- 真实集成测试：需要 ChemDraw 与 RDKit 均可用，使用 workspace/intermediate 中的
  测试副本运行完整链路，不修改原始输入；ChemDraw 不可用时跳过。
- 失败路径单元测试：注入 Fake Tools，验证“某步失败后不继续依赖步骤”“报告完整”
  “已打开受管文档仍被安全关闭”。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw.macos import MacOSAppleScriptAdapter
from adapters.rdkit import RDKitAdapter
from tools import RDKitToolset
from workflows.chemdraw_to_3d import (
    PLANNED_STEPS,
    WORKFLOW_NAME,
    run_chemdraw_to_3d_workflow,
)

WORKSPACE = PROJECT_ROOT / "workspace"
INPUT_FILE = WORKSPACE / "input" / "chemdraw_test_input.cdxml"
INTERMEDIATE_DIR = WORKSPACE / "intermediate"
OUTPUT_DIR = WORKSPACE / "output"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ok(data: Any, tool: str, operation: str) -> dict[str, Any]:
    return {
        "success": True,
        "data": data,
        "error": None,
        "metadata": {
            "operation": operation,
            "duration_ms": 0.0,
            "target_path": None,
            "warnings": [],
            "tool": tool,
        },
    }


class FakeChemDrawToolset:
    """只实现工作流会调用的 ChemDraw 工具；read_selection 返回空 SMILES 以触发步骤失败。"""

    def __init__(self, document_path: Path) -> None:
        self.document_path = document_path
        self.calls: list[str] = []

    def check_availability(self) -> dict[str, Any]:
        self.calls.append("check_availability")
        return _ok(
            {
                "available": True,
                "installed": True,
                "running": True,
                "responsive": True,
                "version": "fake",
                "capabilities": ["open_document", "selection.read"],
            },
            "chemdraw_check_availability",
            "check_availability",
        )

    def open_document(self, path: str) -> dict[str, Any]:
        self.calls.append("open_document")
        return _ok(
            {
                "document_token": "doc-fake-1",
                "path": str(self.document_path),
                "display_name": self.document_path.name,
            },
            "chemdraw_open_document",
            "open_document",
        )

    def select_all(self, document_token: str) -> dict[str, Any]:
        self.calls.append("select_all")
        return _ok(None, "chemdraw_select_all", "select_all")

    def read_selection(self, document_token: str) -> dict[str, Any]:
        self.calls.append("read_selection")
        return _ok(
            {
                "smiles": "",
                "molecular_formula": "",
                "molecular_weight": 0.0,
                "exact_mass": 0.0,
                "elemental_analysis": "",
            },
            "chemdraw_read_selection",
            "read_selection",
        )

    def close_document(self, document_token: str) -> dict[str, Any]:
        self.calls.append("close_document")
        return _ok(None, "chemdraw_close_document", "close_document")


class WorkflowUnitTests(unittest.TestCase):
    def test_cli_help_runs_without_import_warning(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "workflows.chemdraw_to_3d", "--help"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--input", proc.stdout)
        self.assertIn("--force-field", proc.stdout)
        self.assertNotIn("RuntimeWarning", proc.stderr)

    def test_failed_step_stops_dependents_and_still_closes_document(self) -> None:
        with tempfile.TemporaryDirectory(prefix="workflow_unit_") as tmp:
            root = Path(tmp).resolve()
            for name in ("input", "intermediate", "output"):
                (root / name).mkdir(parents=True, exist_ok=True)
            input_copy = root / "intermediate" / "fake_input.cdxml"
            input_copy.write_text("<cdxml/>", encoding="utf-8")
            input_hash_before = _sha256(input_copy)
            output_path = root / "output" / "fake_out.sdf"
            report_path = root / "output" / "fake_out_report.json"

            fake_chemdraw = FakeChemDrawToolset(input_copy)
            rdkit_tools = RDKitToolset(
                adapter=RDKitAdapter(workspace_root=root),
                workspace_root=root,
            )
            report = run_chemdraw_to_3d_workflow(
                input_copy,
                output_path,
                report_path=report_path,
                workspace_root=root,
                chemdraw_tools=fake_chemdraw,
                rdkit_tools=rdkit_tools,
            )
            input_hash_after = _sha256(input_copy)
            report_file_exists = report_path.exists()
            saved_report = (
                json.loads(report_path.read_text(encoding="utf-8")) if report_file_exists else None
            )

        self.assertFalse(report["success"])
        self.assertEqual(report["workflow"], WORKFLOW_NAME)
        self.assertIsNotNone(report["error"])
        self.assertEqual(report["error"]["code"], "SELECTION_EMPTY")

        steps = {step["name"]: step for step in report["steps"]}
        self.assertEqual(set(steps.keys()), set(PLANNED_STEPS))
        self.assertEqual(steps["check_chemdraw_availability"]["status"], "success")
        self.assertEqual(steps["check_rdkit_availability"]["status"], "success")
        self.assertEqual(steps["open_document"]["status"], "success")
        self.assertEqual(steps["select_all"]["status"], "success")
        self.assertEqual(steps["read_selection"]["status"], "success")
        self.assertEqual(steps["validate_smiles"]["status"], "failed")
        self.assertEqual(steps["validate_smiles"]["error"]["code"], "SELECTION_EMPTY")

        # 依赖后续步骤不执行，均标记 skipped。
        for name in (
            "rdkit_parse_smiles",
            "rdkit_get_molecule_info",
            "rdkit_generate_3d_conformer",
            "rdkit_optimize_conformer",
            "rdkit_export_sdf",
            "verify_output",
        ):
            self.assertEqual(steps[name]["status"], "skipped", msg=name)
            self.assertIsNone(steps[name]["error"])

        # 已打开文档仍执行关闭，且关闭步骤成功。
        self.assertIn("close_document", fake_chemdraw.calls)
        self.assertEqual(steps["close_document"]["status"], "success")
        self.assertFalse(output_path.exists())

        # 每个 step 记录完整字段。
        for step in report["steps"]:
            for key in ("name", "status", "tool", "input", "output", "started_at", "ended_at", "duration_ms", "error"):
                self.assertIn(key, step, msg=f"{step['name']} 缺少字段 {key}")

        self.assertEqual(input_hash_after, input_hash_before)
        self.assertIsNotNone(report["report_path"])
        self.assertTrue(report_file_exists)
        assert saved_report is not None
        self.assertFalse(saved_report["success"])
        self.assertEqual(saved_report["error"]["code"], "SELECTION_EMPTY")

    def test_chemdraw_unavailable_skips_all_dependent_steps(self) -> None:
        class UnavailableChemDraw:
            def __init__(self) -> None:
                self.calls: list[str] = []

            def check_availability(self) -> dict[str, Any]:
                self.calls.append("check_availability")
                return _ok(
                    {
                        "available": False,
                        "installed": False,
                        "running": False,
                        "responsive": False,
                        "version": None,
                        "capabilities": [],
                        "reason": "app_not_installed",
                    },
                    "chemdraw_check_availability",
                    "check_availability",
                )

            def open_document(self, path: str) -> dict[str, Any]:  # pragma: no cover - 不应被调用
                self.calls.append("open_document")
                raise AssertionError("open_document must not be called when ChemDraw unavailable")

            def close_document(self, document_token: str) -> dict[str, Any]:  # pragma: no cover
                self.calls.append("close_document")
                raise AssertionError("close_document must not be called when no document opened")

        with tempfile.TemporaryDirectory(prefix="workflow_unavail_") as tmp:
            root = Path(tmp).resolve()
            for name in ("input", "intermediate", "output"):
                (root / name).mkdir(parents=True, exist_ok=True)
            input_copy = root / "intermediate" / "unused.cdxml"
            input_copy.write_text("<cdxml/>", encoding="utf-8")
            fake = UnavailableChemDraw()
            rdkit_tools = RDKitToolset(
                adapter=RDKitAdapter(workspace_root=root),
                workspace_root=root,
            )
            report = run_chemdraw_to_3d_workflow(
                input_copy,
                root / "output" / "unused.sdf",
                workspace_root=root,
                chemdraw_tools=fake,  # type: ignore[arg-type]
                rdkit_tools=rdkit_tools,
            )

        self.assertFalse(report["success"])
        self.assertEqual(report["error"]["code"], "APPLICATION_UNAVAILABLE")
        steps = {step["name"]: step for step in report["steps"]}
        self.assertEqual(steps["check_chemdraw_availability"]["status"], "failed")
        for name in PLANNED_STEPS:
            if name == "check_chemdraw_availability":
                continue
            self.assertEqual(steps[name]["status"], "skipped", msg=name)
        self.assertEqual(fake.calls, ["check_availability"])


class WorkflowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        adapter = MacOSAppleScriptAdapter(workspace_root=WORKSPACE)
        availability = adapter.check_availability()
        if not availability.success or availability.data is None or not availability.data.available:
            detail = availability.error or (availability.data.reason if availability.data else "unavailable")
            raise unittest.SkipTest(f"ChemDraw 当前不可用于工作流集成测试，已跳过：{detail}")
        rdkit_avail = RDKitAdapter(workspace_root=WORKSPACE).check_availability()
        if not rdkit_avail.success or rdkit_avail.data is None or not rdkit_avail.data.available:
            raise unittest.SkipTest(f"RDKit 当前不可用，已跳过：{rdkit_avail.error}")

    def setUp(self) -> None:
        self.run_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
        INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        self.copy = INTERMEDIATE_DIR / f"workflow_test_{self.run_id}.cdxml"
        self.output_path = OUTPUT_DIR / f"workflow_test_{self.run_id}.sdf"
        self.report_path = OUTPUT_DIR / f"workflow_test_{self.run_id}_report.json"
        shutil.copyfile(INPUT_FILE, self.copy)
        self.input_hash_before = _sha256(INPUT_FILE)
        self.copy_hash_before = _sha256(self.copy)
        self._created = [self.copy, self.output_path, self.report_path]

    def tearDown(self) -> None:
        for path in self._created:
            try:
                if path.exists():
                    path.unlink()
            except OSError:
                pass

    def test_full_workflow_chemdraw_to_valid_optimized_sdf_with_report(self) -> None:
        report = run_chemdraw_to_3d_workflow(
            self.copy,
            self.output_path,
            seed=42,
            force_field="MMFF94",
            max_iterations=200,
            report_path=self.report_path,
        )

        self.assertTrue(report["success"], msg=json.dumps(report.get("error"), ensure_ascii=False))
        self.assertEqual(report["workflow"], WORKFLOW_NAME)
        self.assertIsNone(report["error"])
        self.assertEqual(report["parameters"]["seed"], 42)
        self.assertEqual(report["parameters"]["force_field"], "MMFF94")
        self.assertEqual(report["parameters"]["max_iterations"], 200)
        self.assertIsNotNone(report["duration_ms"])

        # 13 个步骤均执行且成功（close_document 在无异常路径下也成功）。
        steps = report["steps"]
        self.assertEqual([s["name"] for s in steps], list(PLANNED_STEPS))
        for step in steps:
            self.assertEqual(step["status"], "success", msg=f"{step['name']}: {step.get('error')}")
            self.assertIsNotNone(step["started_at"])
            self.assertIsNotNone(step["ended_at"])
            self.assertGreaterEqual(step["duration_ms"], 0.0)
            if step["name"] != "workflow_validate_smiles":
                self.assertTrue(step.get("tool"), msg=step["name"])

        # 成功步骤带 tool 名；验证关键工具映射。
        tool_by_step = {s["name"]: s["tool"] for s in steps}
        self.assertEqual(tool_by_step["open_document"], "chemdraw_open_document")
        self.assertEqual(tool_by_step["rdkit_generate_3d_conformer"], "rdkit_generate_3d_conformer")
        self.assertEqual(tool_by_step["rdkit_optimize_conformer"], "rdkit_optimize_conformer")
        self.assertEqual(tool_by_step["rdkit_export_sdf"], "rdkit_export_molecule")
        self.assertEqual(tool_by_step["verify_output"], "rdkit_read_molecule")
        self.assertEqual(tool_by_step["close_document"], "chemdraw_close_document")

        # 原始输入与测试副本均未被修改。
        self.assertTrue(report["result"]["input_unchanged"])
        self.assertEqual(_sha256(INPUT_FILE), self.input_hash_before)
        self.assertEqual(_sha256(self.copy), self.copy_hash_before)
        self.assertEqual(report["result"]["input_sha256"], self.input_hash_before)

        # 输出 SDF 真实存在、非空、可重新解析且带完整属性。
        self.assertTrue(self.output_path.exists())
        self.assertGreater(self.output_path.stat().st_size, 0)
        verification = report["result"]["verification"]
        self.assertTrue(verification["reparsed_successfully"])
        self.assertTrue(verification["has_3d_coords"])
        self.assertEqual(verification["record_count"], 1)
        self.assertGreater(verification["atom_count"], 0)
        self.assertGreater(verification["bond_count"], 0)
        props = verification["properties"]
        for key in ("molecule_id", "SMILES", "MolecularFormula", "force_field", "optimization_status"):
            self.assertIn(key, props)
        self.assertEqual(props["force_field"], "MMFF94")

        optimization = report["result"]["optimization"]
        self.assertTrue(optimization["supported"])
        self.assertEqual(optimization["force_field"], "MMFF94")
        self.assertIn(optimization["status"], ("optimized", "not_converged"))
        self.assertEqual(optimization["converged"], optimization["status"] == "optimized")
        self.assertEqual(optimization["status_code"], 0 if optimization["converged"] else 1)
        self.assertIsNone(optimization["iterations"])
        self.assertIsNotNone(optimization["energy"])
        self.assertEqual(optimization["energy_unit"], "kcal/mol")
        self.assertEqual(props["optimization_status"], optimization["status"])
        self.assertIn("optimization_energy_kcal_mol", props)

        conformer = report["result"]["conformer"]
        self.assertTrue(conformer["has_3d_coords"])
        self.assertEqual(conformer["seed"], 42)
        self.assertTrue(conformer["hydrogens_added"])

        # 报告文件存在且与返回报告一致。
        self.assertEqual(report["report_path"], str(self.report_path.resolve()))
        self.assertTrue(self.report_path.exists())
        saved = json.loads(self.report_path.read_text(encoding="utf-8"))
        self.assertTrue(saved["success"])
        self.assertEqual(saved["run_id"], report["run_id"])
        self.assertEqual(len(saved["steps"]), len(PLANNED_STEPS))

        print(
            "\n[workflow integration]",
            json.dumps(
                {
                    "success": report["success"],
                    "duration_ms": report["duration_ms"],
                    "output": str(self.output_path),
                    "size_bytes": report["result"]["output_size_bytes"],
                    "molecule_id": verification["molecule_id"],
                    "formula": verification["molecular_formula"],
                    "optimization_status": optimization["status"],
                    "energy_kcal_mol": optimization["energy"],
                    "report": report["report_path"],
                },
                ensure_ascii=False,
            ),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
