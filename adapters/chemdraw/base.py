"""ChemDraw Adapter 跨平台统一接口与可复用路径安全策略。

公共层不出现 AppleScript、osascript、UTI、Bundle ID 等平台细节。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from .exceptions import (
    FileOperationError,
    UnsupportedFormatError,
    WorkspaceViolationError,
)
from .models import (
    EXTENSION_BY_FORMAT,
    AdapterResult,
    AvailabilityInfo,
    CleanOutcome,
    DocumentHandle,
    ExportedFile,
    Format,
    SelectionInfo,
)


def coerce_format(value: Format | str) -> Format:
    """将公共逻辑格式名规范化为 Format；未知格式返回 UnsupportedFormatError。"""
    if isinstance(value, Format):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        try:
            return Format(normalized)
        except ValueError as exc:
            raise UnsupportedFormatError(
                "不支持的导出格式",
                details={"format": value, "supported_formats": [f.value for f in Format]},
            ) from exc
    raise UnsupportedFormatError("导出格式参数类型无效")


def validate_output_extension(path: Path, fmt: Format) -> None:
    """要求输出文件扩展名与逻辑格式一致，否则抛 UnsupportedFormatError。"""
    expected = EXTENSION_BY_FORMAT[fmt]
    if path.suffix.lower() != expected:
        raise UnsupportedFormatError(
            "输出文件扩展名与导出格式不匹配",
            details={
                "format": fmt.value,
                "expected_suffix": expected,
                "actual_suffix": path.suffix,
            },
        )


class WorkspacePolicy:
    """workspace 目录边界与文件覆盖规则（纯 Python，无平台依赖）。

    - workspace/input 只读；
    - workspace/intermediate 与 workspace/output 可写；
    - workspace 之外禁止打开与写入；
    - 默认不覆盖既有文件；overwrite=True 也不能覆盖源文档或 input；
    - 所有路径在检查前先 resolve，防止 ../ 与符号链接逃逸。
    """

    READONLY_SUBDIRS = ("input",)
    WRITABLE_SUBDIRS = ("intermediate", "output")

    def __init__(self, workspace_root: Path | str) -> None:
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        self.input_root = (self.workspace_root / "input").resolve()
        self.writable_roots: tuple[Path, ...] = tuple(
            (self.workspace_root / name).resolve() for name in self.WRITABLE_SUBDIRS
        )

    @staticmethod
    def _resolve(path: Path | str) -> Path:
        try:
            return Path(path).expanduser().resolve()
        except (OSError, RuntimeError) as exc:
            raise FileOperationError(
                "无法解析文件路径",
                details={"reason": "path_resolve_failed"},
            ) from exc

    def resolve_for_open(self, path: Path | str) -> Path:
        resolved = self._resolve(path)
        if not resolved.is_relative_to(self.workspace_root):
            raise WorkspaceViolationError(
                "打开路径必须位于项目 workspace 范围内",
                details={"reason": "outside_workspace"},
            )
        if not resolved.exists():
            raise FileOperationError(
                "输入文件不存在",
                details={"reason": "not_found"},
            )
        if not resolved.is_file():
            raise FileOperationError(
                "输入路径不是普通文件",
                details={"reason": "not_a_file"},
            )
        return resolved

    def resolve_for_write(
        self,
        output_path: Path | str,
        *,
        source_path: Path | str | None = None,
        overwrite: bool = False,
    ) -> Path:
        resolved = self._resolve(output_path)

        if not resolved.is_relative_to(self.workspace_root):
            raise WorkspaceViolationError(
                "输出路径必须位于项目 workspace 范围内",
                details={"reason": "outside_workspace"},
            )
        if not any(resolved.is_relative_to(root) for root in self.writable_roots):
            raise WorkspaceViolationError(
                "输出路径必须位于 workspace/intermediate 或 workspace/output",
                details={"reason": "not_writable_directory"},
            )
        if resolved.is_relative_to(self.input_root):
            raise WorkspaceViolationError(
                "workspace/input 为只读目录，禁止写入",
                details={"reason": "input_read_only"},
            )

        if source_path is not None:
            source_resolved = self._resolve(source_path)
            if resolved == source_resolved:
                raise WorkspaceViolationError(
                    "输出路径不能与源文档路径相同",
                    details={"reason": "source_overwrite_forbidden"},
                )

        parent = resolved.parent
        if not parent.exists() or not parent.is_dir():
            raise FileOperationError(
                "输出目录不存在",
                details={"reason": "parent_not_found"},
            )

        if resolved.exists():
            if resolved.is_dir():
                raise FileOperationError(
                    "输出路径是目录，不能作为文件写入",
                    details={"reason": "output_is_directory"},
                )
            if not overwrite:
                raise FileOperationError(
                    "输出文件已存在且未允许覆盖",
                    details={"reason": "output_exists"},
                )

        return resolved


class ChemDrawAdapter(ABC):
    """ChemDraw 跨平台统一能力接口。"""

    @abstractmethod
    def check_availability(self) -> AdapterResult[AvailabilityInfo]:
        raise NotImplementedError

    @abstractmethod
    def open_document(self, path: Path | str) -> AdapterResult[DocumentHandle]:
        raise NotImplementedError

    @abstractmethod
    def save_document(
        self,
        document: DocumentHandle,
        output_path: Path | str,
        format: Format | str,
        *,
        overwrite: bool = False,
    ) -> AdapterResult[ExportedFile]:
        raise NotImplementedError

    @abstractmethod
    def read_selection(self, document: DocumentHandle) -> AdapterResult[SelectionInfo]:
        raise NotImplementedError

    @abstractmethod
    def select_all(self, document: DocumentHandle) -> AdapterResult[None]:
        raise NotImplementedError

    @abstractmethod
    def clean_document(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        raise NotImplementedError

    @abstractmethod
    def clean_selection(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        raise NotImplementedError

    @abstractmethod
    def close_document(self, document: DocumentHandle) -> AdapterResult[None]:
        raise NotImplementedError
