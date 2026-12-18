"""不依赖 ChemDraw 的 workspace 路径安全与覆盖规则单元测试。"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from adapters.chemdraw.base import WorkspacePolicy
from adapters.chemdraw.exceptions import (
    FileOperationError,
    WorkspaceViolationError,
)
from adapters.chemdraw.models import ErrorCode


class WorkspacePolicyTests(unittest.TestCase):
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
        self.intermediate_copy = self.intermediate_dir / "copy.cdxml"
        self.intermediate_copy.write_text(self.source.read_text(encoding="utf-8"), encoding="utf-8")
        self.outside = self.base / "outside.cdxml"
        self.outside.write_text("outside", encoding="utf-8")
        self.policy = WorkspacePolicy(self.workspace)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_open_inside_workspace(self) -> None:
        self.assertEqual(self.policy.resolve_for_open(self.source), self.source.resolve())
        self.assertEqual(
            self.policy.resolve_for_open(self.intermediate_copy),
            self.intermediate_copy.resolve(),
        )

    def test_open_rejects_outside_workspace(self) -> None:
        with self.assertRaises(WorkspaceViolationError) as ctx:
            self.policy.resolve_for_open(self.outside)
        self.assertEqual(ctx.exception.code, ErrorCode.WORKSPACE_VIOLATION)

        traversal = self.input_dir / ".." / ".." / "outside.cdxml"
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_open(traversal)

    def test_open_rejects_symlink_escape(self) -> None:
        link = self.intermediate_dir / "escape.cdxml"
        os.symlink(self.outside, link)
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_open(link)

    def test_open_missing_or_directory(self) -> None:
        with self.assertRaises(FileOperationError) as ctx:
            self.policy.resolve_for_open(self.input_dir / "missing.cdxml")
        self.assertEqual(ctx.exception.details.get("reason"), "not_found")

        with self.assertRaises(FileOperationError) as ctx:
            self.policy.resolve_for_open(self.intermediate_dir)
        self.assertEqual(ctx.exception.details.get("reason"), "not_a_file")

    def test_write_allowed_in_output_and_intermediate(self) -> None:
        out = self.output_dir / "result.cdxml"
        self.assertEqual(
            self.policy.resolve_for_write(out, source_path=self.source),
            out.resolve(),
        )
        mid = self.intermediate_dir / "derived.cdxml"
        self.assertEqual(
            self.policy.resolve_for_write(mid, source_path=self.source),
            mid.resolve(),
        )

    def test_write_rejects_input_outside_and_traversal(self) -> None:
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(
                self.input_dir / "new.cdxml",
                source_path=self.source,
                overwrite=True,
            )
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(self.outside, source_path=self.source)
        traversal = self.output_dir / ".." / ".." / "outside_out.cdxml"
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(traversal, source_path=self.source)
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(self.workspace / "root_out.cdxml", overwrite=True)

    def test_write_rejects_source_path_even_with_overwrite(self) -> None:
        with self.assertRaises(WorkspaceViolationError) as ctx:
            self.policy.resolve_for_write(
                self.intermediate_copy,
                source_path=self.intermediate_copy,
                overwrite=True,
            )
        self.assertEqual(ctx.exception.details.get("reason"), "source_overwrite_forbidden")

    def test_write_rejects_symlink_to_input_or_outside(self) -> None:
        link_to_input = self.output_dir / "link_to_input.cdxml"
        os.symlink(self.source, link_to_input)
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(link_to_input, source_path=self.source, overwrite=True)

        link_to_outside = self.output_dir / "link_to_outside.cdxml"
        os.symlink(self.outside, link_to_outside)
        with self.assertRaises(WorkspaceViolationError):
            self.policy.resolve_for_write(link_to_outside, source_path=self.source, overwrite=True)

    def test_overwrite_defaults_false_and_true_only_for_derived_output(self) -> None:
        existing = self.output_dir / "existing.cdxml"
        existing.write_text("old", encoding="utf-8")
        with self.assertRaises(FileOperationError) as ctx:
            self.policy.resolve_for_write(existing, source_path=self.source, overwrite=False)
        self.assertEqual(ctx.exception.details.get("reason"), "output_exists")

        self.assertEqual(
            self.policy.resolve_for_write(existing, source_path=self.source, overwrite=True),
            existing.resolve(),
        )

    def test_write_rejects_directory_and_missing_parent(self) -> None:
        directory = self.output_dir / "subdir"
        directory.mkdir()
        with self.assertRaises(FileOperationError) as ctx:
            self.policy.resolve_for_write(directory, source_path=self.source, overwrite=True)
        self.assertEqual(ctx.exception.details.get("reason"), "output_is_directory")

        with self.assertRaises(FileOperationError) as ctx:
            self.policy.resolve_for_write(
                self.output_dir / "missing_dir" / "out.cdxml",
                source_path=self.source,
            )
        self.assertEqual(ctx.exception.details.get("reason"), "parent_not_found")


if __name__ == "__main__":
    unittest.main(verbosity=2)
