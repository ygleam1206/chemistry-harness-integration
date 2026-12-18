"""ChemDraw 标准工具（平台细节由 Adapter 内部封装）。

所有工具返回纯 JSON 可序列化字典：success / data / error / metadata。
文档通过 Adapter 签发的稳定 document_token 引用，不向 Agent 暴露内部句柄或平台索引。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.chemdraw import (
    AdapterResult,
    ChemDrawAdapter,
    DocumentHandle,
    ErrorCode,
)
from adapters.chemdraw.macos import MacOSAppleScriptAdapter
from harness.config import get_workspace_root
from harness.serialization import error_result, result_to_dict


class ChemDrawToolset:
    """ChemDraw Tools 集合，持有一个 Adapter 与受管文档令牌表。"""

    TOOL_NAMES: tuple[str, ...] = (
        "chemdraw_check_availability",
        "chemdraw_open_document",
        "chemdraw_read_selection",
        "chemdraw_select_all",
        "chemdraw_clean_document",
        "chemdraw_save_document",
        "chemdraw_close_document",
        "chemdraw_clean_selection",
    )

    def __init__(
        self,
        adapter: ChemDrawAdapter | None = None,
        workspace_root: Path | str | None = None,
    ) -> None:
        self.adapter = adapter or MacOSAppleScriptAdapter(
            workspace_root=workspace_root or get_workspace_root()
        )
        self._handles: dict[str, DocumentHandle] = {}

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    def check_availability(self) -> dict[str, Any]:
        result = self.adapter.check_availability()
        return self._serialize(result, "chemdraw_check_availability")

    def open_document(self, path: str) -> dict[str, Any]:
        result = self.adapter.open_document(path)
        payload = self._serialize(result, "chemdraw_open_document")
        if result.success and isinstance(result.data, DocumentHandle):
            handle = result.data
            self._handles[handle.token] = handle
            payload["data"] = {
                "document_token": handle.token,
                "path": str(handle.path),
                "display_name": handle.display_name,
            }
        return payload

    def read_selection(self, document_token: str) -> dict[str, Any]:
        handle, failure = self._require_handle(document_token, "chemdraw_read_selection", "read_selection")
        if failure is not None:
            return failure
        assert handle is not None
        return self._serialize(
            self.adapter.read_selection(handle),
            "chemdraw_read_selection",
        )

    def select_all(self, document_token: str) -> dict[str, Any]:
        handle, failure = self._require_handle(document_token, "chemdraw_select_all", "select_all")
        if failure is not None:
            return failure
        assert handle is not None
        return self._serialize(self.adapter.select_all(handle), "chemdraw_select_all")

    def clean_document(self, document_token: str) -> dict[str, Any]:
        handle, failure = self._require_handle(document_token, "chemdraw_clean_document", "clean_document")
        if failure is not None:
            return failure
        assert handle is not None
        return self._serialize(
            self.adapter.clean_document(handle),
            "chemdraw_clean_document",
        )

    def clean_selection(self, document_token: str) -> dict[str, Any]:
        handle, failure = self._require_handle(
            document_token, "chemdraw_clean_selection", "clean_selection"
        )
        if failure is not None:
            return failure
        assert handle is not None
        return self._serialize(
            self.adapter.clean_selection(handle),
            "chemdraw_clean_selection",
        )

    def save_document(
        self,
        document_token: str,
        output_path: str,
        format: str,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        handle, failure = self._require_handle(document_token, "chemdraw_save_document", "save_document")
        if failure is not None:
            return failure
        assert handle is not None
        result = self.adapter.save_document(
            handle,
            output_path,
            format,
            overwrite=overwrite,
        )
        return self._serialize(result, "chemdraw_save_document")

    def close_document(self, document_token: str) -> dict[str, Any]:
        handle, failure = self._require_handle(document_token, "chemdraw_close_document", "close_document")
        if failure is not None:
            return failure
        assert handle is not None
        result = self.adapter.close_document(handle)
        payload = self._serialize(result, "chemdraw_close_document")
        if result.success:
            # close_document 成功时移除令牌，后续请求不能继续使用已关闭文档。
            self._handles.pop(document_token, None)
        return payload

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _require_handle(
        self,
        document_token: Any,
        tool_name: str,
        operation: str,
    ) -> tuple[DocumentHandle | None, dict[str, Any] | None]:
        if not isinstance(document_token, str) or not document_token:
            return None, error_result(
                tool_name=tool_name,
                operation=operation,
                code=ErrorCode.DOCUMENT_TARGET,
                category="ToolInputError",
                message="document_token 必须是非空字符串",
                details={"reason": "invalid_document_token"},
        )
        handle = self._handles.get(document_token)
        if handle is None:
            return None, error_result(
                tool_name=tool_name,
                operation=operation,
                code=ErrorCode.DOCUMENT_TARGET,
                category="ToolInputError",
                message="未知或已关闭的 document_token",
                details={"reason": "unknown_document_token", "document_token": document_token},
            )
        return handle, None

    @staticmethod
    def _serialize(result: AdapterResult[Any], tool_name: str) -> dict[str, Any]:
        return result_to_dict(result, tool_name=tool_name)
