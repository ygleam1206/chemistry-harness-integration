#!/usr/bin/env python3
"""M3-B：ChemDraw clean 结构整理实验。

仅使用 Python 标准库；只操作 workspace/ 中的测试副本，不操作用户原有文档。
clean 仅表示二维绘图布局整理，不代表三维构象优化或能量最小化。
"""

from __future__ import annotations

import hashlib
import json
import math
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
OUTPUT_DIR = PROJECT_ROOT / "workspace" / "output"

CLEAN_COPY = INTERMEDIATE_DIR / "chemdraw_clean_test.cdxml"
BEFORE_FILE = OUTPUT_DIR / "chemdraw_clean_before.cdxml"
AFTER_FILE = OUTPUT_DIR / "chemdraw_clean_after.cdxml"
AFTER_SELECTION_FILE = OUTPUT_DIR / "chemdraw_clean_selection_after.cdxml"

CDXML_UTI = "com.perkinelmer.cdxml"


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


@dataclass
class CdxmlSummary:
    atom_count: int
    bond_count: int
    fragment_count: int
    atom_ids: list[str]
    atom_elements: list[str]
    coords_by_id: dict[str, tuple[float, float]]
    coords_in_order: list[tuple[float, float]]
    bonds: list[tuple[str, str, str]]
    topology_signature: list[tuple[str, str, str]]
    bbox: Optional[list[float]]
    bbox_attr: Optional[str]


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
    clean_el = None
    for cmd in root.iter("command"):
        if cmd.attrib.get("name") == "clean":
            clean_el = cmd
            break

    responds_classes: list[str] = []
    for cls in root.iter("class"):
        for resp in cls.findall("responds-to"):
            if resp.attrib.get("name") == "clean":
                responds_classes.append(cls.attrib.get("name", ""))

    info["dictionary_clean"] = {
        "found": clean_el is not None,
        "raw_xml": ET.tostring(clean_el, encoding="unicode").strip() if clean_el is not None else None,
        "attributes": dict(clean_el.attrib) if clean_el is not None else None,
        "direct_parameter": (
            dict(clean_el.find("direct-parameter").attrib)
            if clean_el is not None and clean_el.find("direct-parameter") is not None
            else None
        ),
        "parameters": (
            [dict(p.attrib) for p in clean_el.findall("parameter")]
            if clean_el is not None
            else []
        ),
        "result": (
            dict(clean_el.find("result").attrib)
            if clean_el is not None and clean_el.find("result") is not None
            else None
        ),
        "responds_to_classes": responds_classes,
    }
    return info


def prepare_test_copy() -> dict:
    report: dict = {
        "input_file": str(INPUT_FILE),
        "input_exists": INPUT_FILE.exists(),
        "test_copy": str(CLEAN_COPY),
        "copied_now": False,
    }
    if not INPUT_FILE.exists():
        return report
    INTERMEDIATE_DIR.mkdir(parents=True, exist_ok=True)
    report["input_size"] = INPUT_FILE.stat().st_size
    report["input_sha256"] = sha256_file(INPUT_FILE)
    if not CLEAN_COPY.exists():
        shutil.copyfile(INPUT_FILE, CLEAN_COPY)
        report["copied_now"] = True
    report["test_copy_size"] = CLEAN_COPY.stat().st_size
    report["test_copy_sha256"] = sha256_file(CLEAN_COPY)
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


def save_document_as(doc_name: str, output_path: Path, file_type: str = CDXML_UTI) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    escaped_path = escape_applescript(str(output_path))
    escaped_type = escape_applescript(file_type)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_doc}"
    save d in POSIX file "{escaped_path}" as "{escaped_type}"
end tell'''
    return run_osascript(script)


def query_front_document_name() -> OsascriptResult:
    script = f'''tell application id "{APP_BUNDLE_ID}"
    return name of document 1
end tell'''
    return run_osascript(script)


def select_all_via_do_command() -> OsascriptResult:
    script = f'''tell application id "{APP_BUNDLE_ID}"
    do command "selectAll"
end tell'''
    return run_osascript(script)


def read_selection_property(doc_name: str, property_name: str) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_doc}"
    return ({property_name} of selection of d)
end tell'''
    return run_osascript(script)


def clean_document(doc_name: str) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_doc}"
    clean d
end tell'''
    return run_osascript(script)


def clean_selection(doc_name: str) -> OsascriptResult:
    escaped_doc = escape_applescript(doc_name)
    script = f'''tell application id "{APP_BUNDLE_ID}"
    set d to first document whose name is "{escaped_doc}"
    clean (selection of d)
end tell'''
    return run_osascript(script)


def print_result(label: str, result: OsascriptResult) -> None:
    print(f"  [{label}] returncode={result.returncode}, 耗时={result.duration_seconds:.3f}s, "
          f"timed_out={result.timed_out}")
    print(f"    AppleScript={result.script!r}")
    print(f"    stdout={result.stdout!r}")
    print(f"    stderr={result.stderr!r}")
    if result.exception:
        print(f"    exception={result.exception}")


def open_fresh_copy(expected_name: str, user_doc_names: set[str]) -> Optional[DocumentInfo]:
    activate_res = activate_app()
    print_result("activate app", activate_res)
    res = open_document(CLEAN_COPY)
    print_result(f"open {CLEAN_COPY.name}", res)
    if res.returncode != 0 or res.timed_out:
        return None
    _, docs = get_documents()
    candidates = [d for d in docs if d.name not in user_doc_names]
    doc = next((d for d in candidates if Path(d.path).resolve() == CLEAN_COPY.resolve()), None)
    if doc is None or doc.name != expected_name:
        print(f"未能按预期定位新打开文档: candidates={candidates}")
        for cand in candidates:
            close_document(cand.name)
        return None
    front = query_front_document_name()
    print(f"  最前文档名: {front.stdout.strip()!r} (rc={front.returncode})")
    if front.stdout.strip() != expected_name:
        print("  测试文档未处于最前，使用标准窗口 index 置前本次测试文档（不操作系统其他文档）。")
        front_bring = bring_document_to_front(expected_name)
        print_result("bring test document to front", front_bring)
        time.sleep(0.3)
        front = query_front_document_name()
        print(f"  置前后最前文档名: {front.stdout.strip()!r} (rc={front.returncode})")
    if front.stdout.strip() != expected_name:
        print(f"[警告] 最前文档不是 {expected_name!r}，为避免操作错误文档终止当前阶段。")
        close_document(doc.name)
        return None
    return doc


def parse_cdxml(path: Path) -> tuple[CdxmlSummary, ET.Element]:
    root = ET.parse(path).getroot()
    atoms = list(root.iter("n"))
    bonds = list(root.iter("b"))
    fragments = list(root.iter("fragment"))

    atom_ids: list[str] = []
    elements: list[str] = []
    coords_by_id: dict[str, tuple[float, float]] = {}
    coords_in_order: list[tuple[float, float]] = []
    for atom in atoms:
        atom_id = atom.attrib.get("id", "")
        atom_ids.append(atom_id)
        elements.append(atom.attrib.get("Z", ""))
        p = atom.attrib.get("p", "0 0").split()
        x, y = float(p[0]), float(p[1])
        coords_by_id[atom_id] = (x, y)
        coords_in_order.append((x, y))

    bond_tuples: list[tuple[str, str, str]] = []
    for bond in bonds:
        b = bond.attrib.get("B", "")
        e = bond.attrib.get("E", "")
        order = bond.attrib.get("Order", "1")
        bond_tuples.append((b, e, order))
    topology = sorted((min(a, b, key=lambda v: int(v)), max(a, b, key=lambda v: int(v)), order)
                      for a, b, order in bond_tuples)

    xs = [c[0] for c in coords_in_order]
    ys = [c[1] for c in coords_in_order]
    bbox = [min(xs), min(ys), max(xs), max(ys)] if xs else None
    summary = CdxmlSummary(
        atom_count=len(atoms),
        bond_count=len(bonds),
        fragment_count=len(fragments),
        atom_ids=atom_ids,
        atom_elements=elements,
        coords_by_id=coords_by_id,
        coords_in_order=coords_in_order,
        bonds=bond_tuples,
        topology_signature=topology,
        bbox=bbox,
        bbox_attr=root.attrib.get("BoundingBox"),
    )
    return summary, root


def compare_cdxml(before: CdxmlSummary, after: CdxmlSummary) -> dict:
    result: dict = {
        "atom_count_before": before.atom_count,
        "atom_count_after": after.atom_count,
        "atom_count_equal": before.atom_count == after.atom_count,
        "bond_count_before": before.bond_count,
        "bond_count_after": after.bond_count,
        "bond_count_equal": before.bond_count == after.bond_count,
        "fragment_count_before": before.fragment_count,
        "fragment_count_after": after.fragment_count,
        "fragment_count_equal": before.fragment_count == after.fragment_count,
        "atom_order_ids_equal": before.atom_ids == after.atom_ids,
        "atom_elements_equal_in_order": before.atom_elements == after.atom_elements,
        "topology_equal": before.topology_signature == after.topology_signature,
        "bbox_before": before.bbox,
        "bbox_after": after.bbox,
        "bbox_attr_before": before.bbox_attr,
        "bbox_attr_after": after.bbox_attr,
    }

    displacements: list[float] = []
    per_atom: list[dict] = []
    if set(before.coords_by_id) == set(after.coords_by_id):
        for atom_id in before.atom_ids:
            bx, by = before.coords_by_id[atom_id]
            ax, ay = after.coords_by_id[atom_id]
            dist = math.hypot(ax - bx, ay - by)
            displacements.append(dist)
            per_atom.append({
                "id": atom_id,
                "before": [bx, by],
                "after": [ax, ay],
                "dx": ax - bx,
                "dy": ay - by,
                "distance": dist,
            })
        result["coordinate_compare_mode"] = "按原子 id 对齐"
    elif len(before.coords_in_order) == len(after.coords_in_order):
        for i, ((bx, by), (ax, ay)) in enumerate(zip(before.coords_in_order, after.coords_in_order)):
            dist = math.hypot(ax - bx, ay - by)
            displacements.append(dist)
            per_atom.append({
                "index": i,
                "before": [bx, by],
                "after": [ax, ay],
                "distance": dist,
            })
        result["coordinate_compare_mode"] = "按原子出现顺序对齐（id 集合不一致）"
    else:
        result["coordinate_compare_mode"] = "无法对齐原子坐标（数量/ id 不一致）"

    if displacements:
        moved_threshold = 1e-4
        result["max_displacement"] = max(displacements)
        result["mean_displacement"] = sum(displacements) / len(displacements)
        result["atoms_with_displacement_gt_1e-4"] = sum(1 for d in displacements if d > moved_threshold)
        result["atoms_with_any_displacement"] = sum(1 for d in displacements if d > 1e-9)
        result["layout_changed"] = any(d > moved_threshold for d in displacements)
        moved = sorted(
            [p for p in per_atom if p.get("distance", 0.0) > moved_threshold],
            key=lambda p: p["distance"],
            reverse=True,
        )
        result["top_5_moved_atoms"] = moved[:5]
    return result


def verify_export_file(path: Path) -> dict:
    info: dict = {"path": str(path), "exists": path.exists()}
    if not path.exists():
        return info
    info["size"] = path.stat().st_size
    info["sha256"] = sha256_file(path)
    try:
        summary, root = parse_cdxml(path)
        info["xml_parses"] = True
        info["root_tag"] = root.tag
        info["atom_count"] = summary.atom_count
        info["bond_count"] = summary.bond_count
        info["fragment_count"] = summary.fragment_count
    except Exception as exc:  # noqa: BLE001
        info["xml_parses"] = False
        info["parse_error"] = f"{type(exc).__name__}: {exc}"
    return info


def main() -> int:
    print(f"项目根目录: {PROJECT_ROOT}")
    results: dict = {}

    print("\n" + "=" * 70)
    print("Step 1: 环境与 clean 命令字典定义确认")
    print("=" * 70)
    env_info = check_environment_and_dictionary()
    print(json.dumps(env_info, ensure_ascii=False, indent=2))
    results["environment"] = env_info
    if not env_info.get("app_exists") or not env_info.get("running_pids"):
        print("ChemDraw 应用不存在或未运行，终止实验（不擅自启动/退出 ChemDraw）。")
        return 1

    _, docs_before = get_documents()
    print(f"实验前已打开文档: {docs_before}")
    user_doc_names = {d.name for d in docs_before}
    if any(d.name == CLEAN_COPY.name for d in docs_before):
        print(f"检测到同名测试文档已打开，请先处理后再运行: {CLEAN_COPY.name}")
        return 1

    for path in (BEFORE_FILE, AFTER_FILE, AFTER_SELECTION_FILE):
        if path.exists():
            print(f"输出文件已存在，为避免覆盖终止: {path}")
            return 1

    print("\n" + "=" * 70)
    print("Step 2: 准备独立 clean 测试副本并导出 clean 前 CDXML")
    print("=" * 70)
    copy_info = prepare_test_copy()
    print(json.dumps(copy_info, ensure_ascii=False, indent=2))
    results["copy"] = copy_info
    if not copy_info.get("input_exists") or not CLEAN_COPY.exists() or not copy_info.get("copy_matches_input"):
        print("测试副本准备失败，终止实验。")
        return 1

    # --- Phase A: before export ---
    doc = open_fresh_copy(CLEAN_COPY.name, user_doc_names)
    if doc is None:
        print("无法打开 clean 测试副本用于 clean 前导出，终止实验。")
        return 2

    select_before = select_all_via_do_command()
    print_result("selectAll (before)", select_before)
    before_smiles = read_selection_property(CLEAN_COPY.name, "SMILES")
    print_result("before SMILES", before_smiles)
    before_formula = read_selection_property(CLEAN_COPY.name, "Molecular Formula")
    print_result("before Molecular Formula", before_formula)
    results["before_smiles"] = before_smiles.to_dict()
    results["before_formula"] = before_formula.to_dict()

    save_before = save_document_as(CLEAN_COPY.name, BEFORE_FILE, CDXML_UTI)
    print_result("save before CDXML", save_before)
    results["save_before"] = save_before.to_dict()

    _, docs_after_save = get_documents()
    print(f"  保存前文件后的文档列表: {docs_after_save}")
    before_doc_info = next((d for d in docs_after_save if Path(d.path).resolve() == BEFORE_FILE.resolve()), None)
    print(f"  保存前文件后的文档条目: {before_doc_info}")
    if before_doc_info is not None:
        close_before = close_document(before_doc_info.name)
        print(f"  关闭 clean 前导出文档: returncode={close_before.returncode}, stderr={close_before.stderr!r}")
    else:
        close_before = close_document(CLEAN_COPY.name)
        print(f"  关闭 clean 前导出文档(按原名): returncode={close_before.returncode}, stderr={close_before.stderr!r}")
    _, docs_after_before_close = get_documents()
    print(f"  关闭 clean 前文档后的文档列表: {docs_after_before_close}")

    before_file_info = verify_export_file(BEFORE_FILE)
    print("clean 前输出校验:", json.dumps(before_file_info, ensure_ascii=False, indent=2))
    results["before_file"] = before_file_info
    if not before_file_info.get("exists") or not before_file_info.get("xml_parses"):
        print("clean 前 CDXML 导出失败，终止实验。")
        return 3

    print("\n" + "=" * 70)
    print("Step 3.1: 对 document 执行 clean")
    print("=" * 70)
    doc = open_fresh_copy(CLEAN_COPY.name, user_doc_names)
    if doc is None:
        print("无法重新打开 clean 测试副本，终止实验。")
        return 4

    clean_doc_res = clean_document(CLEAN_COPY.name)
    print_result("clean document", clean_doc_res)
    results["clean_document"] = clean_doc_res.to_dict()

    after_smiles = None
    after_formula = None
    if clean_doc_res.returncode == 0 and not clean_doc_res.timed_out:
        # 重新选中全部对象后读取属性，便于对比 clean 前后 SMILES / 分子式
        select_after = select_all_via_do_command()
        print_result("selectAll (after)", select_after)
        after_smiles = read_selection_property(CLEAN_COPY.name, "SMILES")
        print_result("after clean SMILES", after_smiles)
        after_formula = read_selection_property(CLEAN_COPY.name, "Molecular Formula")
        print_result("after clean Molecular Formula", after_formula)
        results["after_smiles"] = after_smiles.to_dict()
        results["after_formula"] = after_formula.to_dict()

        save_after = save_document_as(CLEAN_COPY.name, AFTER_FILE, CDXML_UTI)
        print_result("save after CDXML", save_after)
        results["save_after"] = save_after.to_dict()
    else:
        print("clean document 未成功，跳过 clean 后导出。")

    _, docs_after_clean_save = get_documents()
    print(f"  保存后文件后的文档列表: {docs_after_clean_save}")
    after_doc_info = next((d for d in docs_after_clean_save if Path(d.path).resolve() == AFTER_FILE.resolve()), None)
    print(f"  保存后文件后的文档条目: {after_doc_info}")
    if after_doc_info is not None:
        close_after = close_document(after_doc_info.name)
    else:
        close_after = close_document(CLEAN_COPY.name)
    print(f"  关闭 clean 测试文档: returncode={close_after.returncode}, stderr={close_after.stderr!r}")
    _, docs_after_clean_close = get_documents()
    print(f"  关闭 clean 测试文档后的文档列表: {docs_after_clean_close}")

    after_file_info = verify_export_file(AFTER_FILE)
    print("clean 后输出校验:", json.dumps(after_file_info, ensure_ascii=False, indent=2))
    results["after_file"] = after_file_info

    # --- Failing here is valid experimental result, but continue if file exists ---
    if not (clean_doc_res.returncode == 0 and after_file_info.get("exists") and after_file_info.get("xml_parses")):
        print("clean 对 document 执行或导出失败，清理后终止。")
        return 5

    before_summary, _ = parse_cdxml(BEFORE_FILE)
    after_summary, _ = parse_cdxml(AFTER_FILE)
    compare = compare_cdxml(before_summary, after_summary)
    results["compare_document_clean"] = compare
    print("\n--- clean 前后 CDXML 对比（document clean） ---")
    print(json.dumps(compare, ensure_ascii=False, indent=2))
    print(f"before SMILES == after SMILES (原始字符串): "
          f"{before_smiles.stdout.strip() == after_smiles.stdout.strip() if after_smiles else None}")
    print(f"before formula == after formula: "
          f"{before_formula.stdout.strip() == after_formula.stdout.strip() if after_formula else None}")
    results["smiles_equal_raw"] = (
        before_smiles.stdout.strip() == after_smiles.stdout.strip() if after_smiles else None
    )
    results["formula_equal"] = (
        before_formula.stdout.strip() == after_formula.stdout.strip() if after_formula else None
    )

    print("\n--- Step 4a: 重新打开 clean 后 CDXML 验证可读性 ---")
    reopen_res = open_document(AFTER_FILE)
    print_result(f"open {AFTER_FILE.name}", reopen_res)
    results["reopen_after"] = reopen_res.to_dict()
    if reopen_res.returncode == 0 and not reopen_res.timed_out:
        _, docs_reopen = get_documents()
        reopened = next((d for d in docs_reopen if Path(d.path).resolve() == AFTER_FILE.resolve()), None)
        print(f"  重新打开后的文档条目: {reopened}")
        if reopened is not None:
            select_reopen = select_all_via_do_command()
            print_result("selectAll (reopened after)", select_reopen)
            reopen_smiles = read_selection_property(reopened.name, "SMILES")
            print_result("reopened SMILES", reopen_smiles)
            reopen_formula = read_selection_property(reopened.name, "Molecular Formula")
            print_result("reopened Molecular Formula", reopen_formula)
            results["reopened_smiles"] = reopen_smiles.to_dict()
            results["reopened_formula"] = reopen_formula.to_dict()
            results["reopen_smiles_matches_before"] = (
                reopen_smiles.stdout.strip() == before_smiles.stdout.strip()
            )
            results["reopen_smiles_matches_after_clean"] = (
                reopen_smiles.stdout.strip() == after_smiles.stdout.strip() if after_smiles else None
            )
            results["reopen_formula_matches_before"] = (
                reopen_formula.stdout.strip() == before_formula.stdout.strip()
            )
            print(f"  重新打开后 SMILES 是否等于 clean 前: {results['reopen_smiles_matches_before']}")
            print(f"  重新打开后 SMILES 是否等于 clean 后内存值: {results['reopen_smiles_matches_after_clean']}")
            print(f"  重新打开后分子式是否等于 clean 前: {results['reopen_formula_matches_before']}")
            close_reopened = close_document(reopened.name)
            print(f"  关闭重新打开文档: returncode={close_reopened.returncode}, stderr={close_reopened.stderr!r}")

    print("\n" + "=" * 70)
    print("Step 3.2: 对 selection 执行 clean")
    print("=" * 70)
    doc = open_fresh_copy(CLEAN_COPY.name, user_doc_names)
    if doc is None:
        print("无法重新打开 clean 测试副本用于 selection clean，记录为未验证。")
        results["clean_selection_skipped"] = True
    else:
        select_sel = select_all_via_do_command()
        print_result("selectAll (for selection clean)", select_sel)
        sel_check = read_selection_property(CLEAN_COPY.name, "SMILES")
        print_result("selection SMILES before clean", sel_check)
        results["selection_clean_precheck_smiles"] = sel_check.to_dict()
        if select_sel.returncode == 0 and sel_check.returncode == 0 and sel_check.stdout.strip():
            clean_sel_res = clean_selection(CLEAN_COPY.name)
            print_result("clean selection", clean_sel_res)
            results["clean_selection"] = clean_sel_res.to_dict()
            if clean_sel_res.returncode == 0 and not clean_sel_res.timed_out:
                save_sel = save_document_as(CLEAN_COPY.name, AFTER_SELECTION_FILE, CDXML_UTI)
                print_result("save selection-cleaned CDXML", save_sel)
                results["save_selection_clean"] = save_sel.to_dict()
            else:
                print("clean selection 未成功。")
        else:
            print("未能确认存在非空 selection，跳过 selection clean。")
            results["clean_selection_skipped_reason"] = "selection 为空或 selectAll 失败"

        _, docs_after_sel = get_documents()
        sel_doc_info = next(
            (d for d in docs_after_sel if Path(d.path).resolve() == AFTER_SELECTION_FILE.resolve()), None
        )
        if sel_doc_info is not None:
            close_sel = close_document(sel_doc_info.name)
        else:
            close_sel = close_document(CLEAN_COPY.name)
        print(f"  关闭 selection clean 测试文档: returncode={close_sel.returncode}, stderr={close_sel.stderr!r}")

        results["selection_after_file"] = verify_export_file(AFTER_SELECTION_FILE)
        print("selection clean 后输出校验:",
              json.dumps(results["selection_after_file"], ensure_ascii=False, indent=2))
        if results["selection_after_file"].get("exists") and results["selection_after_file"].get("xml_parses"):
            sel_summary, _ = parse_cdxml(AFTER_SELECTION_FILE)
            compare_sel = compare_cdxml(before_summary, sel_summary)
            results["compare_selection_clean"] = compare_sel
            print("\n--- clean 前后 CDXML 对比（selection clean） ---")
            print(json.dumps(compare_sel, ensure_ascii=False, indent=2))

    _, docs_final = get_documents()
    print(f"\n实验后已打开文档: {docs_final}")
    results["final_documents"] = [asdict(d) for d in docs_final]

    # Final summary
    print("\n" + "=" * 70)
    print("Step 4b: 汇总")
    print("=" * 70)
    print(f"clean document returncode={clean_doc_res.returncode}, stdout={clean_doc_res.stdout!r}, "
          f"stderr={clean_doc_res.stderr!r}")
    print(f"clean 前后原子数: {before_summary.atom_count} -> {after_summary.atom_count}")
    print(f"clean 前后键数: {before_summary.bond_count} -> {after_summary.bond_count}")
    print(f"clean 前后片段数: {before_summary.fragment_count} -> {after_summary.fragment_count}")
    print(f"连接关系签名完全一致: {compare['topology_equal']}")
    print(f"原子元素序列一致: {compare['atom_elements_equal_in_order']}")
    print(f"SMILES 原始字符串一致: {results.get('smiles_equal_raw')}")
    print(f"分子式一致: {results.get('formula_equal')}")
    print(f"布局发生变化(位移>1e-4): {compare.get('layout_changed')}, "
          f"max_displacement={compare.get('max_displacement')}, "
          f"atoms_moved={compare.get('atoms_with_displacement_gt_1e-4')}")
    if "clean_selection" in results:
        print(f"clean selection returncode={results['clean_selection']['returncode']}, "
              f"stderr={results['clean_selection']['stderr']!r}")
        if "compare_selection_clean" in results:
            cs = results["compare_selection_clean"]
            print(f"selection clean 布局变化: {cs.get('layout_changed')}, "
                  f"max_displacement={cs.get('max_displacement')}, "
                  f"topology_equal={cs.get('topology_equal')}")
            print(f"selection clean SMILES 原始字符串一致: {results.get('smiles_equal_raw')} "
                  f"(selection clean 未单独读取 SMILES，仅以 CDXML 连接表对比)")
    else:
        print("clean selection 未执行或未完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
