"""将 AdapterResult 及数据模型转换为 JSON 可序列化结构。

MCP/工具层只能向外部返回纯 Python 基本类型，不能暴露 RDKit Mol、Path 或异常对象。
"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from adapters.chemdraw.models import AdapterResult


def to_jsonable(value: Any) -> Any:
    """递归转换为 JSON 可序列化类型（dict/list/str/int/float/bool/None）。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: to_jsonable(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(val) for key, val in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def result_to_dict(result: AdapterResult[Any], *, tool_name: str | None = None) -> dict[str, Any]:
    """把 AdapterResult 转换为包含 success/data/error/metadata 的纯字典。"""
    payload: dict[str, Any] = {
        "success": bool(result.success),
        "data": to_jsonable(result.data),
        "error": to_jsonable(result.error),
        "metadata": to_jsonable(result.metadata),
    }
    if tool_name:
        payload["metadata"]["tool"] = tool_name
    return payload


def error_result(
    *,
    tool_name: str,
    operation: str,
    code: Any,
    category: str,
    message: str,
    details: Mapping[str, Any] | None = None,
    target_path: str | None = None,
    warnings: tuple[str, ...] = (),
    duration_ms: float = 0.0,
) -> dict[str, Any]:
    """构造工具层自身校验失败时的统一返回字典。"""
    code_value = code.value if isinstance(code, Enum) else str(code)
    payload = {
        "success": False,
        "data": None,
        "error": {
            "code": code_value,
            "category": category,
            "message": message,
            "retryable": False,
            "details": dict(details or {}),
        },
        "metadata": {
            "operation": operation,
            "duration_ms": duration_ms,
            "target_path": target_path,
            "warnings": list(warnings),
            "tool": tool_name,
        },
    }
    return payload
