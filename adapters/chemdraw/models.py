"""ChemDraw Adapter 公共数据模型。

本模块只包含平台无关的纯数据对象与枚举，不包含 AppleScript、osascript、
UTI 或任何 macOS 平台细节。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Generic, Literal, Mapping, TypeVar

T = TypeVar("T")


class Format(StrEnum):
    """公共逻辑导出格式名称（不是平台格式标识符）。"""

    CDXML = "cdxml"
    MOL = "mol"
    SDF = "sdf"
    PDF = "pdf"


EXTENSION_BY_FORMAT: Mapping[Format, str] = {
    Format.CDXML: ".cdxml",
    Format.MOL: ".mol",
    Format.SDF: ".sdf",
    Format.PDF: ".pdf",
}


class Capability(StrEnum):
    """已验证可声明的平台能力标识。"""

    OPEN_DOCUMENT = "open_document"
    EXPORT_CDXML = "export.cdxml"
    EXPORT_MOL = "export.mol"
    EXPORT_SDF = "export.sdf"
    EXPORT_PDF = "export.pdf"
    SELECTION_READ = "selection.read"
    SELECTION_SELECT_ALL = "selection.select_all"
    CLEAN_DOCUMENT = "clean.document"
    CLEAN_SELECTION = "clean.selection"
    DOCUMENT_CLOSE = "document.close"


class ErrorCode(StrEnum):
    """稳定错误码；不将平台原始错误文本用作错误码。"""

    ADAPTER_ERROR = "ADAPTER_ERROR"
    APPLICATION_UNAVAILABLE = "APPLICATION_UNAVAILABLE"
    OPERATION_TIMEOUT = "OPERATION_TIMEOUT"
    FILE_OPERATION = "FILE_OPERATION"
    WORKSPACE_VIOLATION = "WORKSPACE_VIOLATION"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    SELECTION_EMPTY = "SELECTION_EMPTY"
    DOCUMENT_TARGET = "DOCUMENT_TARGET"
    CAPABILITY_NOT_SUPPORTED = "CAPABILITY_NOT_SUPPORTED"
    USER_INTERACTION_REQUIRED = "USER_INTERACTION_REQUIRED"


@dataclass(frozen=True)
class AdapterErrorInfo:
    """公共结果中的结构化错误信息。"""

    code: ErrorCode
    category: str
    message: str
    retryable: bool
    details: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class OperationMetadata:
    """每次公共方法调用的元数据（成功与失败均返回）。"""

    operation: str
    duration_ms: float
    target_path: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class AdapterResult(Generic[T]):
    """统一返回结果。成功时 error 为 None；失败时 data 为 None 且 error 非 None。"""

    success: bool
    data: T | None
    error: AdapterErrorInfo | None
    metadata: OperationMetadata

    @classmethod
    def ok(cls, data: T | None, metadata: OperationMetadata) -> "AdapterResult[T]":
        return cls(success=True, data=data, error=None, metadata=metadata)

    @classmethod
    def fail(cls, error: AdapterErrorInfo, metadata: OperationMetadata) -> "AdapterResult[T]":
        return cls(success=False, data=None, error=error, metadata=metadata)


@dataclass(frozen=True)
class AvailabilityInfo:
    """ChemDraw 轻量级只读可用性检查结果。"""

    available: bool
    installed: bool
    running: bool
    responsive: bool
    version: str | None
    capabilities: frozenset[Capability]
    reason: str | None = None


@dataclass(frozen=True)
class DocumentHandle:
    """由 Adapter 签发的受管文档句柄。

    token 是 Adapter 自己生成的唯一 ID，不是 ChemDraw 的 document index 或 id。
    path 是打开时校验过的规范化绝对路径（源文件身份）。
    """

    token: str
    path: Path
    display_name: str


@dataclass(frozen=True)
class SelectionInfo:
    """selection 结构属性原始值。

    成功返回时字段为 ChemDraw 返回值：空字符串/0.0 会保留；无选区属于失败结果
    (SELECTION_EMPTY)，不会用本对象表示。
    """

    smiles: str
    molecular_formula: str
    molecular_weight: float
    exact_mass: float
    elemental_analysis: str


@dataclass(frozen=True)
class ExportedFile:
    """导出文件校验摘要。"""

    path: Path
    format: Format
    size_bytes: int
    sha256: str
    validated: bool
    validation_summary: Mapping[str, object]


@dataclass(frozen=True)
class CleanOutcome:
    """clean 命令结果。

    command_accepted=True 仅表示 ChemDraw 接受命令且执行后目标文档仍可定位；
    layout_changed 默认 None，表示 Adapter 未比较布局、不声称布局发生变化。
    clean 只做二维绘图布局整理，不代表三维优化或能量最小化。
    """

    scope: Literal["document", "selection"]
    document_path: str
    command_accepted: bool
    layout_changed: bool | None = None
