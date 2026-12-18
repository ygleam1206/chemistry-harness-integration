"""Chemistry Harness 端到端工作流。

使用延迟导入，避免以 `python -m workflows.chemdraw_to_3d` 启动时
模块在被 runpy 执行前就被包 `__init__` 预先导入产生 RuntimeWarning。
"""

from __future__ import annotations

from typing import Any

__all__ = ["run_chemdraw_to_3d_workflow"]


def __getattr__(name: str) -> Any:
    if name == "run_chemdraw_to_3d_workflow":
        from .chemdraw_to_3d import run_chemdraw_to_3d_workflow

        return run_chemdraw_to_3d_workflow
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
