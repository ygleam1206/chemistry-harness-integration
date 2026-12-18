#!/usr/bin/env python3
"""M1 实验：ChemDraw macOS AppleScript 运行时最小验证。

只读验证：
1. 检查 ChemDraw 应用包与 Info.plist 元数据；
2. 通过 osascript 读取 ChemDraw 版本号。

不修改应用包、系统设置或 ChemDraw 配置，也不依赖任何第三方库。
"""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

APP_PATH = Path("/Applications/ChemDraw 22.0.0.app")
BUNDLE_ID = "com.perkinelmer.ChemDraw.22"
TIMEOUT_SECONDS = 30

APPLESCRIPT_SOURCE = f'''tell application id "{BUNDLE_ID}"
    get version
end tell
'''

# 常见错误特征：TCC 自动化权限被拒绝、超时、Gatekeeper/签名问题
PERMISSION_ERROR_PATTERNS = (
    "-1743",  # errAEEventNotPermitted
    "Not authorized to send Apple events",
    "not allowed to send Apple events",
    "Automation",
)
TIMEOUT_ERROR_PATTERNS = (
    "-1712",  # errAETimeout
    "timed out",
    "AppleEvent timed out",
)
GATEKEEPER_ERROR_PATTERNS = (
    "Gatekeeper",
    "not signed",
    "damaged",
    "cannot be opened",
    "Unable to launch",
)


@dataclass
class EnvironmentReport:
    """ChemDraw 本地静态环境检查结果。"""

    app_exists: bool
    plist_readable: bool
    bundle_id: Optional[str]
    version: Optional[str]
    short_version: Optional[str]
    running_pids: list[int]
    errors: list[str]


@dataclass
class AppleScriptResult:
    """osascript 单次执行结果。"""

    command: list[str]
    stdout: str
    stderr: str
    returncode: Optional[int]
    duration_seconds: float
    timed_out: bool
    exception: Optional[str]


def is_chemdraw_running() -> tuple[list[int], Optional[str]]:
    """通过系统 pgrep 检查 ChemDraw 进程（只读）。"""
    try:
        proc = subprocess.run(
            ["pgrep", "-f", "ChemDraw"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"pgrep 调用失败: {exc}"

    # pgrep 无匹配时返回 1，属于正常情况
    if proc.returncode not in (0, 1):
        return [], f"pgrep 返回码异常 {proc.returncode}: {proc.stderr.strip()}"

    pids = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids, None


def check_environment() -> EnvironmentReport:
    """检查应用包存在性与 Info.plist 元数据。"""
    errors: list[str] = []

    app_exists = APP_PATH.exists()
    if not app_exists:
        errors.append(f"应用不存在: {APP_PATH}")
        return EnvironmentReport(
            app_exists=False,
            plist_readable=False,
            bundle_id=None,
            version=None,
            short_version=None,
            running_pids=[],
            errors=errors,
        )

    info_plist = APP_PATH / "Contents" / "Info.plist"
    bundle_id = None
    version = None
    short_version = None
    plist_readable = False

    try:
        with info_plist.open("rb") as fh:
            plist = plistlib.load(fh)
        plist_readable = True
        bundle_id = plist.get("CFBundleIdentifier")
        version = plist.get("CFBundleVersion")
        short_version = plist.get("CFBundleShortVersionString")
    except (OSError, plistlib.InvalidFileException, ValueError) as exc:
        errors.append(f"读取 Info.plist 失败: {exc}")

    running_pids, pgrep_error = is_chemdraw_running()
    if pgrep_error:
        errors.append(pgrep_error)

    return EnvironmentReport(
        app_exists=app_exists,
        plist_readable=plist_readable,
        bundle_id=bundle_id,
        version=version,
        short_version=short_version,
        running_pids=running_pids,
        errors=errors,
    )


def run_applescript(source: str, timeout: int = TIMEOUT_SECONDS) -> AppleScriptResult:
    """调用 osascript 执行 AppleScript，并记录完整执行信息。"""
    command = ["osascript", "-e", source]
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        duration = time.perf_counter() - start
        return AppleScriptResult(
            command=command,
            stdout=proc.stdout,
            stderr=proc.stderr,
            returncode=proc.returncode,
            duration_seconds=duration,
            timed_out=False,
            exception=None,
        )
    except subprocess.TimeoutExpired as exc:
        duration = time.perf_counter() - start
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return AppleScriptResult(
            command=command,
            stdout=stdout,
            stderr=stderr,
            returncode=None,
            duration_seconds=duration,
            timed_out=True,
            exception=f"TimeoutExpired: 超过 {timeout} 秒未返回",
        )
    except OSError as exc:
        duration = time.perf_counter() - start
        return AppleScriptResult(
            command=command,
            stdout="",
            stderr="",
            returncode=None,
            duration_seconds=duration,
            timed_out=False,
            exception=f"OSError: {exc}",
        )


def classify_failure(result: AppleScriptResult) -> str:
    """根据 stderr/异常给出失败原因归类，避免仅凭返回码判断。"""
    if result.timed_out:
        return "超时（可能是权限弹窗未确认、应用未响应或首次启动阻塞）"
    if result.exception:
        return f"无法执行 osascript（{result.exception}）"
    stderr = result.stderr
    if any(p in stderr for p in PERMISSION_ERROR_PATTERNS):
        return "macOS 自动化权限被拒绝或尚未授权（TCC）"
    if any(p in stderr for p in TIMEOUT_ERROR_PATTERNS):
        return "AppleEvent 超时"
    if any(p in stderr for p in GATEKEEPER_ERROR_PATTERNS):
        return "应用启动被系统阻止（Gatekeeper/签名/隔离属性）"
    if result.returncode != 0:
        return f"osascript 返回非零退出码 {result.returncode}"
    return "输出不符合预期"


def evaluate_result(result: AppleScriptResult) -> tuple[bool, str]:
    """检查返回码与输出内容是否符合预期版本格式。"""
    if result.exception or result.timed_out:
        return False, classify_failure(result)

    if result.returncode != 0:
        return False, classify_failure(result)

    output = result.stdout.strip()
    if not output:
        return False, "stdout 为空，未读取到版本信息"

    # 期望为点分数字版本号（例如 22.0.0.22），且主版本以 22 开头
    version_pattern = re.compile(r"^\d+(\.\d+)+$")
    if not version_pattern.match(output):
        return False, f"输出不是合法版本号格式: {output!r}"
    if not output.startswith("22"):
        return False, f"版本号主版本不符合预期（期望 22.x）: {output!r}"

    return True, output


def print_environment_report(report: EnvironmentReport) -> None:
    print("=" * 60)
    print("Step 2: ChemDraw 静态环境检查")
    print("=" * 60)
    print(f"应用路径: {APP_PATH}")
    print(f"应用是否存在: {report.app_exists}")
    print(f"Info.plist 可读: {report.plist_readable}")
    print(f"Bundle ID: {report.bundle_id}")
    print(f"CFBundleVersion: {report.version}")
    print(f"CFBundleShortVersionString: {report.short_version}")
    print(f"ChemDraw 正在运行: {bool(report.running_pids)} (PIDs={report.running_pids})")
    if report.errors:
        for err in report.errors:
            print(f"[警告] {err}")
    print()


def print_applescript_result(result: AppleScriptResult) -> None:
    print("=" * 60)
    print("Step 3: AppleScript 运行时验证")
    print("=" * 60)
    print("执行的 AppleScript:")
    for line in APPLESCRIPT_SOURCE.rstrip("\n").splitlines():
        print(f"  | {line}")
    print(f"完整命令: {result.command}")
    print(f"returncode: {result.returncode if result.returncode is not None else 'N/A'}")
    print(f"耗时: {result.duration_seconds:.3f} 秒")
    print(f"timed_out: {result.timed_out}")
    print(f"stdout: {result.stdout!r}")
    print(f"stderr: {result.stderr!r}")
    if result.exception:
        print(f"exception: {result.exception}")
    print()


def main() -> int:
    cwd = Path.cwd()
    print(f"工作目录: {cwd}")
    expected_root = Path("/Users/grace/Desktop/chemistry-harness-integration")
    if cwd.resolve() != expected_root:
        print(f"[警告] 当前工作目录不是预期项目根目录 {expected_root}，继续执行只读检查。")
    print()

    env_report = check_environment()
    print_environment_report(env_report)

    if not env_report.app_exists:
        print("应用不存在，终止 AppleScript 实验。")
        return 1

    result = run_applescript(APPLESCRIPT_SOURCE)
    print_applescript_result(result)

    success, detail = evaluate_result(result)
    print("=" * 60)
    print("实验结果")
    print("=" * 60)
    if success:
        print(f"结果: 成功读取 ChemDraw 版本")
        print(f"返回版本号: {detail}")
        if env_report.short_version and detail != env_report.short_version:
            print(
                f"[提示] AppleScript 返回版本与 Info.plist 的 "
                f"CFBundleShortVersionString ({env_report.short_version}) 不同，需人工复核。"
            )
        return 0

    print(f"结果: 失败")
    print(f"失败原因归类: {detail}")
    # 若为权限/超时/系统阻止，提示需要人工介入，不尝试绕过
    if result.timed_out or "权限" in detail or "阻止" in detail:
        print("提示: 涉及 macOS 自动化权限或系统启动限制，需要人工确认/处理，实验未做任何绕过尝试。")
    return 2


if __name__ == "__main__":
    sys.exit(main())
