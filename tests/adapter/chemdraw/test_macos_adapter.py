"""不依赖 ChemDraw 的 macOS Adapter 单元测试。

仅测试纯 Python 逻辑（UTI 内部映射、解析、导出特征校验、错误分类、公共接口安全校验），
不会启动或操作 ChemDraw；真实集成测试位于 test_macos_adapter_integration.py。
"""

from __future__ import annotations

import inspect
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw import ChemDrawAdapter
from adapters.chemdraw.exceptions import (
    AdapterError,
    ApplicationUnavailableError,
    DocumentTargetError,
    FileOperationError,
    OperationTimeoutError,
    UnsupportedFormatError,
    UserInteractionRequiredError,
)
from adapters.chemdraw.macos import applescript_adapter as mac_module
from adapters.chemdraw.macos.applescript_adapter import (
    CAPABILITIES,
    CLEAN_SELECTION_WARNING,
    MACOS_FORMAT_UTI,
    MacOSAppleScriptAdapter,
    _OsascriptResult,
)
from adapters.chemdraw.models import (
    Capability,
    DocumentHandle,
    ErrorCode,
    Format,
)


class MacOSAdapterUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.workspace = self.base / "workspace"
        self.input_dir = self.workspace / "input"
        self.intermediate_dir = self.workspace / "intermediate"
        self.output_dir = self.workspace / "output"
        for directory in (self.input_dir, self.intermediate_dir, self.output_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.source = self.input_dir / "source.cdxml"
        self.source.write_text("<?xml version=\"1.0\"?><CDXML/>", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_uti_internal_mapping_exact(self) -> None:
        self.assertEqual(
            dict(MACOS_FORMAT_UTI),
            {
                Format.CDXML: "com.perkinelmer.cdxml",
                Format.MOL: "com.mdli.molfile",
                Format.SDF: "com.mdli.sketchfile",
                Format.PDF: "com.adobe.pdf",
            },
        )
        self.assertEqual(set(MACOS_FORMAT_UTI), set(Format))

    def test_capabilities_only_verified(self) -> None:
        self.assertEqual(
            CAPABILITIES,
            frozenset(
                {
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
                }
            ),
        )
        joined = " ".join(cap.value for cap in CAPABILITIES)
        for forbidden in ("molecule", "local_selection", "cold_start", "launch", "rdkit"):
            self.assertNotIn(forbidden, joined)

    def test_parse_documents(self) -> None:
        stdout = (
            "6.70523968E+8 | a.cdxml | /tmp/a.cdxml | true\n"
            "123 | b.cdxml | /tmp/b cdxml | false\n"
            "\n"
            "not-a-valid-line\n"
        )
        docs = MacOSAppleScriptAdapter._parse_documents(stdout)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[0].doc_id, "6.70523968E+8")
        self.assertEqual(docs[0].name, "a.cdxml")
        self.assertTrue(docs[0].modified)
        self.assertFalse(docs[1].modified)
        self.assertEqual(MacOSAppleScriptAdapter._parse_documents("\n\n"), [])

    def test_validate_export_features(self) -> None:
        valid = self.base / "valid.cdxml"
        valid.write_text("<?xml version=\"1.0\"?><CDXML/>", encoding="utf-8")
        self.assertTrue(MacOSAppleScriptAdapter._validate_export(valid, Format.CDXML)["valid"])

        broken = self.base / "broken.cdxml"
        broken.write_text("<CDXML>", encoding="utf-8")
        self.assertFalse(MacOSAppleScriptAdapter._validate_export(broken, Format.CDXML)["valid"])

        missing = self.base / "missing.cdxml"
        self.assertFalse(MacOSAppleScriptAdapter._validate_export(missing, Format.CDXML)["valid"])

        mol = self.base / "valid.mol"
        mol.write_text(
            "name\n  test\ncomment\n  0  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n",
            encoding="utf-8",
        )
        self.assertTrue(MacOSAppleScriptAdapter._validate_export(mol, Format.MOL)["valid"])
        bad_mol = self.base / "bad.mol"
        bad_mol.write_text("not a mol", encoding="utf-8")
        self.assertFalse(MacOSAppleScriptAdapter._validate_export(bad_mol, Format.MOL)["valid"])

        sdf = self.base / "valid.sdf"
        sdf.write_text(
            "name\n  test\ncomment\n  0  0  0  0  0  0  0  0  0  0999 V2000\nM  END\n$$$$\n",
            encoding="utf-8",
        )
        self.assertTrue(MacOSAppleScriptAdapter._validate_export(sdf, Format.SDF)["valid"])

        pdf = self.base / "valid.pdf"
        pdf.write_bytes(b"%PDF-1.3\n...\n%%EOF\n")
        self.assertTrue(MacOSAppleScriptAdapter._validate_export(pdf, Format.PDF)["valid"])
        bad_pdf = self.base / "bad.pdf"
        bad_pdf.write_bytes(b"not a pdf")
        self.assertFalse(MacOSAppleScriptAdapter._validate_export(bad_pdf, Format.PDF)["valid"])

    def test_check_availability_not_installed_does_not_call_chemdraw(self) -> None:
        adapter = MacOSAppleScriptAdapter(
            workspace_root=self.workspace,
            app_path=self.base / "NoSuchChemDraw.app",
        )
        result = adapter.check_availability()
        self.assertTrue(result.success)
        self.assertIsNone(result.error)
        self.assertIsNotNone(result.data)
        assert result.data is not None
        self.assertFalse(result.data.available)
        self.assertFalse(result.data.installed)
        self.assertFalse(result.data.running)
        self.assertFalse(result.data.responsive)
        self.assertIsNone(result.data.version)
        self.assertEqual(result.data.reason, "not_installed")
        self.assertEqual(result.data.capabilities, CAPABILITIES)
        self.assertEqual(result.metadata.operation, "check_availability")
        self.assertGreaterEqual(result.metadata.duration_ms, 0.0)

    def test_classification_without_chemdraw(self) -> None:
        adapter = MacOSAppleScriptAdapter(
            workspace_root=self.workspace,
            app_path=self.base / "NoSuchChemDraw.app",
        )

        def make_result(**kwargs: object) -> _OsascriptResult:
            defaults: dict[str, object] = {
                "stdout": "",
                "stderr": "",
                "returncode": 0,
                "duration_seconds": 0.01,
                "timed_out": False,
                "launch_error": None,
            }
            defaults.update(kwargs)
            return _OsascriptResult(**defaults)  # type: ignore[arg-type]

        adapter._raise_on_failure(make_result(), "test")
        with self.assertRaises(OperationTimeoutError):
            adapter._raise_on_failure(make_result(timed_out=True, returncode=None), "test")
        with self.assertRaises(UserInteractionRequiredError):
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="execution error: Not authorized to send Apple events (-1743)"),
                "test",
            )
        with self.assertRaises(OperationTimeoutError):
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="execution error: AppleEvent timed out (-1712)"),
                "test",
            )
        with self.assertRaises(ApplicationUnavailableError):
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="Application isn't running (-600)"),
                "test",
            )
        with self.assertRaises(DocumentTargetError):
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="execution error: Can’t get document (-1728)"),
                "test",
            )
        with self.assertRaises(FileOperationError):
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="execution error: Can’t get file (-1728)"),
                "test",
                not_found_error=FileOperationError,
            )
        with self.assertRaises(AdapterError) as ctx:
            adapter._raise_on_failure(
                make_result(returncode=1, stderr="some raw platform stderr"),
                "test",
            )
        self.assertNotIn("some raw platform stderr", str(ctx.exception))
        self.assertEqual(ctx.exception.code, ErrorCode.ADAPTER_ERROR)

    def test_public_safety_results_without_chemdraw(self) -> None:
        adapter = MacOSAppleScriptAdapter(
            workspace_root=self.workspace,
            app_path=self.base / "NoSuchChemDraw.app",
        )

        # 越界打开在调用 ChemDraw 之前被拒绝。
        result = adapter.open_document(self.base / "outside.cdxml")
        self.assertFalse(result.success)
        self.assertIsNone(result.data)
        self.assertIsNotNone(result.error)
        assert result.error is not None
        self.assertEqual(result.error.code, ErrorCode.WORKSPACE_VIOLATION)
        self.assertEqual(result.error.category, "WorkspaceViolationError")

        # 非 CDXML 打开在调用 ChemDraw 之前被拒绝。
        mol = self.input_dir / "x.mol"
        mol.write_text("x", encoding="utf-8")
        result = adapter.open_document(mol)
        self.assertFalse(result.success)
        assert result.error is not None
        self.assertEqual(result.error.code, ErrorCode.UNSUPPORTED_FORMAT)

        # 未登记句柄的修改/关闭操作被拒绝，不触碰任何文档。
        fake = DocumentHandle(token="not-registered", path=self.source.resolve(), display_name="source.cdxml")
        for method, args in (
            (adapter.read_selection, ()),
            (adapter.select_all, ()),
            (adapter.clean_document, ()),
            (adapter.clean_selection, ()),
            (adapter.close_document, ()),
            (adapter.save_document, (self.output_dir / "out.mol", "mol")),
        ):
            res = method(fake, *args)
            self.assertFalse(res.success)
            assert res.error is not None
            self.assertEqual(res.error.code, ErrorCode.DOCUMENT_TARGET)

        clean_sel = adapter.clean_selection(fake)
        self.assertIn(CLEAN_SELECTION_WARNING, clean_sel.metadata.warnings)

    def test_public_method_signatures_do_not_expose_platform_details(self) -> None:
        adapter = MacOSAppleScriptAdapter(workspace_root=self.workspace)
        self.assertIsInstance(adapter, ChemDrawAdapter)
        public_methods = [
            "check_availability",
            "open_document",
            "save_document",
            "read_selection",
            "select_all",
            "clean_document",
            "clean_selection",
            "close_document",
        ]
        forbidden = {"script", "applescript", "osascript", "uti", "bundle_id", "app_path"}
        for name in public_methods:
            sig = inspect.signature(getattr(adapter, name))
            params = {p.lower() for p in sig.parameters}
            self.assertEqual(params & forbidden, set(), f"{name} exposes platform parameter")


if __name__ == "__main__":
    unittest.main(verbosity=2)
