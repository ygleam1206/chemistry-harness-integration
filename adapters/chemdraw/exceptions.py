"""ChemDraw Adapter 内部强类型异常层级。

公共方法边界统一捕获 AdapterError 并转换为 AdapterResult.error；
不向调用方泄漏平台脚本或原始错误文本。
"""

from __future__ import annotations

from typing import Mapping

from .models import AdapterErrorInfo, ErrorCode


class AdapterError(Exception):
    """所有 Adapter 已知错误的基类。"""

    code: ErrorCode = ErrorCode.ADAPTER_ERROR
    default_retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        details: Mapping[str, object] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, object] = dict(details or {})
        self.retryable = self.default_retryable if retryable is None else retryable

    def to_info(self) -> AdapterErrorInfo:
        return AdapterErrorInfo(
            code=self.code,
            category=type(self).__name__,
            message=self.message,
            retryable=self.retryable,
            details=dict(self.details),
        )


class ApplicationUnavailableError(AdapterError):
    code = ErrorCode.APPLICATION_UNAVAILABLE
    default_retryable = True


class OperationTimeoutError(AdapterError):
    code = ErrorCode.OPERATION_TIMEOUT
    default_retryable = False


class FileOperationError(AdapterError):
    code = ErrorCode.FILE_OPERATION
    default_retryable = False


class WorkspaceViolationError(FileOperationError):
    code = ErrorCode.WORKSPACE_VIOLATION
    default_retryable = False


class UnsupportedFormatError(AdapterError):
    code = ErrorCode.UNSUPPORTED_FORMAT
    default_retryable = False


class SelectionEmptyError(AdapterError):
    code = ErrorCode.SELECTION_EMPTY
    default_retryable = False


class DocumentTargetError(AdapterError):
    code = ErrorCode.DOCUMENT_TARGET
    default_retryable = False


class CapabilityNotSupportedError(AdapterError):
    code = ErrorCode.CAPABILITY_NOT_SUPPORTED
    default_retryable = False


class UserInteractionRequiredError(AdapterError):
    code = ErrorCode.USER_INTERACTION_REQUIRED
    default_retryable = False
