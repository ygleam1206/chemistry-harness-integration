"""Chemistry Harness 共享配置。

集中管理项目路径、workspace 入口和默认参数，避免各模块各自硬编码路径。
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def get_project_root() -> Path:
    """返回项目根目录（固定为源码所在目录）。"""
    return PROJECT_ROOT


def get_workspace_root() -> Path:
    """返回 workspace 根目录。

    默认使用 <project>/workspace；可通过环境变量 CHEMISTRY_HARNESS_WORKSPACE 覆盖，
    便于测试或部署到独立数据目录。
    """
    override = os.environ.get("CHEMISTRY_HARNESS_WORKSPACE")
    if override:
        return Path(override).expanduser().resolve()
    return (PROJECT_ROOT / "workspace").resolve()


DEFAULT_SEED = 42
DEFAULT_FORCE_FIELD = "MMFF94"
DEFAULT_MAX_ITERATIONS = 200
DEFAULT_CHEMDRAW_TIMEOUT_SECONDS = 30.0
DEFAULT_CHEMDRAW_PROBE_TIMEOUT_SECONDS = 5.0


def ensure_workspace_dirs(workspace_root: Path | None = None) -> Path:
    """创建 workspace 的标准子目录，但不改动已有文件。"""
    root = Path(workspace_root).expanduser().resolve() if workspace_root else get_workspace_root()
    for name in ("input", "intermediate", "output"):
        (root / name).mkdir(parents=True, exist_ok=True)
    return root
