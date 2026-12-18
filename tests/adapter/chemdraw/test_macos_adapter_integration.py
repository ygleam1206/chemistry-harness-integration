"""ChemDraw macOS Adapter 真实集成测试。

所有操作只针对 workspace/ 中的测试副本与派生输出；不会操作用户原有文档。
若 ChemDraw 未运行或不可用，跳过真实集成测试并明确说明。
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import time
import unittest
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw.macos.applescript_adapter import (
    CLEAN_SELECTION_WARNING,
    DISCARDED_UNSAVED_WARNING,
    MacOSAppleScriptAdapter,
)
from adapters.chemdraw.models import Capability, DocumentHandle, ErrorCode, Format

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


def _cdxml_layout(path: Path) -> tuple[int, int, dict[str, tuple[float, float]]]:
    root = ET.parse(path).getroot()
    atoms = root.findall(".//n")
    bonds = root.findall(".//b")
    positions: dict[str, tuple[float, float]] = {}
    for atom in atoms:
        atom_id = atom.attrib.get("id")
        point = atom.attrib.get("p", "").split()
        if atom_id and len(point) >= 2:
            positions[atom_id] = (float(point[0]), float(point[1]))
    return len(atoms), len(bonds), positions


class MacOSAdapterIntegrationTests(unittest.TestCase):
    adapter: MacOSAppleScriptAdapter

    @classmethod
    def setUpClass(cls) -> None:
        cls.adapter = MacOSAppleScriptAdapter(workspace_root=WORKSPACE)
        availability = cls.adapter.check_availability()
        if not availability.success or availability.data is None or not availability.data.available:
            detail = availability.error or (availability.data.reason if availability.data else "unavailable")
            raise unittest.SkipTest(f"ChemDraw 当前不可用于真实集成测试，已跳过：{detail}")
        print(
            f"\n[setUpClass] ChemDraw available: version={availability.data.version}, "
            f"capabilities={sorted(c.value for c in availability.data.capabilities)}"
        )

    def setUp(self) -> None:
        self.run_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
        self.copy = INTERMEDIATE_DIR / f"adapter_it_{self.run_id}.cdxml"
        self.mol_output = OUTPUT_DIR / f"adapter_it_{self.run_id}_export.mol"
        self.before_cdxml = OUTPUT_DIR / f"adapter_it_{self.run_id}_before.cdxml"
        self.clean_cdxml = OUTPUT_DIR / f"adapter_it_{self.run_id}_clean.cdxml"
        self.selection_clean_cdxml = OUTPUT_DIR / f"adapter_it_{self.run_id}_selection_clean.cdxml"
        INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(INPUT_FILE, self.copy)
        self.input_hash_before = _sha256(INPUT_FILE)
        self.copy_hash_before = _sha256(self.copy)
        self._active: list[DocumentHandle] = []

    def tearDown(self) -> None:
        for handle in list(self._active):
            result = self.adapter.close_document(handle)
            if result.success:
                print(f"[tearDown] closed leftover test doc token={handle.token[:8]}")
                self._active.remove(handle)
            else:
                print(f"[tearDown] WARNING: failed to close test doc {handle.display_name}: {result.error}")

    def _open_test_copy(self) -> DocumentHandle:
        result = self.adapter.open_document(self.copy)
        print(f"[open] success={result.success}, error={result.error}, metadata={result.metadata}")
        self.assertTrue(result.success, msg=f"open failed: {result.error}")
        self.assertIsNone(result.error)
        assert result.data is not None
        self._active.append(result.data)
        self.assertEqual(result.data.path, self.copy.resolve())
        self.assertEqual(result.data.display_name, self.copy.name)
        self.assertTrue(result.data.token)
        return result.data

    def _close_test_doc(self, handle: DocumentHandle):
        result = self.adapter.close_document(handle)
        print(f"[close] success={result.success}, warnings={result.metadata.warnings}, error={result.error}")
        if result.success and handle in self._active:
            self._active.remove(handle)
        return result

    def test_availability_is_lightweight_read_only(self) -> None:
        result = self.adapter.check_availability()
        print(f"[availability] {result}")
        self.assertTrue(result.success)
        self.assertIsNone(result.error)
        assert result.data is not None
        self.assertTrue(result.data.available)
        self.assertTrue(result.data.installed)
        self.assertTrue(result.data.running)
        self.assertTrue(result.data.responsive)
        self.assertIsNotNone(result.data.version)
        self.assertEqual(result.data.capabilities, self.adapter.check_availability().data.capabilities)
        for cap in (
            Capability.OPEN_DOCUMENT,
            Capability.EXPORT_CDXML,
            Capability.EXPORT_MOL,
            Capability.EXPORT_SDF,
            Capability.EXPORT_PDF,
            Capability.SELECTION_READ,
            Capability.SELECTION_SELECT_ALL,
            Capability.CLEAN_DOCUMENT,
            Capability.CLEAN_SELECTION,
            Capability.DOCUMENT_CLOSE,
        ):
            self.assertIn(cap, result.data.capabilities)
        self.assertEqual(result.metadata.operation, "check_availability")

    def test_full_flow_open_selection_export_mol_clean_cdxml_close(self) -> None:
        print(f"\n=== integration flow run_id={self.run_id} ===")
        print(f"test copy={self.copy}")
        print(f"input sha256={self.input_hash_before}, copy sha256={self.copy_hash_before}")

        # 1-2) Check availability already done in setUpClass; open test copy.
        handle = self._open_test_copy()

        # 不接管用户已打开的同路径文档：再次打开同一副本应失败且不返回新句柄。
        duplicate = self.adapter.open_document(self.copy)
        print(f"[duplicate open] success={duplicate.success}, error={duplicate.error}")
        self.assertFalse(duplicate.success)
        self.assertIsNone(duplicate.data)
        assert duplicate.error is not None
        self.assertEqual(duplicate.error.code, ErrorCode.DOCUMENT_TARGET)
        self.assertEqual(duplicate.error.details.get("reason"), "already_open")

        # 3) Read selection before selecting anything: explicit SELECTION_EMPTY.
        empty_selection = self.adapter.read_selection(handle)
        print(f"[read selection no selection] success={empty_selection.success}, error={empty_selection.error}")
        self.assertFalse(empty_selection.success)
        self.assertIsNone(empty_selection.data)
        assert empty_selection.error is not None
        self.assertEqual(empty_selection.error.code, ErrorCode.SELECTION_EMPTY)
        self.assertEqual(empty_selection.error.category, "SelectionEmptyError")

        # Create selection via verified selectAll, then read all verified properties.
        select_result = self.adapter.select_all(handle)
        print(f"[select_all] success={select_result.success}, error={select_result.error}, metadata={select_result.metadata}")
        self.assertTrue(select_result.success)
        self.assertIsNone(select_result.error)
        self.assertIsNone(select_result.data)

        selection_result = self.adapter.read_selection(handle)
        print(f"[read selection selected] success={selection_result.success}, metadata={selection_result.metadata}")
        if selection_result.data is not None:
            print(
                "  smiles =", repr(selection_result.data.smiles),
                "\n  formula =", repr(selection_result.data.molecular_formula),
                "\n  mw =", selection_result.data.molecular_weight,
                "\n  exact_mass =", selection_result.data.exact_mass,
                "\n  elemental =", repr(selection_result.data.elemental_analysis),
            )
        self.assertTrue(selection_result.success, msg=f"read_selection failed: {selection_result.error}")
        assert selection_result.data is not None
        self.assertTrue(selection_result.data.smiles)
        self.assertEqual(selection_result.data.molecular_formula, "C110H95Cl10N5O15")
        self.assertGreater(selection_result.data.molecular_weight, 0.0)
        self.assertGreater(selection_result.data.exact_mass, 0.0)
        self.assertTrue(selection_result.data.elemental_analysis)
        self.assertEqual(len(selection_result.data.smiles.split(".")), 5)

        # 4) Export MOL and verify output.
        mol_result = self.adapter.save_document(handle, self.mol_output, "mol")
        print(f"[export MOL] success={mol_result.success}, error={mol_result.error}, data={mol_result.data}")
        self.assertTrue(mol_result.success, msg=f"export MOL failed: {mol_result.error}")
        assert mol_result.data is not None
        self.assertEqual(mol_result.data.format, Format.MOL)
        self.assertEqual(mol_result.data.path, self.mol_output.resolve())
        self.assertTrue(mol_result.data.validated)
        self.assertGreater(mol_result.data.size_bytes, 0)
        self.assertEqual(len(mol_result.data.sha256), 64)
        self.assertTrue(self.mol_output.exists())
        mol_text = self.mol_output.read_text(encoding="utf-8", errors="replace")
        self.assertIn("V2000", mol_text)
        self.assertTrue(any(line.startswith("M  END") for line in mol_text.splitlines()))
        self.assertEqual(mol_result.data.sha256, _sha256(self.mol_output))

        # Default overwrite protection: saving same output again without overwrite fails.
        duplicate_save = self.adapter.save_document(handle, self.mol_output, Format.MOL)
        print(f"[overwrite rejected] success={duplicate_save.success}, error={duplicate_save.error}")
        self.assertFalse(duplicate_save.success)
        assert duplicate_save.error is not None
        self.assertEqual(duplicate_save.error.code, ErrorCode.FILE_OPERATION)
        self.assertEqual(duplicate_save.error.details.get("reason"), "output_exists")
        self.assertEqual(mol_result.data.sha256, _sha256(self.mol_output))

        # Save pre-clean CDXML snapshot.
        before_result = self.adapter.save_document(handle, self.before_cdxml, Format.CDXML)
        print(f"[export before CDXML] success={before_result.success}, error={before_result.error}, data={before_result.data}")
        self.assertTrue(before_result.success)
        assert before_result.data is not None
        self.assertTrue(before_result.data.validated)
        ET.parse(self.before_cdxml)

        # 5) Clean document: success only means command accepted, layout_changed remains None.
        clean_result = self.adapter.clean_document(handle)
        print(f"[clean_document] success={clean_result.success}, error={clean_result.error}, data={clean_result.data}, metadata={clean_result.metadata}")
        self.assertTrue(clean_result.success, msg=f"clean failed: {clean_result.error}")
        assert clean_result.data is not None
        self.assertEqual(clean_result.data.scope, "document")
        self.assertEqual(clean_result.data.document_path, str(self.copy.resolve()))
        self.assertTrue(clean_result.data.command_accepted)
        self.assertIsNone(clean_result.data.layout_changed)

        # 6) Export clean CDXML and verify output + independent layout comparison.
        after_result = self.adapter.save_document(handle, self.clean_cdxml, Format.CDXML)
        print(f"[export clean CDXML] success={after_result.success}, error={after_result.error}, data={after_result.data}")
        self.assertTrue(after_result.success, msg=f"export clean CDXML failed: {after_result.error}")
        assert after_result.data is not None
        self.assertEqual(after_result.data.format, Format.CDXML)
        self.assertTrue(after_result.data.validated)
        self.assertTrue(self.clean_cdxml.exists())
        ET.parse(self.clean_cdxml)

        before_atoms, before_bonds, before_positions = _cdxml_layout(self.before_cdxml)
        after_atoms, after_bonds, after_positions = _cdxml_layout(self.clean_cdxml)
        moved = sum(
            1
            for atom_id, (x1, y1) in before_positions.items()
            if atom_id in after_positions
            and (abs(after_positions[atom_id][0] - x1) > 1e-4 or abs(after_positions[atom_id][1] - y1) > 1e-4)
        )
        print(
            f"[layout compare] atoms {before_atoms}->{after_atoms}, bonds {before_bonds}->{after_bonds}, "
            f"atoms moved>{1e-4}: {moved}/{before_atoms}"
        )
        self.assertEqual((before_atoms, before_bonds), (after_atoms, after_bonds))
        self.assertGreater(moved, 0, "expected verified sample layout to change after clean")

        # 8) Original input and point-of-use copy must not be overwritten.
        self.assertEqual(_sha256(INPUT_FILE), self.input_hash_before)
        self.assertEqual(_sha256(self.copy), self.copy_hash_before)
        print(f"[input unchanged] input sha256={_sha256(INPUT_FILE)} (unchanged)")
        print(f"[copy unchanged] copy sha256={_sha256(self.copy)} (unchanged)")

        # 9) Close policy: after save-as the document reports modified=true; close uses saving no,
        # warns discarded_unsaved_changes, and verifies the document is really gone.
        closed = self._close_test_doc(handle)
        print(f"[close modified] warnings={closed.metadata.warnings}, error={closed.error}")
        self.assertTrue(closed.success, msg=f"close failed: {closed.error}")
        self.assertIsNone(closed.error)
        self.assertIn(DISCARDED_UNSAVED_WARNING, closed.metadata.warnings)

        # Re-opening the same path only succeeds if the previous document was actually closed.
        reopened = self._open_test_copy()
        self.assertNotEqual(reopened.token, handle.token)
        reopened_close = self._close_test_doc(reopened)
        self.assertTrue(reopened_close.success)
        print(f"[reopen/close unmodified] close warnings={reopened_close.metadata.warnings}")

    def test_clean_selection_full_selection_and_empty_selection(self) -> None:
        handle = self._open_test_copy()

        # No selection: clean_selection must fail conservatively with SELECTION_EMPTY.
        no_selection_clean = self.adapter.clean_selection(handle)
        print(f"[clean_selection without selection] success={no_selection_clean.success}, error={no_selection_clean.error}, warnings={no_selection_clean.metadata.warnings}")
        self.assertFalse(no_selection_clean.success)
        self.assertIsNone(no_selection_clean.data)
        assert no_selection_clean.error is not None
        self.assertEqual(no_selection_clean.error.code, ErrorCode.SELECTION_EMPTY)
        self.assertIn(CLEAN_SELECTION_WARNING, no_selection_clean.metadata.warnings)

        select_result = self.adapter.select_all(handle)
        self.assertTrue(select_result.success, msg=f"select_all failed: {select_result.error}")

        clean_selection_result = self.adapter.clean_selection(handle)
        print(f"[clean_selection selected] success={clean_selection_result.success}, error={clean_selection_result.error}, data={clean_selection_result.data}, warnings={clean_selection_result.metadata.warnings}")
        self.assertTrue(clean_selection_result.success, msg=f"clean_selection failed: {clean_selection_result.error}")
        assert clean_selection_result.data is not None
        self.assertEqual(clean_selection_result.data.scope, "selection")
        self.assertTrue(clean_selection_result.data.command_accepted)
        self.assertIsNone(clean_selection_result.data.layout_changed)
        self.assertIn(CLEAN_SELECTION_WARNING, clean_selection_result.metadata.warnings)

        export_result = self.adapter.save_document(handle, self.selection_clean_cdxml, Format.CDXML)
        print(f"[export selection-clean CDXML] success={export_result.success}, error={export_result.error}, data={export_result.data}")
        self.assertTrue(export_result.success)
        assert export_result.data is not None
        self.assertTrue(export_result.data.validated)
        ET.parse(self.selection_clean_cdxml)

        self.assertEqual(_sha256(INPUT_FILE), self.input_hash_before)
        self.assertEqual(_sha256(self.copy), self.copy_hash_before)

        closed = self._close_test_doc(handle)
        self.assertTrue(closed.success, msg=f"close failed: {closed.error}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
