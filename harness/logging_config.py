"""日志配置。

统一输出到 stderr，避免在 STDIO MCP 场景污染协议 stdout。
"""

from __future__ import annotations

import logging
import os
import sys

ROOT_LOGGER_NAME = "chemistry_harness"
_CONFIGURED = False


def configure_logging(level: str | None = None) -> logging.Logger:
    """配置 chemistry_harness 日志命名空间并返回其 logger。

    日志只写入 stderr。默认级别 INFO，可用 CHEMISTRY_HARNESS_LOG_LEVEL 覆盖。
    """
    global _CONFIGURED
    logger = logging.getLogger(ROOT_LOGGER_NAME)
    if not _CONFIGURED:
        effective = (level or os.environ.get("CHEMISTRY_HARNESS_LOG_LEVEL") or "INFO").upper()
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s: %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
        logger.setLevel(getattr(logging, effective, logging.INFO))
        logger.propagate = False
        _CONFIGURED = True
    elif level:
        logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """获取 chemistry_harness 子 logger。"""
    configure_logging()
    if not name:
        return logging.getLogger(ROOT_LOGGER_NAME)
    if name == ROOT_LOGGER_NAME or name.startswith(f"{ROOT_LOGGER_NAME}."):
        return logging.getLogger(name)
    return logging.getLogger(f"{ROOT_LOGGER_NAME}.{name}")
