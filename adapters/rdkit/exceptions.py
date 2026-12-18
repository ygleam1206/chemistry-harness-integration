"""RDKit Adapter 内部异常层级。

复用 ChemDraw Adapter 的 AdapterError 基类与稳定错误码，不修改已有 ChemDraw 契约。
公共方法统一捕获并转换为 AdapterResult.error。
"""

from __future__ import annotations

from adapters.chemdraw.exceptions import AdapterError
from adapters.chemdraw.models import ErrorCode


class MoleculeParseError(AdapterError):
    """SMILES 或分子文件解析失败。"""

    code = ErrorCode.ADAPTER_ERROR


class ConformerGenerationError(AdapterError):
    """三维构象生成失败。"""

    code = ErrorCode.ADAPTER_ERROR


class ForceFieldUnsupportedError(AdapterError):
    """分子不被所选力场支持。"""

    code = ErrorCode.CAPABILITY_NOT_SUPPORTED


class ForceFieldOptimizationError(AdapterError):
    """力场优化前置条件不满足或执行失败。"""

    code = ErrorCode.ADAPTER_ERROR
