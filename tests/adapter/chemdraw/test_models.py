"""不依赖 ChemDraw 的公共模型与异常单元测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw.base import coerce_format, validate_output_extension
from adapters.chemdraw.exceptions import (
    AdapterError,
    ApplicationUnavailableError,
    DocumentTargetError,
    FileOperationError,
    OperationTimeoutError,
    SelectionEmptyError,
    UnsupportedFormatError,
    UserInteractionRequiredError,
    WorkspaceViolationError,
)
from adapters.chemdraw.models import (
    EXTENSION_BY_FORMAT,
    AdapterErrorInfo,
    AdapterResult,
    AvailabilityInfo,
    Capability,
    CleanOutcome,
    DocumentHandle,
    ErrorCode,
    Format,
    OperationMetadata,
    SelectionInfo,
)


class ModelTests(unittest.TestCase):
    def test_format_and_extension_mapping(self) -> None:
        self.assertEqual([f.value for f in Format], ["cdxml", "mol", "sdf", "pdf"])
        self.assertEqual(EXTENSION_BY_FORMAT[Format.CDXML], ".cdxml")
        self.assertEqual(EXTENSION_BY_FORMAT[Format.MOL], ".mol")
        self.assertEqual(EXTENSION_BY_FORMAT[Format.SDF], ".sdf")
        self.assertEqual(EXTENSION_BY_FORMAT[Format.PDF], ".pdf")

    def test_coerce_format_accepts_logical_names_only(self) -> None:
        self.assertIs(coerce_format("cdxml"), Format.CDXML)
        self.assertIs(coerce_format(" MOL "), Format.MOL)
        self.assertIs(coerce_format(Format.SDF), Format.SDF)
        with self.assertRaises(UnsupportedFormatError) as ctx:
            coerce_format("svg")
        self.assertEqual(ctx.exception.code, ErrorCode.UNSUPPORTED_FORMAT)
        with self.assertRaises(UnsupportedFormatError):
            coerce_format(123)  # type: ignore[arg-type]

    def test_validate_output_extension(self) -> None:
        validate_output_extension(Path("out.cdxml"), Format.CDXML)
        validate_output_extension(Path("out.CDXMl"), Format.CDXML)
        with self.assertRaises(UnsupportedFormatError) as ctx:
            validate_output_extension(Path("out.mol"), Format.CDXML)
        self.assertEqual(ctx.exception.code, ErrorCode.UNSUPPORTED_FORMAT)
        self.assertEqual(ctx.exception.details.get("expected_suffix"), ".cdxml")

    def test_adapter_result_invariants(self) -> None:
        metadata = OperationMetadata(operation="open_document", duration_ms=12.5, target_path="/x")
        ok = AdapterResult.ok("payload", metadata)
        self.assertTrue(ok.success)
        self.assertEqual(ok.data, "payload")
        self.assertIsNone(ok.error)
        self.assertIs(ok.metadata, metadata)

        error = AdapterErrorInfo(
            code=ErrorCode.FILE_OPERATION,
            category="FileOperationError",
            message="missing",
            retryable=False,
            details={"reason": "not_found"},
        )
        failed = AdapterResult.fail(error, metadata)
        self.assertFalse(failed.success)
        self.assertIsNone(failed.data)
        self.assertIs(failed.error, error)
        self.assertIs(failed.metadata, metadata)

    def test_document_handle_uses_adapter_token_and_resolved_path(self) -> None:
        h1 = DocumentHandle(token="adapter-token-1", path=Path("/tmp/a.cdxml"), display_name="a.cdxml")
        h2 = DocumentHandle(token="adapter-token-2", path=Path("/tmp/a.cdxml"), display_name="a.cdxml")
        self.assertNotEqual(h1, h2)
        self.assertNotEqual(h1.token, "1")
        self.assertEqual(h1.path, Path("/tmp/a.cdxml"))
        with self.assertRaises(Exception):
            h1.token = "changed"  # type: ignore[misc]

    def test_selection_info_preserves_empty_raw_values(self) -> None:
        info = SelectionInfo(
            smiles="",
            molecular_formula="C2H6O",
            molecular_weight=46.07,
            exact_mass=46.0419,
            elemental_analysis="",
        )
        self.assertEqual(info.smiles, "")
        self.assertEqual(info.elemental_analysis, "")
        self.assertNotEqual(info.smiles, None)

    def test_clean_outcome_separates_command_acceptance_and_layout_change(self) -> None:
        outcome = CleanOutcome(
            scope="document",
            document_path="/tmp/a.cdxml",
            command_accepted=True,
        )
        self.assertTrue(outcome.command_accepted)
        self.assertIsNone(outcome.layout_changed)
        selection = CleanOutcome(
            scope="selection",
            document_path="/tmp/a.cdxml",
            command_accepted=True,
            layout_changed=False,
        )
        self.assertEqual(selection.scope, "selection")
        self.assertFalse(selection.layout_changed)

    def test_availability_and_capabilities(self) -> None:
        info = AvailabilityInfo(
            available=False,
            installed=True,
            running=False,
            responsive=False,
            version="22.0.0.22",
            capabilities=frozenset({Capability.OPEN_DOCUMENT}),
            reason="not_running",
        )
        self.assertFalse(info.available)
        self.assertIn(Capability.OPEN_DOCUMENT, info.capabilities)


class ExceptionTests(unittest.TestCase):
    def test_stable_error_codes(self) -> None:
        self.assertEqual(
            {code.value for code in ErrorCode},
            {
                "ADAPTER_ERROR",
                "APPLICATION_UNAVAILABLE",
                "OPERATION_TIMEOUT",
                "FILE_OPERATION",
                "WORKSPACE_VIOLATION",
                "UNSUPPORTED_FORMAT",
                "SELECTION_EMPTY",
                "DOCUMENT_TARGET",
                "CAPABILITY_NOT_SUPPORTED",
                "USER_INTERACTION_REQUIRED",
            },
        )

    def test_exception_to_error_info_mapping(self) -> None:
        cases = [
            (AdapterError("x"), ErrorCode.ADAPTER_ERROR, "AdapterError", False),
            (ApplicationUnavailableError("x"), ErrorCode.APPLICATION_UNAVAILABLE, "ApplicationUnavailableError", True),
            (OperationTimeoutError("x"), ErrorCode.OPERATION_TIMEOUT, "OperationTimeoutError", False),
            (FileOperationError("x"), ErrorCode.FILE_OPERATION, "FileOperationError", False),
            (WorkspaceViolationError("x"), ErrorCode.WORKSPACE_VIOLATION, "WorkspaceViolationError", False),
            (UnsupportedFormatError("x"), ErrorCode.UNSUPPORTED_FORMAT, "UnsupportedFormatError", False),
            (SelectionEmptyError("x"), ErrorCode.SELECTION_EMPTY, "SelectionEmptyError", False),
            (DocumentTargetError("x"), ErrorCode.DOCUMENT_TARGET, "DocumentTargetError", False),
            (UserInteractionRequiredError("x"), ErrorCode.USER_INTERACTION_REQUIRED, "UserInteractionRequiredError", False),
        ]
        for exc, code, category, retryable in cases:
            info = exc.to_info()
            self.assertEqual(info.code, code)
            self.assertEqual(info.category, category)
            self.assertEqual(info.message, "x")
            self.assertEqual(info.retryable, retryable)
            self.assertIsInstance(info.details, dict)

    def test_details_and_retryable_override(self) -> None:
        exc = FileOperationError("bad path", details={"reason": "output_exists"}, retryable=True)
        info = exc.to_info()
        self.assertTrue(info.retryable)
        self.assertEqual(info.details["reason"], "output_exists")
        self.assertIsInstance(exc, AdapterError)

    def test_workspace_violation_is_file_operation_subclass(self) -> None:
        self.assertTrue(issubclass(WorkspaceViolationError, FileOperationError))
        self.assertEqual(WorkspaceViolationError("x").code, ErrorCode.WORKSPACE_VIOLATION)


if __name__ == "__main__":
    unittest.main(verbosity=2)
