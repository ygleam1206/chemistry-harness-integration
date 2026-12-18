#!/usr/bin/env python3
"""M2-A / M2-B：ChemDraw 文件打开与格式导出能力验证实验。

仅使用 Python 标准库；所有操作针对 workspace/intermediate 下的测试副本，
不修改原始输入文件，不覆盖已有输出文件，不修改 ChemDraw.app 或系统设置。
AppleScript 仅存在于本实验脚本中，不进入公共 tools / adapters 接口。
"""

from __future__ import annotations

import hashlib
import json
import plistlib
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

APP_PATH = Path("/Applications/ChemDraw 22.0.0.app")
APP_BUNDLE_ID = "com.perkinelmer.ChemDraw.22"
SDEF_PATH = APP_PATH / "Contents" / "Resources" / "ChemDraw.sdef"
OSASCRIPT_TIMEOUT_SECONDS = 30

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_DIR = PROJECT_ROOT / "workspace" / "input"
INTERMEDIATE_DIR = PROJECT_ROOT / "workspace" / "intermediate"
OUTPUT_DIR = PROJECT_ROOT / "workspace" / "output"

# workspace 下缺少用户测试文件时，使用 ChemDraw 官方随包样例的真实副本作为实验输入
BUNDLED_SAMPLE_PATH = (
    APP_PATH
    / "Contents"
    / "Resources"
    / "SpecialPurpose"
    / "Samples"
    / "b-Cypermethrin (stereochemistry).cdxml"
)
TEST_INPUT_NAME = "chemdraw_test_input.cdxml"
TEST_INPUT_PATH = INTERMEDIATE_DIR / TEST_INPUT_NAME

# 各格式候选标识符来源于 Info.plist UTI 声明与 ChemDrawBase 二进制字符串（见字典检查报告）
EXPORT_CASES = [
    {
        "name": "CDXML",
        "output_name": "chemdraw_test_output.cdxml",
        "candidate_types": ["chemical/x-cdxml", "com.perkinelmer.cdxml"],
        "extension": ".cdxml",
    },
    {
        "name": "MOL",
        "output_name": "chemdraw_test_output.mol",
        "candidate_types": ["chemical/x-mdl-molfile", "com.mdli.molfile"],
        "extension": ".mol",
    },
    {
        "name": "SDF",
        "output_name": "chemdraw_test_output.sdf",
        "candidate_types": ["chemical/x-mdl-sdfile", "com.mdli.sketchfile"],
        "extension": ".sdf",
    },
    {
        "name": "PDF",
        "output_name": "chemdraw_test_output.pdf",
        "candidate_types": ["application/pdf", "com.adobe.pdf"],
        "extension": ".pdf",
    },
]

PERMISSION_ERROR_PATTERNS = (
    "-1743",
    "Not authorized to send Apple events",
    "not allowed to send Apple events",
)
TIMEOUT_ERROR_PATTERNS = ("-1712", "timed out", "AppleEvent timed out")


@dataclass
class OsascriptResult:
    command: list[str]
    stdout: str
    stderr: str
    returncode: Optional[int]
    duration_seconds: float
    timed_out: bool
    exception: Optional[str]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DocumentInfo:
    doc_id: str
    name: str
    path: str


@dataclass
class ExportAttempt:
    name: str
    file_type: str
    output_path: str
    osascript: OsascriptResult
    success: bool
    detail: str = ""


@dataclass
class VerificationResult:
    ok: bool
    exists: bool
    size: int
    detail: str
    features: dict = field(default_factory=dict)


def escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def run_osascript(source: str, timeout: int = OSASCRIPT_TIMEOUT_SECONDS) -> OsascriptResult:
    """通过 subprocess 调用 osascript 并完整记录执行信息。"""
    command = ["osascript", "-e", source]
    start = time.perf_counter()
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return OsascriptResult(
            command=command,
            stdout=proc.stdout,
            stderr=proc.stderr,
            returncode=proc.returncode,
            duration_seconds=time.perf_counter() - start,
            timed_out=False,
            exception=None,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return OsascriptResult(
            command=command,
            stdout=stdout,
            stderr=stderr,
            returncode=None,
            duration_seconds=time.perf_counter() - start,
            timed_out=True,
            exception=f"TimeoutExpired: 超过 {timeout} 秒",
        )
    except OSError as exc:
        return OsascriptResult(
            command=command,
            stdout="",
            stderr="",
            returncode=None,
            duration_seconds=time.perf_counter() - start,
            timed_out=False,
            exception=f"OSError: {exc}",
        )


def needs_user_interaction(result: OsascriptResult) -> bool:
    """判断错误是否属于权限/超时类需要人工确认的系统提示。"""
    if result.timed_out or result.exception:
        return True
    stderr = result.stderr
    return any(p in stderr for p in PERMISSION_ERROR_PATTERNS) or any(
        p in stderr for p in TIMEOUT_ERROR_PATTERNS
    )


def check_environment() -> dict:
    """检查应用包、Info.plist、运行状态与初始已打开文档。"""
    info: dict = {
        "app_path": str(APP_PATH),
        "app_exists": APP_PATH.exists(),
        "plist_readable": False,
        "bundle_id": None,
        "short_version": None,
        "running_pids": [],
    }
    info_plist = APP_PATH / "Contents" / "Info.plist"
    if info["app_exists"] and info_plist.exists():
        try:
            with info_plist.open("rb") as fh:
                plist = plistlib.load(fh)
            info["plist_readable"] = True
            info["bundle_id"] = plist.get("CFBundleIdentifier")
            info["short_version"] = plist.get("CFBundleShortVersionString")
        except Exception as exc:  # noqa: BLE001 - 记录真实异常
            info["plist_error"] = f"{type(exc).__name__}: {exc}"

    try:
        proc = subprocess.run(["pgrep", "-f", "ChemDraw"], capture_output=True, text=True, timeout=5)
        info["running_pids"] = [int(x) for x in proc.stdout.split() if x.isdigit()]
    except Exception as exc:  # noqa: BLE001
        info["pgrep_error"] = f"{type(exc).__name__}: {exc}"

    docs_res = get_open_documents()
    info["initial_documents_result"] = docs_res.to_dict()
    info["initial_documents"] = (
        [asdict(doc) for doc in parse_documents(docs_res.stdout)] if docs_res.returncode == 0 else []
    )
    return info


def check_dictionary() -> dict:
    """读取 ChemDraw.sdef 并确认关键命令声明存在（只读）。"""
    result: dict = {"sdef_path": str(SDEF_PATH), "exists": SDEF_PATH.exists()}
    if not SDEF_PATH.exists():
        return result
    text = SDEF_PATH.read_text(encoding="utf-8", errors="replace")
    result["size_bytes"] = SDEF_PATH.stat().st_size
    result["line_count"] = text.count("\n") + 1
    result["commands_present"] = {
        name: (f'<command name="{name}"' in text) for name in ("open", "save", "clean", "close", "do")
    }
    return result


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare_input() -> dict:
    """检查 workspace 输入目录并准备测试副本（不覆盖已有文件）。"""
    report: dict = {
        "dirs": {
            "input": [p.name for p in sorted(INPUT_DIR.iterdir())] if INPUT_DIR.exists() else [],
            "intermediate": [p.name for p in sorted(INTERMEDIATE_DIR.iterdir())]
            if INTERMEDIATE_DIR.exists()
            else [],
            "output": [p.name for p in sorted(OUTPUT_DIR.iterdir())] if OUTPUT_DIR.exists() else [],
        },
        "workspace_has_user_sample": False,
        "sample_source": None,
        "sample_source_size": None,
        "sample_source_sha256_before": None,
        "test_copy": str(TEST_INPUT_PATH),
        "test_copy_size": None,
        "test_copy_sha256": None,
        "copied_now": False,
    }

    for sub in (INPUT_DIR, INTERMEDIATE_DIR, OUTPUT_DIR):
        sub.mkdir(parents=True, exist_ok=True)

    workspace_candidates = [
        p
        for d in (INPUT_DIR, INTERMEDIATE_DIR, OUTPUT_DIR)
        if d.exists()
        for p in d.rglob("*")
        if p.is_file()
        and p.suffix.lower() in {".cdxml", ".cdx", ".mol", ".sdf", ".skp"}
        and p.name != TEST_INPUT_NAME
        and not p.name.startswith("chemdraw_test_output")
    ]
    report["workspace_has_user_sample"] = bool(workspace_candidates)

    # workspace 无用户样本：使用 ChemDraw 官方随包真实样例，复制到 intermediate 作为实验副本
    if not BUNDLED_SAMPLE_PATH.exists():
        report["error"] = f"随包样例不存在: {BUNDLED_SAMPLE_PATH}"
        return report

    report["sample_source"] = str(BUNDLED_SAMPLE_PATH)
    report["sample_source_size"] = BUNDLED_SAMPLE_PATH.stat().st_size
    report["sample_source_sha256_before"] = sha256_file(BUNDLED_SAMPLE_PATH)

    if TEST_INPUT_PATH.exists():
        report["existing_copy_detected"] = True
    else:
        shutil.copyfile(BUNDLED_SAMPLE_PATH, TEST_INPUT_PATH)
        report["copied_now"] = True

    report["test_copy_size"] = TEST_INPUT_PATH.stat().st_size
    report["test_copy_sha256"] = sha256_file(TEST_INPUT_PATH)
    report["copy_matches_source"] = (
        report["test_copy_sha256"] == report["sample_source_sha256_before"]
    )
    return report


def parse_documents(stdout: str) -> list[DocumentInfo]:
    """解析 `id | name | path` 形式的文档列表输出。"""
    docs: list[DocumentInfo] = []
    for line in stdout.splitlines():
        line = line.rstrip("\n")
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|", 2)]
        if len(parts) != 3 or not parts[0]:
            continue
        docs.append(DocumentInfo(doc_id=parts[0], name=parts[1], path=parts[2]))
    return docs


DOCUMENTS_QUERY_SCRIPT = f'''tell application id "{APP_BUNDLE_ID}"
    set docLines to {{}}
    repeat with d in every document
        set docPath to ""
        try
            set docPath to POSIX path of (file of d as alias)
        end try
        set end of docLines to ((id of d) as text) & " | " & (name of d) & " | " & docPath
    end repeat
    set AppleScript's text item delimiters to linefeed
    return docLines as text
end tell'''


def get_open_documents() -> OsascriptResult:
    return run_osascript(DOCUMENTS_QUERY_SCRIPT)


def open_document(path: Path) -> OsascriptResult:
    posix = escape_applescript(str(path))
    script = f'''tell application id "{APP_BUNDLE_ID}"
    open POSIX file "{posix}"
end tell'''
    return run_osascript(script)


def save_document_as(doc_name: str, output_path: Path, file_type: str) -> OsascriptResult:
    posix = escape_applescript(str(output_path))
    escaped_type = escape_applescript(file_type)
    escaped_name = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_name}"
    save d in POSIX file "{posix}" as "{escaped_type}"
end tell'''
    return run_osascript(script)


def close_document(doc_name: str) -> OsascriptResult:
    escaped_name = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    close (first document whose name is "{escaped_name}") saving no
end tell'''
    return run_osascript(script)


def open_and_capture_new_document(path: Path, before_ids: set[str]) -> tuple[OsascriptResult, Optional[DocumentInfo], OsascriptResult]:
    """打开文件并通过文档列表验证是否出现新文档（不依赖 open 的返回码）。"""
    open_res = open_document(path)
    docs_res = get_open_documents()
    new_doc: Optional[DocumentInfo] = None
    if docs_res.returncode == 0:
        for doc in parse_documents(docs_res.stdout):
            if doc.doc_id not in before_ids:
                new_doc = doc
                break
    return open_res, new_doc, docs_res


def find_document(docs: list[DocumentInfo], candidate_paths: list[Path], fallback_name: str) -> Optional[DocumentInfo]:
    """按文件绝对路径匹配实验文档，找不到时回退到按名称匹配。"""
    resolved = {str(p.resolve()) for p in candidate_paths}
    for doc in docs:
        if doc.path and str(Path(doc.path).resolve()) in resolved:
            return doc
    for doc in docs:
        if doc.name == fallback_name:
            return doc
    return None


def verify_export(path: Path, fmt: str) -> VerificationResult:
    """对导出文件做存在性、大小、扩展名与头部/结构基本特征检查。"""
    features: dict = {}
    if not path.exists():
        return VerificationResult(False, False, 0, "文件不存在", features)
    size = path.stat().st_size
    if size <= 0:
        return VerificationResult(False, True, 0, "文件大小为 0", features)

    data = path.read_bytes()
    head = data[:1024]

    try:
        if fmt == "CDXML":
            text = data[:2048].decode("utf-8", errors="replace")
            features["starts_with_xml_decl"] = text.lstrip().startswith("<?xml")
            features["contains_CDXML_root"] = "<CDXML" in text
            try:
                root = ET.fromstring(data)
                features["xml_well_formed"] = True
                features["root_tag"] = root.tag
            except ET.ParseError as exc:
                features["xml_well_formed"] = False
                features["parse_error"] = str(exc)
            ok = bool(
                features.get("starts_with_xml_decl")
                and features.get("contains_CDXML_root")
                and features.get("xml_well_formed")
            )
            detail = "XML 声明 + CDXML 根元素 + XML 可解析" if ok else "CDXML 基本特征不完整"
            return VerificationResult(ok, True, size, detail, features)

        if fmt == "MOL":
            text = data.decode("utf-8", errors="replace")
            lines = text.splitlines()
            features["line_count"] = len(lines)
            features["contains_V2000"] = "V2000" in text
            features["contains_V3000"] = "V3000" in text
            features["contains_M_END"] = any(line.startswith("M  END") for line in lines)
            features["counts_line"] = lines[3] if len(lines) >= 4 else ""
            ok = (
                bool(features["contains_V2000"] or features["contains_V3000"])
                and features["contains_M_END"]
                and len(lines) >= 5
            )
            detail = "含 V2000/V3000 标识与 M  END 结束行" if ok else "缺少 MOL 基本特征"
            return VerificationResult(ok, True, size, detail, features)

        if fmt == "SDF":
            text = data.decode("utf-8", errors="replace")
            lines = text.splitlines()
            features["line_count"] = len(lines)
            features["contains_V2000"] = "V2000" in text
            features["contains_V3000"] = "V3000" in text
            features["contains_M_END"] = any(line.startswith("M  END") for line in lines)
            features["delimiter_count"] = sum(1 for line in lines if line.strip() == "$$$$")
            features["starts_like_mol"] = len(lines) >= 4
            ok = (
                bool(features["contains_V2000"] or features["contains_V3000"])
                and features["contains_M_END"]
                and features["delimiter_count"] >= 1
            )
            detail = "含 V2000/V3000、M  END 与 $$$$ 记录分隔符" if ok else "缺少 SDF 基本特征"
            return VerificationResult(ok, True, size, detail, features)

        if fmt == "PDF":
            head_text = head.decode("latin-1", errors="replace")
            tail_text = data[-2048:].decode("latin-1", errors="replace")
            features["starts_with_pdf_magic"] = head_text.startswith("%PDF-")
            features["header_line"] = head_text.splitlines()[0] if head_text else ""
            features["contains_EOF"] = "%%EOF" in tail_text
            ok = bool(features["starts_with_pdf_magic"] and features["contains_EOF"])
            detail = "PDF 文件头 %PDF- 与 %%EOF 标记" if ok else "缺少 PDF 基本特征"
            return VerificationResult(ok, True, size, detail, features)
    except Exception as exc:  # noqa: BLE001
        return VerificationResult(False, True, size, f"校验时异常: {type(exc).__name__}: {exc}", features)

    return VerificationResult(False, True, size, f"未知格式: {fmt}", features)


def print_separator(title: str) -> None:
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def main() -> int:
    print(f"工作目录: {Path.cwd()}")
    print(f"项目根目录: {PROJECT_ROOT}")

    print_separator("Step 1: 字典检查")
    dict_report = check_dictionary()
    print(json.dumps(dict_report, ensure_ascii=False, indent=2))

    if not dict_report.get("exists") or not all(dict_report.get("commands_present", {}).values()):
        print("字典缺失或关键命令声明不完整，终止实验。")
        return 1

    print_separator("Step 2: 环境检查与测试样本准备")
    env_report = check_environment()
    print(json.dumps(env_report, ensure_ascii=False, indent=2))
    if not env_report["app_exists"]:
        print("ChemDraw 应用不存在，终止实验。")
        return 1

    input_report = prepare_input()
    print(json.dumps(input_report, ensure_ascii=False, indent=2))
    if not TEST_INPUT_PATH.exists():
        print("无法准备测试副本，终止实验。")
        return 1

    initial_doc_ids = {
        doc["doc_id"] if isinstance(doc, dict) else doc.doc_id
        for doc in env_report["initial_documents"]
    }
    print(f"初始已打开文档 IDs（不会被关闭）: {sorted(initial_doc_ids)}")
    print(f"初始已打开文档: {env_report['initial_documents']}")

    print_separator("Step 3: 打开测试文件")
    open_res, new_doc, docs_after_open_res = open_and_capture_new_document(
        TEST_INPUT_PATH, initial_doc_ids
    )
    open_verified = (
        open_res.returncode == 0
        and not open_res.timed_out
        and new_doc is not None
        and Path(new_doc.path).resolve() == TEST_INPUT_PATH.resolve()
    )
    print(f"open 命令: {open_res.command}")
    print(f"open returncode: {open_res.returncode}, 耗时: {open_res.duration_seconds:.3f}s, timed_out: {open_res.timed_out}")
    print(f"open stdout: {open_res.stdout!r}")
    print(f"open stderr: {open_res.stderr!r}")
    if open_res.exception:
        print(f"open exception: {open_res.exception}")
    print(f"打开后文档查询 returncode: {docs_after_open_res.returncode}")
    print(f"打开后文档查询 stdout:\n{docs_after_open_res.stdout}")
    print(f"新打开的文档: {new_doc}")
    print(f"文件打开验证结果: {'成功' if open_verified else '失败'}")

    if not open_verified:
        if needs_user_interaction(open_res):
            print("检测到权限/超时类错误，停止后续导出实验，等待人工确认。")
        else:
            print("文件打开失败，按任务要求不继续假设导出可行，终止导出实验。")
        return 2

    # 关闭本次实验打开的文档，后续每个导出格式各自重新打开副本
    opened_name = new_doc.name  # type: ignore[union-attr]
    close_res = close_document(opened_name)
    print(f"关闭本次打开的测试文档 (name={opened_name!r}): returncode={close_res.returncode}, "
          f"stdout={close_res.stdout!r}, stderr={close_res.stderr!r}")

    print_separator("Step 4: 格式导出与校验")
    export_results: list[dict] = []
    stopped_for_user_interaction = False

    for case in EXPORT_CASES:
        fmt = case["name"]
        output_path: Path = OUTPUT_DIR / case["output_name"]
        case_result: dict = {
            "format": fmt,
            "output_path": str(output_path),
            "candidate_types": case["candidate_types"],
            "skipped": False,
            "attempts": [],
            "verification": None,
            "success": False,
        }
        print(f"\n--- 导出格式: {fmt} -> {output_path.name} ---")

        if output_path.exists():
            case_result["skipped"] = True
            case_result["skip_reason"] = "输出文件已存在，按约束不覆盖"
            print("输出文件已存在，跳过（不覆盖已有文件）。")
            export_results.append(case_result)
            continue

        docs_before_res = get_open_documents()
        before_ids = {doc.doc_id for doc in parse_documents(docs_before_res.stdout)}
        before_ids |= initial_doc_ids
        open_res_case, doc_case, docs_res_case = open_and_capture_new_document(TEST_INPUT_PATH, before_ids)
        case_result["open_result"] = open_res_case.to_dict()
        case_result["open_verified"] = doc_case is not None
        case_result["doc_during_export"] = asdict(doc_case) if doc_case else None
        print(f"为导出重新打开副本: returncode={open_res_case.returncode}, "
              f"new_doc={doc_case}, stderr={open_res_case.stderr!r}")

        if doc_case is None:
            case_result["detail"] = "重新打开测试副本失败"
            print("重新打开测试副本失败，无法导出该格式。")
            if needs_user_interaction(open_res_case):
                stopped_for_user_interaction = True
                break
            export_results.append(case_result)
            continue

        saved_ok = False
        for candidate in case["candidate_types"]:
            save_res = save_document_as(doc_case.name, output_path, candidate)
            attempt = ExportAttempt(
                name=fmt,
                file_type=candidate,
                output_path=str(output_path),
                osascript=save_res,
                success=False,
            )
            print(f"尝试 save as {candidate!r}: returncode={save_res.returncode}, "
                  f"耗时={save_res.duration_seconds:.3f}s, timed_out={save_res.timed_out}")
            print(f"  stdout={save_res.stdout!r}, stderr={save_res.stderr!r}, exception={save_res.exception}")

            if save_res.returncode == 0 and not save_res.timed_out and not save_res.exception:
                attempt.success = True
                attempt.detail = "osascript 返回码 0"
                case_result["attempts"].append(asdict(attempt))
                saved_ok = True
                break

            attempt.detail = "osascript 失败"
            case_result["attempts"].append(asdict(attempt))
            if needs_user_interaction(save_res):
                case_result["detail"] = "出现权限/超时类错误，停止后续实验"
                print("检测到权限/超时类错误，停止后续实验，等待人工确认。")
                stopped_for_user_interaction = True
                break

        # 校验输出文件（无论 save 返回码如何都检查真实文件）
        verification = verify_export(output_path, fmt)
        case_result["verification"] = asdict(verification)
        print(f"文件校验: ok={verification.ok}, exists={verification.exists}, size={verification.size}, "
              f"detail={verification.detail}")
        print(f"文件特征: {json.dumps(verification.features, ensure_ascii=False)}")

        case_result["success"] = bool(saved_ok and verification.ok)
        export_results.append(case_result)

        # 关闭本次实验打开的文档（不触碰用户原有文档）：按路径重新定位，避免 save-as 改名影响
        docs_after_export_res = get_open_documents()
        docs_after_export = parse_documents(docs_after_export_res.stdout)
        doc_to_close = find_document(
            docs_after_export, [output_path, TEST_INPUT_PATH], output_path.name
        )
        if doc_to_close is not None:
            close_case = close_document(doc_to_close.name)
            print(f"关闭测试文档 (name={doc_to_close.name!r}, path={doc_to_close.path}): "
                  f"returncode={close_case.returncode}, stderr={close_case.stderr!r}")
        else:
            print(f"[警告] 未找到需要关闭的实验文档，当前文档: {docs_after_export}")

        if stopped_for_user_interaction:
            break

    # 确认原始样例未被修改
    source_sha_after = sha256_file(BUNDLED_SAMPLE_PATH) if BUNDLED_SAMPLE_PATH.exists() else None
    source_unchanged = source_sha_after == input_report.get("sample_source_sha256_before")

    print_separator("Step 5: 实验汇总")
    print(f"字典路径: {SDEF_PATH}（存在={dict_report.get('exists')}，行数={dict_report.get('line_count')}）")
    print(f"测试副本: {TEST_INPUT_PATH}（{TEST_INPUT_PATH.stat().st_size} 字节，"
          f"sha256={input_report.get('test_copy_sha256')}）")
    print(f"输入来源: {input_report.get('sample_source')}")
    print(f"原始输入文件未被修改: {source_unchanged}")
    print(f"文件打开: {'成功' if open_verified else '失败'}")
    for item in export_results:
        status = "跳过" if item.get("skipped") else ("成功" if item["success"] else "失败")
        ver = item.get("verification") or {}
        types = [a["file_type"] for a in item["attempts"]]
        print(f"- {item['format']}: {status} | 输出={item['output_path']} | 尝试类型={types} | "
              f"size={ver.get('size')} | 校验={ver.get('detail')}")
    if stopped_for_user_interaction:
        print("注意: 实验因权限/超时类错误提前停止。")

    # 退出码: 0 全部成功, 3 打开成功但有导出未成功, 2 打开失败
    if not open_verified:
        return 2
    all_exports_ok = all(item.get("success") for item in export_results) and not stopped_for_user_interaction
    return 0 if all_exports_ok else 3


if __name__ == "__main__":
    sys.exit(main())
