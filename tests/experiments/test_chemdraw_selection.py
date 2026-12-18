#!/usr/bin/env python3
"""M3-A：ChemDraw selection 属性读取实验。

仅使用 Python 标准库；只操作 workspace/ 中的测试副本，不操作用户原有文档。
AppleScript 仅存在于本实验脚本中，不进入公共 tools / adapters 接口。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

APP_PATH = Path("/Applications/ChemDraw 22.0.0.app")
APP_BUNDLE_ID = "com.perkinelmer.ChemDraw.22"
SDEF_PATH = APP_PATH / "Contents" / "Resources" / "ChemDraw.sdef"
TIMEOUT_SECONDS = 30

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_FILE = PROJECT_ROOT / "workspace" / "input" / "chemdraw_test_input.cdxml"
INTERMEDIATE_DIR = PROJECT_ROOT / "workspace" / "intermediate"
TEST_COPY = INTERMEDIATE_DIR / "chemdraw_selection_test.cdxml"

SELECTION_PROPERTIES = [
    "SMILES",
    "Molecular Formula",
    "Molecular Weight",
    "Exact Mass",
    "Elemental Analysis",
]


@dataclass
class OsascriptResult:
    script: str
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


def escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def run_osascript(source: str, timeout: int = TIMEOUT_SECONDS) -> OsascriptResult:
    command = ["osascript", "-e", source]
    start = time.perf_counter()
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        return OsascriptResult(
            script=source,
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
            script=source,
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
            script=source,
            command=command,
            stdout="",
            stderr="",
            returncode=None,
            duration_seconds=time.perf_counter() - start,
            timed_out=False,
            exception=f"OSError: {exc}",
        )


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


def get_documents() -> tuple[OsascriptResult, list[DocumentInfo]]:
    result = run_osascript(DOCUMENTS_QUERY_SCRIPT)
    docs: list[DocumentInfo] = []
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            parts = [p.strip() for p in line.split("|", 2)]
            if len(parts) == 3 and parts[0]:
                docs.append(DocumentInfo(parts[0], parts[1], parts[2]))
    return result, docs


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_environment_and_dictionary() -> dict:
    info: dict = {"app_exists": APP_PATH.exists(), "sdef_exists": SDEF_PATH.exists()}
    try:
        proc = subprocess.run(["pgrep", "-f", "ChemDraw"], capture_output=True, text=True, timeout=5)
        info["running_pids"] = [int(x) for x in proc.stdout.split() if x.isdigit()]
    except Exception as exc:  # noqa: BLE001
        info["pgrep_error"] = f"{type(exc).__name__}: {exc}"

    if not SDEF_PATH.exists():
        return info

    root = ET.parse(SDEF_PATH).getroot()
    commands = [el.attrib.get("name") for el in root.iter("command")]
    classes = {el.attrib.get("name"): el for el in root.iter("class")}

    doc_class = classes.get("document")
    sel_class = classes.get("selection-object")
    info["dictionary"] = {
        "command_count": len(commands),
        "commands_with_select_in_sdef": [c for c in commands if c and "select" in c.lower()],
        "document_selection_property": None,
        "selection_object_properties": [],
        "selection_class_exists": sel_class is not None,
        "clean_command_response_classes": [],
    }
    if doc_class is not None:
        for prop in doc_class.findall("property"):
            if prop.attrib.get("name") == "selection":
                info["dictionary"]["document_selection_property"] = dict(prop.attrib)
    if sel_class is not None:
        info["dictionary"]["selection_object_description"] = sel_class.attrib.get("description")
        for prop in sel_class.findall("property"):
            info["dictionary"]["selection_object_properties"].append(
                {
                    "name": prop.attrib.get("name"),
                    "type": prop.attrib.get("type"),
                    "access": prop.attrib.get("access", "未声明（sdef 省略）"),
                    "description": prop.attrib.get("description"),
                }
            )
    for cls_name, cls in classes.items():
        for resp in cls.findall("responds-to"):
            if resp.attrib.get("name") == "clean":
                info["dictionary"]["clean_command_response_classes"].append(cls_name)
    return info


def prepare_test_copy() -> dict:
    report: dict = {
        "input_file": str(INPUT_FILE),
        "input_exists": INPUT_FILE.exists(),
        "test_copy": str(TEST_COPY),
        "copied_now": False,
    }
    if not INPUT_FILE.exists():
        return report
    INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)
    report["input_size"] = INPUT_FILE.stat().st_size
    report["input_sha256"] = sha256_file(INPUT_FILE)
    if not TEST_COPY.exists():
        shutil.copyfile(INPUT_FILE, TEST_COPY)
        report["copied_now"] = True
    report["test_copy_size"] = TEST_COPY.stat().st_size
    report["test_copy_sha256"] = sha256_file(TEST_COPY)
    report["copy_matches_input"] = report["test_copy_sha256"] == report["input_sha256"]
    return report


def activate_app() -> OsascriptResult:
    script = f'''tell application id "{APP_BUNDLE_ID}"
    activate
end tell'''
    return run_osascript(script)


def bring_document_to_front(doc_name: str) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set index of (first window whose name is "{escaped_doc}") to 1
end tell'''
    return run_osascript(script)


def open_document(path: Path) -> OsascriptResult:
    posix = escape_applescript(str(path))
    script = f'''tell application id "{APP_BUNDLE_ID}"
    open POSIX file "{posix}"
end tell'''
    return run_osascript(script)


def close_document(name: str) -> OsascriptResult:
    escaped = escape_applescript(name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    close (first document whose name is "{escaped}") saving no
end tell'''
    return run_osascript(script)


def read_selection_property(doc_name: str, property_name: str) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_doc}"
    return ({property_name} of selection of d)
end tell'''
    return run_osascript(script)


def query_frontmost_context() -> OsascriptResult:
    script = f'''tell application id "{APP_BUNDLE_ID}"
    return {{name of document 1, (frontmost as text)}}
end tell'''
    return run_osascript(script)


def query_command_state(command_name: str) -> OsascriptResult:
    escaped = escape_applescript(command_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    return {{name of command "{escaped}", (enabled of command "{escaped}") as text, (short description of command "{escaped}")}}
end tell'''
    return run_osascript(script)


def select_all_via_do_command() -> OsascriptResult:
    script = f'''tell application id "{APP_BUNDLE_ID}"
    do command "selectAll"
end tell'''
    return run_osascript(script)


def print_result(label: str, result: OsascriptResult) -> None:
    print(f"  [{label}] returncode={result.returncode}, 耗时={result.duration_seconds:.3f}s, "
          f"timed_out={result.timed_out}")
    print(f"    stdout={result.stdout!r}")
    print(f"    stderr={result.stderr!r}")
    if result.exception:
        print(f"    exception={result.exception}")


def main() -> int:
    print(f"项目根目录: {PROJECT_ROOT}")

    print("\n" + "=" * 70)
    print("Step 1: 环境与字典检查")
    print("=" * 70)
    env_info = check_environment_and_dictionary()
    print(json.dumps(env_info, ensure_ascii=False, indent=2))
    if not env_info.get("app_exists") or not env_info.get("running_pids"):
        print("ChemDraw 应用不存在或未运行，终止实验（不擅自启动/退出 ChemDraw）。")
        return 1

    docs_query, before_docs = get_documents()
    print(f"实验前已打开文档: {before_docs}")
    user_docs = {d.name for d in before_docs}
    if any(d.name == TEST_COPY.name for d in before_docs):
        print(f"检测到同名测试文档已打开，请先处理后再运行: {TEST_COPY.name}")
        return 1

    print("\n" + "=" * 70)
    print("Step 2: 准备测试文件副本")
    print("=" * 70)
    copy_info = prepare_test_copy()
    print(json.dumps(copy_info, ensure_ascii=False, indent=2))
    if not copy_info.get("input_exists") or not TEST_COPY.exists():
        print("缺少 workspace/input 测试文件，无法进行实验。")
        return 1
    if not copy_info.get("copy_matches_input"):
        print("测试副本与输入文件 sha256 不一致，终止以避免使用被篡改副本。")
        return 1

    print("\n" + "=" * 70)
    print("Step 3: 打开测试副本并读取 selection")
    print("=" * 70)
    activate_res = activate_app()
    print_result("activate app", activate_res)
    open_res = open_document(TEST_COPY)
    print("打开副本的 AppleScript:")
    print(open_res.script)
    print_result("open", open_res)

    docs_query_after, docs_after_open = get_documents()
    new_docs = [d for d in docs_after_open if d.name not in user_docs]
    test_doc = next((d for d in new_docs if Path(d.path).resolve() == TEST_COPY.resolve()), None)
    print(f"打开后新文档: {new_docs}")
    if test_doc is None or open_res.returncode != 0 or open_res.timed_out:
        print("测试副本未能成功打开，终止实验。")
        if test_doc is not None:
            close_document(test_doc.name)
        return 2

    front_res = query_frontmost_context()
    print("当前最前文档查询结果:", repr(front_res.stdout.strip()), "stderr=", repr(front_res.stderr.strip()))
    if not front_res.stdout.strip().startswith(TEST_COPY.name):
        print("测试文档未处于最前，使用标准窗口 index 置前本次测试文档（不操作系统其他文档）。")
        front_bring = bring_document_to_front(TEST_COPY.name)
        print_result("bring test document to front", front_bring)
        time.sleep(0.3)
        front_res = query_frontmost_context()
        print("置前后最前文档查询结果:", repr(front_res.stdout.strip()), "stderr=", repr(front_res.stderr.strip()))
    if not front_res.stdout.strip().startswith(TEST_COPY.name):
        print("[警告] 最前文档不是测试副本，为不操作用户文档将终止后续选择操作。")
        close_document(test_doc.name)
        return 3

    results: dict = {"without_selection": {}, "with_selection": {}}
    print("\n--- 3.1 没有明确选中对象时读取属性 ---")
    for prop in SELECTION_PROPERTIES:
        res = read_selection_property(test_doc.name, prop)
        results["without_selection"][prop] = res.to_dict()
        print(f"属性: {prop}")
        print(f"  AppleScript: {res.script}")
        print_result(prop, res)

    print("\n--- 3.2 通过已声明的 do 命令触发运行时命令 selectAll ---")
    cmd_state = query_command_state("selectAll")
    print("selectAll 命令状态查询:")
    print(f"  AppleScript: {cmd_state.script}")
    print_result("command state", cmd_state)

    do_res = select_all_via_do_command()
    print("执行选择命令:")
    print(do_res.script)
    print_result("do selectAll", do_res)
    results["select_all"] = {
        "command_state": cmd_state.to_dict(),
        "do_result": do_res.to_dict(),
    }

    if do_res.returncode != 0 or do_res.timed_out:
        print("选择操作失败，无法在自动化中创建 selection；后续选择态读取未执行。")
        results["with_selection"] = None
    else:
        print("\n--- 3.3 有选中对象时读取属性 ---")
        for prop in SELECTION_PROPERTIES:
            res = read_selection_property(test_doc.name, prop)
            results["with_selection"][prop] = res.to_dict()
            print(f"属性: {prop}")
            print(f"  AppleScript: {res.script}")
            print_result(prop, res)

        smiles = results["with_selection"]["SMILES"]["stdout"].strip()
        results["smiles_component_count"] = len(smiles.split(".")) if smiles else 0

    print("\n--- 3.4 关闭本次实验打开的测试文档（保留用户原有文档） ---")
    close_res = close_document(test_doc.name)
    print(f"关闭 {test_doc.name!r}: returncode={close_res.returncode}, stderr={close_res.stderr!r}")

    _, docs_final = get_documents()
    print(f"实验后已打开文档: {docs_final}")
    results["final_documents"] = [asdict(d) for d in docs_final]

    print("\n" + "=" * 70)
    print("Step 4: 结果汇总")
    print("=" * 70)
    for phase in ("without_selection", "with_selection"):
        print(f"\n[{phase}]")
        phase_data = results.get(phase)
        if not phase_data:
            print("  未执行")
            continue
        for prop in SELECTION_PROPERTIES:
            item = phase_data.get(prop, {})
            print(f"  {prop}: rc={item.get('returncode')}, stdout={item.get('stdout', '').strip()!r}, "
                  f"stderr={item.get('stderr', '').strip()!r}, duration={item.get('duration_seconds', 0):.3f}s")
    if "smiles_component_count" in results:
        print(f"选中态 SMILES 组分数（按 '.' 分割）: {results['smiles_component_count']}")

    with_open_ok = bool(results.get("with_selection"))
    without_ok = all(
        results["without_selection"].get(p, {}).get("returncode") == 0 for p in SELECTION_PROPERTIES
    )
    read_nonempty = False
    if with_open_ok:
        read_nonempty = bool(results["with_selection"]["SMILES"]["stdout"].strip()) and all(
            results["with_selection"][p]["returncode"] == 0 for p in SELECTION_PROPERTIES
        )
    print(f"\n未选中态属性读取调用全部返回0: {without_ok}")
    print(f"选中态属性读取全部返回0且 SMILES 非空: {read_nonempty}")
    return 0 if (without_ok and read_nonempty) else 4


if __name__ == "__main__":
    sys.exit(main())
