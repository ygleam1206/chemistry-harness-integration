"""ChemDraw macOS AppleScript Adapter（最小已验证实现）。

平台细节（AppleScript、osascript、UTI、Bundle ID、窗口置前）全部封装在本模块内部；
对外只暴露 ChemDrawAdapter 的公共方法、逻辑格式与统一结果对象。
"""

from __future__ import annotations

import hashlib
import plistlib
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..base import (
    ChemDrawAdapter,
    WorkspacePolicy,
    coerce_format,
    validate_output_extension,
)
from ..exceptions import (
    AdapterError,
    ApplicationUnavailableError,
    DocumentTargetError,
    FileOperationError,
    OperationTimeoutError,
    SelectionEmptyError,
    UnsupportedFormatError,
    UserInteractionRequiredError,
)
from ..models import (
    AdapterResult,
    AvailabilityInfo,
    Capability,
    CleanOutcome,
    DocumentHandle,
    ExportedFile,
    Format,
    OperationMetadata,
    SelectionInfo,
)

APP_PATH = Path("/Applications/ChemDraw 22.0.0.app")
APP_BUNDLE_ID = "com.perkinelmer.ChemDraw.22"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_PROBE_TIMEOUT_SECONDS = 5.0
DEFAULT_FRONTMOST_WAIT_SECONDS = 0.3
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# 仅在 macOS 实现内部使用的逻辑格式 → 已验证 UTI 映射。
MACOS_FORMAT_UTI: Mapping[Format, str] = {
    Format.CDXML: "com.perkinelmer.cdxml",
    Format.MOL: "com.mdli.molfile",
    Format.SDF: "com.mdli.sketchfile",
    Format.PDF: "com.adobe.pdf",
}

CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.OPEN_DOCUMENT,
        Capability.EXPORT_CDXML,
        Capability.EXPORT_MOL,
        Capability.EXPORT_SDF,
        Capability.EXPORT_PDF,
        Capability.SELECTION_READ,
        Capability.SELECTION_SELECT_ALL,
        Capability.CLEAN_DOCUMENT,
        Capability.CLEAN_SELECTION,
        Capability.DOCUMENT_CLOSE,
    }
)

CLEAN_SELECTION_WARNING = "clean_selection_verified_for_select_all_only"
DISCARDED_UNSAVED_WARNING = "discarded_unsaved_changes"

_PERMISSION_PATTERNS = (
    "-1743",
    "Not authorized to send Apple events",
    "not allowed to send Apple events",
    "Automation",
    "辅助功能",
    "不允许",
)
_GATEKEEPER_PATTERNS = (
    "Gatekeeper",
    "not signed",
    "damaged",
    "cannot be opened",
    "Unable to launch",
)
_TIMEOUT_PATTERNS = (
    "-1712",
    "timed out",
    "AppleEvent timed out",
    "超时",
)
_APP_NOT_RUNNING_PATTERNS = (
    "-600",
    "isn’t running",
    "isn't running",
    "Application isn't running",
)
_NOT_FOUND_PATTERNS = (
    "-1728",
    "Can’t get",
    "Can't get",
    "Invalid index",
    "无效",
)

# 所有动态路径/文档名均通过 osascript 参数（argv）传递，不拼接进脚本源码。
_DOCUMENTS_QUERY_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    set docLines to {{}}
    repeat with d in every document
        set docPath to ""
        try
            set docPath to POSIX path of (file of d as alias)
        end try
        set modifiedText to ""
        try
            set modifiedText to ((modified of d) as text)
        end try
        set end of docLines to ((id of d) as text) & " | " & (name of d) & " | " & docPath & " | " & modifiedText
    end repeat
    set AppleScript's text item delimiters to linefeed
    return docLines as text
end tell'''

_VERSION_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    return (get version) as text
end tell'''

_ACTIVATE_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    activate
end tell'''

_OPEN_SCRIPT = f'''on run argv
    set targetPath to item 1 of argv
    set targetFile to (POSIX file targetPath) as alias
    tell application id "{APP_BUNDLE_ID}"
        open targetFile
    end tell
end run'''

_SAVE_SCRIPT = f'''on run argv
    set targetName to item 1 of argv
    set targetPath to item 2 of argv
    set targetType to item 3 of argv
    tell application id "{APP_BUNDLE_ID}"
        set d to first document whose name is targetName
        save d in POSIX file targetPath as targetType
    end tell
end run'''

_CLOSE_SCRIPT = f'''on run argv
    set targetName to item 1 of argv
    tell application id "{APP_BUNDLE_ID}"
        set d to first document whose name is targetName
        close d saving no
    end tell
end run'''

_BRING_TO_FRONT_SCRIPT = f'''on run argv
    set targetName to item 1 of argv
    tell application id "{APP_BUNDLE_ID}"
        set index of (first window whose name is targetName) to 1
    end tell
end run'''

_FRONT_DOCUMENT_NAME_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    return name of document 1
end tell'''

_SELECT_ALL_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    do command "selectAll"
end tell'''

_CLEAN_DOCUMENT_SCRIPT = f'''on run argv
    set targetName to item 1 of argv
    tell application id "{APP_BUNDLE_ID}"
        set d to first document whose name is targetName
        clean d
    end tell
end run'''

_CLEAN_SELECTION_SCRIPT = f'''on run argv
    set targetName to item 1 of argv
    tell application id "{APP_BUNDLE_ID}"
        set d to first document whose name is targetName
        clean (selection of d)
    end tell
end run'''


def _selection_script(property_expression: str) -> str:
    return f'''on run argv
    set targetName to item 1 of argv
    tell application id "{APP_BUNDLE_ID}"
        set d to first document whose name is targetName
        return ({property_expression} of selection of d)
    end tell
end run'''


_SELECTION_SCRIPTS: Mapping[str, str] = {
    "smiles": _selection_script("SMILES"),
    "molecular_formula": _selection_script("Molecular Formula"),
    "molecular_weight": _selection_script("Molecular Weight"),
    "exact_mass": _selection_script("Exact Mass"),
    "elemental_analysis": _selection_script("Elemental Analysis"),
}


@dataclass(frozen=True)
class _OsascriptResult:
    stdout: str
    stderr: str
    returncode: int | None
    duration_seconds: float
    timed_out: bool
    launch_error: str | None = None


@dataclass(frozen=True)
class _DocumentRecord:
    doc_id: str
    name: str
    path: str
    modified: bool | None


class MacOSAppleScriptAdapter(ChemDrawAdapter):
    """ChemDraw macOS 平台实现（仅封装已验证能力）。"""

    def __init__(
        self,
        workspace_root: Path | str | None = None,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        probe_timeout_seconds: float = DEFAULT_PROBE_TIMEOUT_SECONDS,
        frontmost_wait_seconds: float = DEFAULT_FRONTMOST_WAIT_SECONDS,
        app_path: Path | str = APP_PATH,
    ) -> None:
        root = Path(workspace_root) if workspace_root is not None else PROJECT_ROOT / "workspace"
        self._workspace = WorkspacePolicy(root)
        self._timeout_seconds = float(timeout_seconds)
        self._probe_timeout_seconds = float(probe_timeout_seconds)
        self._frontmost_wait_seconds = float(frontmost_wait_seconds)
        self._app_path = Path(app_path)
        self._managed: dict[str, DocumentHandle] = {}

    # ------------------------------------------------------------------
    # 公共接口
    # ------------------------------------------------------------------

    def check_availability(self) -> AdapterResult[AvailabilityInfo]:
        operation = "check_availability"
        started = time.perf_counter()
        warnings: list[str] = []
        try:
            installed = self._app_path.exists() and self._app_path.is_dir()
            plist_version = self._read_bundle_version(warnings) if installed else None

            if not installed:
                data = AvailabilityInfo(
                    available=False,
                    installed=False,
                    running=False,
                    responsive=False,
                    version=None,
                    capabilities=CAPABILITIES,
                    reason="not_installed",
                )
                return self._ok(operation, started, data, None, warnings)

            running = self._is_running()
            if not running:
                # 不发送 AppleScript，避免触发未验证的冷启动/系统提示。
                data = AvailabilityInfo(
                    available=False,
                    installed=True,
                    running=False,
                    responsive=False,
                    version=plist_version,
                    capabilities=CAPABILITIES,
                    reason="not_running",
                )
                return self._ok(operation, started, data, None, warnings)

            probe = self._run_osascript(_VERSION_SCRIPT, timeout=self._probe_timeout_seconds)
            if probe.timed_out:
                data = AvailabilityInfo(
                    available=False,
                    installed=True,
                    running=True,
                    responsive=False,
                    version=plist_version,
                    capabilities=CAPABILITIES,
                    reason="probe_timeout",
                )
                return self._ok(operation, started, data, None, warnings)

            if probe.launch_error is not None:
                raise AdapterError(
                    "无法执行系统脚本通信",
                    details={"reason": "script_runner_unavailable"},
                )

            if probe.returncode == 0 and probe.stdout.strip():
                version = probe.stdout.strip()
                data = AvailabilityInfo(
                    available=True,
                    installed=True,
                    running=True,
                    responsive=True,
                    version=version,
                    capabilities=CAPABILITIES,
                    reason=None,
                )
                return self._ok(operation, started, data, None, warnings)

            if self._matches_any(probe.stderr, _PERMISSION_PATTERNS) or self._matches_any(
                probe.stderr, _GATEKEEPER_PATTERNS
            ):
                raise UserInteractionRequiredError(
                    "检测到系统权限或交互提示，已停止 ChemDraw 可用性探测",
                    details={"reason": "permission_or_interaction_required"},
                )

            reason = "probe_timeout" if self._matches_any(probe.stderr, _TIMEOUT_PATTERNS) else "probe_failed"
            data = AvailabilityInfo(
                available=False,
                installed=True,
                running=True,
                responsive=False,
                version=plist_version,
                capabilities=CAPABILITIES,
                reason=reason,
            )
            return self._ok(operation, started, data, None, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, None, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "可用性检查发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, None, warnings)

    def open_document(self, path: Path | str) -> AdapterResult[DocumentHandle]:
        operation = "open_document"
        started = time.perf_counter()
        target_path: str | None = str(path)
        warnings: list[str] = []
        try:
            resolved = self._workspace.resolve_for_open(path)
            target_path = str(resolved)
            if resolved.suffix.lower() != ".cdxml":
                raise UnsupportedFormatError(
                    "当前仅支持打开 CDXML 文件",
                    details={
                        "format": resolved.suffix.lower().lstrip(".") or "unknown",
                        "supported_open_formats": ["cdxml"],
                    },
                )

            self._ensure_available()
            before_docs = self._list_documents()

            if any(
                doc.path and self._safe_resolve_path(doc.path) == resolved
                for doc in before_docs
            ):
                raise DocumentTargetError(
                    "目标文件已在 ChemDraw 中打开，Adapter 不接管已有文档",
                    details={"reason": "already_open"},
                )
            if any(doc.name == resolved.name for doc in before_docs):
                raise DocumentTargetError(
                    "已存在同名文档，无法安全区分新打开文档",
                    details={"reason": "name_conflict"},
                )

            self._activate_app()
            open_result = self._run_osascript(_OPEN_SCRIPT, args=(str(resolved),))
            self._raise_on_failure(
                open_result,
                operation,
                not_found_error=FileOperationError,
            )
            after_docs = self._list_documents()
            before_ids = {doc.doc_id for doc in before_docs}
            new_docs = [doc for doc in after_docs if doc.doc_id not in before_ids]
            if len(new_docs) != 1:
                raise DocumentTargetError(
                    "打开后无法唯一确认新增文档",
                    details={
                        "reason": "document_target_mismatch",
                        "new_document_count": len(new_docs),
                    },
                )
            new_doc = new_docs[0]
            if not new_doc.path or self._safe_resolve_path(new_doc.path) != resolved:
                raise DocumentTargetError(
                    "新打开文档路径与请求路径不一致",
                    details={"reason": "path_mismatch"},
                )
            if sum(1 for doc in after_docs if doc.name == new_doc.name) != 1:
                raise DocumentTargetError(
                    "新打开文档显示名不唯一",
                    details={"reason": "ambiguous_document_name"},
                )

            token = uuid.uuid4().hex
            handle = DocumentHandle(
                token=token,
                path=resolved,
                display_name=new_doc.name,
            )
            self._managed[token] = handle
            return self._ok(operation, started, handle, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "打开文档发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def save_document(
        self,
        document: DocumentHandle,
        output_path: Path | str,
        format: Format | str,
        *,
        overwrite: bool = False,
    ) -> AdapterResult[ExportedFile]:
        operation = "save_document"
        started = time.perf_counter()
        target_path: str | None = str(output_path)
        warnings: list[str] = []
        try:
            managed = self._require_registered(document)
            fmt = coerce_format(format)
            resolved_output = self._workspace.resolve_for_write(
                output_path,
                source_path=managed.path,
                overwrite=overwrite,
            )
            target_path = str(resolved_output)
            validate_output_extension(resolved_output, fmt)

            self._ensure_available()
            record = self._verify_managed_document(document)
            uti = MACOS_FORMAT_UTI[fmt]
            save_result = self._run_osascript(
                _SAVE_SCRIPT,
                args=(record.name, str(resolved_output), uti),
            )
            self._raise_on_failure(save_result, operation)

            validation = self._validate_export(resolved_output, fmt)
            if not validation.get("valid", False):
                raise FileOperationError(
                    "导出文件基础校验失败",
                    details={
                        "reason": "export_validation_failed",
                        "format": fmt.value,
                        "validation": validation,
                    },
                )
            size_bytes = resolved_output.stat().st_size
            digest = self._sha256_file(resolved_output)
            data = ExportedFile(
                path=resolved_output,
                format=fmt,
                size_bytes=size_bytes,
                sha256=digest,
                validated=True,
                validation_summary=validation,
            )
            return self._ok(operation, started, data, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "导出文档发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def read_selection(self, document: DocumentHandle) -> AdapterResult[SelectionInfo]:
        operation = "read_selection"
        started = time.perf_counter()
        target_path = self._handle_target_path(document)
        warnings: list[str] = []
        try:
            self._require_registered(document)
            self._ensure_available()
            record = self._verify_managed_document(document)
            info, selection_warnings = self._read_selection_info(record.name)
            warnings.extend(selection_warnings)
            return self._ok(operation, started, info, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "读取 selection 发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def select_all(self, document: DocumentHandle) -> AdapterResult[None]:
        operation = "select_all"
        started = time.perf_counter()
        target_path = self._handle_target_path(document)
        warnings: list[str] = []
        try:
            self._require_registered(document)
            self._ensure_available()
            record = self._verify_managed_document(document)
            self._bring_to_front_and_verify(record.name, operation)
            result = self._run_osascript(_SELECT_ALL_SCRIPT)
            self._raise_on_failure(result, operation)
            return self._ok(operation, started, None, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "selectAll 发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def clean_document(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        operation = "clean_document"
        started = time.perf_counter()
        target_path = self._handle_target_path(document)
        warnings: list[str] = []
        try:
            managed = self._require_registered(document)
            self._ensure_available()
            record = self._verify_managed_document(document)
            self._bring_to_front_and_verify(record.name, operation)
            result = self._run_osascript(_CLEAN_DOCUMENT_SCRIPT, args=(record.name,))
            self._raise_on_failure(result, operation)
            # 命令执行后确认目标文档仍可定位；不声称布局一定变化。
            self._verify_managed_document(document)
            data = CleanOutcome(
                scope="document",
                document_path=str(managed.path),
                command_accepted=True,
                layout_changed=None,
            )
            return self._ok(operation, started, data, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "clean document 发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def clean_selection(self, document: DocumentHandle) -> AdapterResult[CleanOutcome]:
        operation = "clean_selection"
        started = time.perf_counter()
        target_path = self._handle_target_path(document)
        warnings: list[str] = [CLEAN_SELECTION_WARNING]
        try:
            managed = self._require_registered(document)
            self._ensure_available()
            record = self._verify_managed_document(document)
            self._bring_to_front_and_verify(record.name, operation)
            # 保守策略：先按统一无选区判定确认存在非空 selection。
            self._read_selection_info(record.name)
            if self._query_front_document_name(operation) != record.name:
                raise DocumentTargetError(
                    "执行 clean selection 前目标文档不再是前台文档",
                    details={"reason": "frontmost_mismatch"},
                )
            result = self._run_osascript(_CLEAN_SELECTION_SCRIPT, args=(record.name,))
            self._raise_on_failure(result, operation)
            self._verify_managed_document(document)
            data = CleanOutcome(
                scope="selection",
                document_path=str(managed.path),
                command_accepted=True,
                layout_changed=None,
            )
            return self._ok(operation, started, data, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "clean selection 发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    def close_document(self, document: DocumentHandle) -> AdapterResult[None]:
        operation = "close_document"
        started = time.perf_counter()
        target_path = self._handle_target_path(document)
        warnings: list[str] = []
        try:
            managed = self._require_registered(document)
            self._ensure_available()
            record = self._verify_managed_document(document)
            if record.modified is None:
                raise UserInteractionRequiredError(
                    "无法确认文档是否有未保存修改，已停止关闭",
                    details={"reason": "modified_state_unknown"},
                )
            if record.modified:
                warnings.append(DISCARDED_UNSAVED_WARNING)

            # 明确采用不保存策略（saving no）；如超时或疑似交互弹窗则不重试、不继续。
            result = self._run_osascript(_CLOSE_SCRIPT, args=(record.name,))
            if result.timed_out:
                raise UserInteractionRequiredError(
                    "关闭文档超时，可能存在待处理的交互弹窗，已停止操作",
                    details={"reason": "close_timeout_possible_dialog"},
                )
            try:
                self._raise_on_failure(result, operation)
            except OperationTimeoutError as exc:
                raise UserInteractionRequiredError(
                    "关闭文档超时，可能存在待处理的交互弹窗，已停止操作",
                    details={"reason": "close_timeout_possible_dialog"},
                ) from exc

            docs_after = self._list_documents()
            still_open = [
                doc
                for doc in docs_after
                if doc.name == managed.display_name
                and doc.path
                and self._safe_resolve_path(doc.path) == managed.path
            ]
            if still_open:
                raise UserInteractionRequiredError(
                    "关闭命令返回后目标文档仍存在，可能被交互提示阻塞",
                    details={"reason": "document_still_open_after_close"},
                )
            self._managed.pop(managed.token, None)
            return self._ok(operation, started, None, target_path, warnings)
        except AdapterError as exc:
            return self._fail(operation, started, exc, target_path, warnings)
        except Exception as exc:  # noqa: BLE001
            wrapped = AdapterError(
                "关闭文档发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )
            return self._fail(operation, started, wrapped, target_path, warnings)

    # ------------------------------------------------------------------
    # 结果与资源管理辅助
    # ------------------------------------------------------------------

    @staticmethod
    def _ok(
        operation: str,
        started: float,
        data: object,
        target_path: str | None,
        warnings: list[str],
    ) -> AdapterResult:
        metadata = OperationMetadata(
            operation=operation,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            target_path=target_path,
            warnings=tuple(warnings),
        )
        return AdapterResult.ok(data, metadata)  # type: ignore[arg-type]

    @staticmethod
    def _fail(
        operation: str,
        started: float,
        error: AdapterError,
        target_path: str | None,
        warnings: list[str],
    ) -> AdapterResult:
        metadata = OperationMetadata(
            operation=operation,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            target_path=target_path,
            warnings=tuple(warnings),
        )
        return AdapterResult.fail(error.to_info(), metadata)  # type: ignore[arg-type]

    def _handle_target_path(self, handle: object) -> str | None:
        if isinstance(handle, DocumentHandle):
            return str(handle.path)
        return None

    def _require_registered(self, handle: object) -> DocumentHandle:
        if not isinstance(handle, DocumentHandle):
            raise DocumentTargetError(
                "无效的文档句柄",
                details={"reason": "invalid_handle"},
            )
        registered = self._managed.get(handle.token)
        if registered is None:
            raise DocumentTargetError(
                "文档句柄未登记或已关闭，拒绝操作",
                details={"reason": "unmanaged_handle"},
            )
        try:
            handle_path = handle.path.resolve()
        except (OSError, RuntimeError):
            handle_path = None
        if (
            registered.token != handle.token
            or registered.display_name != handle.display_name
            or handle_path != registered.path
        ):
            raise DocumentTargetError(
                "文档句柄身份与登记信息不一致",
                details={"reason": "handle_identity_mismatch"},
            )
        return registered

    def _verify_managed_document(self, handle: DocumentHandle) -> _DocumentRecord:
        managed = self._require_registered(handle)
        docs = self._list_documents()
        matches = [doc for doc in docs if doc.name == managed.display_name]
        if len(matches) != 1:
            raise DocumentTargetError(
                "无法唯一确认受管文档，拒绝操作",
                details={"reason": "document_identity_mismatch"},
            )
        record = matches[0]
        if not record.path or self._safe_resolve_path(record.path) != managed.path:
            raise DocumentTargetError(
                "目标文档路径与句柄不一致，拒绝操作",
                details={"reason": "document_path_mismatch"},
            )
        return record

    # ------------------------------------------------------------------
    # 可用性与运行环境（只读检查）
    # ------------------------------------------------------------------

    def _read_bundle_version(self, warnings: list[str]) -> str | None:
        plist_path = self._app_path / "Contents" / "Info.plist"
        try:
            with plist_path.open("rb") as fh:
                info = plistlib.load(fh)
            version = info.get("CFBundleShortVersionString")
            return str(version) if version else None
        except (OSError, plistlib.InvalidFileException, ValueError):
            warnings.append("bundle_version_unreadable")
            return None

    def _is_running(self) -> bool:
        executable = self._app_path / "Contents" / "MacOS" / "ChemDraw"
        try:
            proc = subprocess.run(
                ["pgrep", "-f", str(executable)],
                capture_output=True,
                text=True,
                timeout=5.0,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdapterError(
                "检查 ChemDraw 进程状态超时",
                details={"reason": "process_check_timeout"},
            ) from exc
        except OSError as exc:
            raise AdapterError(
                "无法检查 ChemDraw 进程状态",
                details={"reason": "process_check_failed"},
            ) from exc
        return proc.returncode == 0 and any(
            line.strip().isdigit() for line in proc.stdout.splitlines()
        )

    def _ensure_available(self) -> None:
        if not (self._app_path.exists() and self._app_path.is_dir()):
            raise ApplicationUnavailableError(
                "ChemDraw 未安装",
                details={"reason": "not_installed"},
            )
        if not self._is_running():
            raise ApplicationUnavailableError(
                "ChemDraw 未运行；当前不自动冷启动",
                details={"reason": "not_running"},
            )

    # ------------------------------------------------------------------
    # osascript 执行与错误分类
    # ------------------------------------------------------------------

    def _run_osascript(
        self,
        script: str,
        *,
        args: tuple[str, ...] = (),
        timeout: float | None = None,
    ) -> _OsascriptResult:
        command = ["osascript", "-e", script]
        if args:
            command.extend(["--", *args])
        started = time.perf_counter()
        effective_timeout = self._timeout_seconds if timeout is None else timeout
        try:
            proc = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=effective_timeout,
            )
            return _OsascriptResult(
                stdout=proc.stdout,
                stderr=proc.stderr,
                returncode=proc.returncode,
                duration_seconds=time.perf_counter() - started,
                timed_out=False,
                launch_error=None,
            )
        except subprocess.TimeoutExpired as exc:
            stdout = self._decode_timeout_stream(exc.stdout)
            stderr = self._decode_timeout_stream(exc.stderr)
            return _OsascriptResult(
                stdout=stdout,
                stderr=stderr,
                returncode=None,
                duration_seconds=time.perf_counter() - started,
                timed_out=True,
                launch_error=None,
            )
        except OSError as exc:
            return _OsascriptResult(
                stdout="",
                stderr="",
                returncode=None,
                duration_seconds=time.perf_counter() - started,
                timed_out=False,
                launch_error=f"{type(exc).__name__}: {exc}",
            )

    @staticmethod
    def _decode_timeout_stream(value: str | bytes | None) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return value

    @staticmethod
    def _matches_any(text: str, patterns: tuple[str, ...]) -> bool:
        lowered = text.lower()
        return any(pattern.lower() in lowered for pattern in patterns)

    def _raise_on_failure(
        self,
        result: _OsascriptResult,
        operation: str,
        *,
        not_found_error: type[AdapterError] = DocumentTargetError,
    ) -> None:
        if result.launch_error is not None:
            raise AdapterError(
                "无法启动系统脚本执行器",
                details={"operation": operation, "reason": "script_runner_unavailable"},
            )
        if result.timed_out:
            raise OperationTimeoutError(
                "ChemDraw 操作超时",
                details={"operation": operation, "reason": "osascript_timeout"},
            )
        if result.returncode == 0:
            return

        stderr = result.stderr
        if self._matches_any(stderr, _PERMISSION_PATTERNS) or self._matches_any(
            stderr, _GATEKEEPER_PATTERNS
        ):
            raise UserInteractionRequiredError(
                "检测到系统权限或交互提示，已停止 ChemDraw 操作",
                details={"operation": operation, "reason": "permission_or_interaction_required"},
            )
        if self._matches_any(stderr, _TIMEOUT_PATTERNS):
            raise OperationTimeoutError(
                "ChemDraw 操作超时",
                details={"operation": operation, "reason": "appleevent_timeout"},
            )
        if self._matches_any(stderr, _APP_NOT_RUNNING_PATTERNS):
            raise ApplicationUnavailableError(
                "ChemDraw 未运行",
                details={"operation": operation, "reason": "not_running"},
            )
        if self._matches_any(stderr, _NOT_FOUND_PATTERNS):
            raise not_found_error(
                "无法定位目标文档、窗口或文件",
                details={"operation": operation, "reason": "target_not_found"},
            )
        raise AdapterError(
            "ChemDraw 自动化命令执行失败",
            details={"operation": operation, "reason": "osascript_execution_failed"},
        )

    # ------------------------------------------------------------------
    # 文档列表与窗口前置
    # ------------------------------------------------------------------

    @staticmethod
    def _safe_resolve_path(value: str) -> Path | None:
        try:
            return Path(value).resolve()
        except (OSError, RuntimeError):
            return None

    @staticmethod
    def _parse_modified(value: str) -> bool | None:
        normalized = value.strip().lower()
        if normalized in {"true", "yes", "1"}:
            return True
        if normalized in {"false", "no", "0"}:
            return False
        return None

    @classmethod
    def _parse_documents(cls, stdout: str) -> list[_DocumentRecord]:
        docs: list[_DocumentRecord] = []
        for line in stdout.splitlines():
            if not line.strip():
                continue
            parts = [part.strip() for part in line.split("|", 3)]
            if len(parts) < 3 or not parts[0]:
                continue
            modified = cls._parse_modified(parts[3]) if len(parts) >= 4 else None
            docs.append(
                _DocumentRecord(
                    doc_id=parts[0],
                    name=parts[1],
                    path=parts[2],
                    modified=modified,
                )
            )
        return docs

    def _list_documents(self) -> list[_DocumentRecord]:
        result = self._run_osascript(_DOCUMENTS_QUERY_SCRIPT)
        self._raise_on_failure(result, "list_documents", not_found_error=AdapterError)
        return self._parse_documents(result.stdout)

    def _activate_app(self) -> None:
        result = self._run_osascript(_ACTIVATE_SCRIPT)
        self._raise_on_failure(result, "activate_app")

    def _query_front_document_name(self, operation: str) -> str:
        result = self._run_osascript(_FRONT_DOCUMENT_NAME_SCRIPT)
        self._raise_on_failure(result, operation, not_found_error=DocumentTargetError)
        return result.stdout.strip()

    def _bring_to_front_and_verify(self, document_name: str, operation: str) -> None:
        self._activate_app()
        result = self._run_osascript(_BRING_TO_FRONT_SCRIPT, args=(document_name,))
        self._raise_on_failure(result, operation, not_found_error=DocumentTargetError)
        time.sleep(self._frontmost_wait_seconds)
        if self._query_front_document_name(operation) != document_name:
            raise DocumentTargetError(
                "目标文档未能可靠置前，拒绝执行前台操作",
                details={"reason": "frontmost_mismatch"},
            )

    # ------------------------------------------------------------------
    # selection 读取与导出校验
    # ------------------------------------------------------------------

    def _read_selection_info(self, document_name: str) -> tuple[SelectionInfo, list[str]]:
        raw: dict[str, str] = {}
        for field, script in _SELECTION_SCRIPTS.items():
            result = self._run_osascript(script, args=(document_name,))
            self._raise_on_failure(result, "read_selection", not_found_error=DocumentTargetError)
            raw[field] = result.stdout.rstrip("\r\n")

        try:
            molecular_weight = float(raw["molecular_weight"])
            exact_mass = float(raw["exact_mass"])
        except ValueError as exc:
            raise AdapterError(
                "ChemDraw 返回的数值属性无法解析",
                details={"reason": "invalid_numeric_property"},
            ) from exc

        smiles = raw["smiles"]
        formula = raw["molecular_formula"]
        elemental = raw["elemental_analysis"]

        # 保守无选区检测：仅当五项全部呈现已验证的空默认形态才判定无选区。
        if (
            smiles == ""
            and formula == ""
            and elemental == ""
            and molecular_weight == 0.0
            and exact_mass == 0.0
        ):
            raise SelectionEmptyError(
                "目标文档当前没有选中对象",
                details={"reason": "all_properties_empty_default"},
            )

        warnings: list[str] = []
        for field, value in (
            ("smiles", smiles),
            ("molecular_formula", formula),
            ("elemental_analysis", elemental),
        ):
            if value == "":
                warnings.append(f"empty_property:{field}")
        if molecular_weight == 0.0:
            warnings.append("empty_property:molecular_weight")
        if exact_mass == 0.0:
            warnings.append("empty_property:exact_mass")

        info = SelectionInfo(
            smiles=smiles,
            molecular_formula=formula,
            molecular_weight=molecular_weight,
            exact_mass=exact_mass,
            elemental_analysis=elemental,
        )
        return info, warnings

    @staticmethod
    def _validate_export(path: Path, fmt: Format) -> dict[str, object]:
        summary: dict[str, object] = {
            "valid": False,
            "format": fmt.value,
            "exists": path.exists(),
        }
        if not path.exists() or not path.is_file():
            summary["reason"] = "file_missing"
            return summary
        size = path.stat().st_size
        summary["size_bytes"] = size
        if size <= 0:
            summary["reason"] = "file_empty"
            return summary
        try:
            data = path.read_bytes()
            if fmt is Format.CDXML:
                text = data[:2048].decode("utf-8", errors="replace")
                summary["starts_with_xml_decl"] = text.lstrip().startswith("<?xml")
                try:
                    root = ET.fromstring(data)
                    summary["xml_well_formed"] = True
                    summary["root_tag"] = root.tag
                    summary["valid"] = bool(
                        summary["starts_with_xml_decl"] and root.tag == "CDXML"
                    )
                except ET.ParseError as exc:
                    summary["xml_well_formed"] = False
                    summary["reason"] = f"xml_parse_error: {exc}"
                if not summary["valid"] and "reason" not in summary:
                    summary["reason"] = "invalid_cdxml_features"
                return summary

            if fmt is Format.MOL:
                text = data.decode("utf-8", errors="replace")
                lines = text.splitlines()
                summary["line_count"] = len(lines)
                summary["contains_version_marker"] = "V2000" in text or "V3000" in text
                summary["contains_m_end"] = any(line.startswith("M  END") for line in lines)
                summary["valid"] = bool(
                    summary["contains_version_marker"]
                    and summary["contains_m_end"]
                    and len(lines) >= 5
                )
                if not summary["valid"]:
                    summary["reason"] = "invalid_mol_features"
                return summary

            if fmt is Format.SDF:
                text = data.decode("utf-8", errors="replace")
                lines = text.splitlines()
                delimiter_count = sum(1 for line in lines if line.strip() == "$$$$")
                summary["line_count"] = len(lines)
                summary["contains_version_marker"] = "V2000" in text or "V3000" in text
                summary["contains_m_end"] = any(line.startswith("M  END") for line in lines)
                summary["delimiter_count"] = delimiter_count
                summary["valid"] = bool(
                    summary["contains_version_marker"]
                    and summary["contains_m_end"]
                    and delimiter_count >= 1
                )
                if not summary["valid"]:
                    summary["reason"] = "invalid_sdf_features"
                return summary

            if fmt is Format.PDF:
                head_text = data[:1024].decode("latin-1", errors="replace")
                tail_text = data[-2048:].decode("latin-1", errors="replace")
                summary["starts_with_pdf_magic"] = head_text.startswith("%PDF-")
                summary["contains_eof"] = "%%EOF" in tail_text
                summary["valid"] = bool(
                    summary["starts_with_pdf_magic"] and summary["contains_eof"]
                )
                if not summary["valid"]:
                    summary["reason"] = "invalid_pdf_features"
                return summary
        except OSError as exc:
            summary["reason"] = f"read_error: {type(exc).__name__}"
            return summary
        summary["reason"] = "unsupported_format"
        return summary

    @staticmethod
    def _sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
