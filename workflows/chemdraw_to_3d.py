"""端到端工作流：ChemDraw CDXML → RDKit → ETKDG 3D → MMFF 优化 → SDF。

工作流通过 Tools 层调用 ChemDraw 与 RDKit Adapter，记录每一步的名称、输入、输出、
起止时间、状态与错误；某一步失败后停止执行后续依赖步骤，并始终按安全策略关闭
本轮打开的 ChemDraw 受管文档。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from adapters.chemdraw.base import WorkspacePolicy
from harness.config import (
    DEFAULT_FORCE_FIELD,
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_SEED,
    PROJECT_ROOT,
    ensure_workspace_dirs,
    get_workspace_root,
)
from harness.serialization import error_result, to_jsonable
from tools import ChemDrawToolset, RDKitToolset

WORKFLOW_NAME = "chemdraw_to_3d_workflow"

PLANNED_STEPS: tuple[str, ...] = (
    "check_chemdraw_availability",
    "check_rdkit_availability",
    "open_document",
    "select_all",
    "read_selection",
    "validate_smiles",
    "rdkit_parse_smiles",
    "rdkit_get_molecule_info",
    "rdkit_generate_3d_conformer",
    "rdkit_optimize_conformer",
    "rdkit_export_sdf",
    "verify_output",
    "close_document",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_path(path: Path | str) -> Path:
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return p.resolve()


def _compact_output(output: Any) -> Any:
    """保留工具输出中的关键信息，避免报告中重复嵌入超长内容。"""
    if not isinstance(output, dict):
        return to_jsonable(output)
    if not output.get("success"):
        return {
            "success": False,
            "error": output.get("error"),
            "metadata": output.get("metadata"),
        }
    data = output.get("data")
    if isinstance(data, dict):
        compact = dict(data)
        # 保留 SMILES 等关键字段；properties 若过大也原样保留（SDF 属性较短）。
        return {"success": True, "data": compact, "metadata": output.get("metadata")}
    return {"success": True, "data": data, "metadata": output.get("metadata")}


def _make_step_error(
    *,
    message: str,
    code: str = "ADAPTER_ERROR",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "category": "WorkflowStepError",
        "message": message,
        "retryable": False,
        "details": dict(details or {}),
    }


def _write_report_file(
    report_path: Path,
    report: dict[str, Any],
    *,
    workspace_root: Path,
    overwrite: bool,
) -> tuple[str | None, str | None]:
    try:
        workspace = WorkspacePolicy(workspace_root)
        resolved = workspace.resolve_for_write(report_path, overwrite=overwrite)
        resolved.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        return str(resolved), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def run_chemdraw_to_3d_workflow(
    input_path: Path | str,
    output_path: Path | str | None = None,
    *,
    seed: int = DEFAULT_SEED,
    force_field: str = DEFAULT_FORCE_FIELD,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    overwrite: bool = False,
    component_index: int | None = None,
    report_path: Path | str | None = None,
    workspace_root: Path | str | None = None,
    chemdraw_tools: ChemDrawToolset | None = None,
    rdkit_tools: RDKitToolset | None = None,
) -> dict[str, Any]:
    """执行 ChemDraw → RDKit → 3D 构象 → MMFF 优化 → SDF 导出工作流。

    参数：
    - input_path: workspace 内的 CDXML 输入路径；
    - output_path: 输出 SDF 路径，默认 workspace/output/chemdraw_to_3d_<runid>.sdf；
    - seed / force_field / max_iterations: ETKDG 与 MMFF 参数；
    - overwrite: 是否允许覆盖已存在的输出文件（仍受 workspace 安全规则限制）；
    - component_index: 可选，多组分 SMILES 时选择第 N 个组分（按 "." 分割，从 0 开始）；
    - report_path: 可选报告 JSON 路径，默认与输出同目录的 <stem>_report.json；
    - workspace_root / chemdraw_tools / rdkit_tools: 便于测试注入。
    """
    workflow_started_at = _now_iso()
    t0 = time.perf_counter()
    run_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
    root = Path(workspace_root).expanduser().resolve() if workspace_root else get_workspace_root()
    ensure_workspace_dirs(root)

    resolved_input = _resolve_path(input_path)
    if output_path is None:
        resolved_output = (root / "output" / f"chemdraw_to_3d_{run_id}.sdf").resolve()
    else:
        resolved_output = _resolve_path(output_path)
    if report_path is None:
        resolved_report_path = resolved_output.with_name(f"{resolved_output.stem}_report.json")
    else:
        resolved_report_path = _resolve_path(report_path)

    chemdraw = chemdraw_tools or ChemDrawToolset(workspace_root=root)
    rdkit = rdkit_tools or RDKitToolset(workspace_root=root)

    steps: list[dict[str, Any]] = []
    parameters = {
        "seed": seed,
        "force_field": force_field,
        "max_iterations": max_iterations,
        "overwrite": overwrite,
        "component_index": component_index,
    }
    report: dict[str, Any] = {
        "workflow": WORKFLOW_NAME,
        "run_id": run_id,
        "success": False,
        "input_path": str(resolved_input),
        "output_path": str(resolved_output),
        "parameters": parameters,
        "started_at": workflow_started_at,
        "finished_at": None,
        "duration_ms": None,
        "steps": steps,
        "result": {},
        "error": None,
        "report_path": None,
    }

    state: dict[str, Any] = {
        "document_token": None,
        "document_handle": None,
        "selection": None,
        "selected_smiles": None,
        "molecule_info": None,
        "conformer": None,
        "optimization": None,
        "export": None,
        "verification": None,
        "intermediate_3d_path": str((root / "intermediate" / f"chemdraw_to_3d_{run_id}_3d.sdf").resolve()),
        "intermediate_opt_path": str((root / "intermediate" / f"chemdraw_to_3d_{run_id}_optimized.sdf").resolve()),
    }
    input_hash_before: str | None = None
    primary_error: dict[str, Any] | None = None
    executed_names: set[str] = set()
    aborted = False

    def run_step(
        name: str,
        tool: str,
        step_input: Any,
        func: Callable[[], dict[str, Any]],
        validator: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        nonlocal aborted
        started_at = _now_iso()
        step_t0 = time.perf_counter()
        output: dict[str, Any] | None = None
        error: dict[str, Any] | None = None
        ok = False
        try:
            output = func()
            ok = bool(isinstance(output, dict) and output.get("success", False))
            if not ok:
                error = output.get("error") if isinstance(output, dict) else None
                if error is None:
                    error = _make_step_error(message="工具返回失败但未提供错误信息")
            elif validator is not None:
                error = validator(output)
                if error is not None:
                    ok = False
        except Exception as exc:  # noqa: BLE001
            error = _make_step_error(
                message="工作流步骤执行发生未预期异常",
                details={"exception_type": type(exc).__name__, "exception_message": str(exc)},
            )
            output = None
        ended_at = _now_iso()
        step = {
            "name": name,
            "status": "success" if ok else "failed",
            "tool": tool,
            "input": to_jsonable(step_input),
            "output": _compact_output(output),
            "started_at": started_at,
            "ended_at": ended_at,
            "duration_ms": round((time.perf_counter() - step_t0) * 1000.0, 3),
            "error": error,
        }
        steps.append(step)
        executed_names.add(name)
        if not ok:
            aborted = True
        return ok, output

    try:
        if resolved_input.exists():
            input_hash_before = _sha256(resolved_input)
        else:
            # 由 open_document 步骤返回规范的文件不存在错误。
            pass

        # 1. 检查 ChemDraw 可用性
        def validate_chemdraw(output: dict[str, Any]) -> dict[str, Any] | None:
            data = output.get("data") or {}
            if data.get("available"):
                return None
            return _make_step_error(
                message="ChemDraw 当前不可用",
                code="APPLICATION_UNAVAILABLE",
                details={"availability_reason": data.get("reason")},
            )

        ok, chemdraw_avail = run_step(
            "check_chemdraw_availability",
            "chemdraw_check_availability",
            {},
            chemdraw.check_availability,
            validate_chemdraw,
        )
        if ok and chemdraw_avail:
            report["result"]["chemdraw_availability"] = chemdraw_avail.get("data")

        # 2. 检查 RDKit 可用性
        def validate_rdkit(output: dict[str, Any]) -> dict[str, Any] | None:
            data = output.get("data") or {}
            if data.get("available"):
                return None
            return _make_step_error(
                message="RDKit 当前不可用",
                code="APPLICATION_UNAVAILABLE",
                details={"availability_reason": data.get("reason")},
            )

        if not aborted:
            ok, rdkit_avail = run_step(
                "check_rdkit_availability",
                "rdkit_check_availability",
                {},
                rdkit.check_availability,
                validate_rdkit,
            )
            if ok and rdkit_avail:
                report["result"]["rdkit_availability"] = rdkit_avail.get("data")

        # 3. 打开 CDXML
        if not aborted:
            ok, opened = run_step(
                "open_document",
                "chemdraw_open_document",
                {"path": str(resolved_input)},
                lambda: chemdraw.open_document(str(resolved_input)),
            )
            if ok and opened and isinstance(opened.get("data"), dict):
                data = opened["data"]
                state["document_token"] = data.get("document_token")
                state["document_handle"] = {
                    "document_token": data.get("document_token"),
                    "path": data.get("path"),
                    "display_name": data.get("display_name"),
                }

        # 4. 执行必要 selection 操作（全选）
        if not aborted and state["document_token"]:
            ok, _ = run_step(
                "select_all",
                "chemdraw_select_all",
                {"document_token": state["document_token"]},
                lambda: chemdraw.select_all(state["document_token"]),
            )

        # 5. 读取 selection（SMILES 等）
        if not aborted and state["document_token"]:
            ok, selection_out = run_step(
                "read_selection",
                "chemdraw_read_selection",
                {"document_token": state["document_token"]},
                lambda: chemdraw.read_selection(state["document_token"]),
            )
            if ok and selection_out:
                state["selection"] = selection_out.get("data")
                report["result"]["selection"] = state["selection"]

        # 6. 检查是否取得有效 SMILES / 选择组分
        def compute_selected_smiles() -> dict[str, Any]:
            selection = state.get("selection") or {}
            raw = selection.get("smiles")
            if not isinstance(raw, str) or not raw.strip():
                return error_result(
                    tool_name="workflow_validate_smiles",
                    operation="validate_smiles",
                    code="SELECTION_EMPTY",
                    category="WorkflowStepError",
                    message="ChemDraw selection 未返回有效 SMILES",
                    details={"smiles": raw},
                )
            parts = [part for part in raw.split(".") if part.strip()]
            if not parts:
                return error_result(
                    tool_name="workflow_validate_smiles",
                    operation="validate_smiles",
                    code="SELECTION_EMPTY",
                    category="WorkflowStepError",
                    message="SMILES 不包含有效组分",
                )
            if component_index is None:
                selected = ".".join(parts)
            else:
                if (
                    not isinstance(component_index, int)
                    or isinstance(component_index, bool)
                    or component_index < 0
                    or component_index >= len(parts)
                ):
                    return error_result(
                        tool_name="workflow_validate_smiles",
                        operation="validate_smiles",
                        code="ADAPTER_ERROR",
                        category="WorkflowStepError",
                        message="component_index 超出 SMILES 组分数范围",
                        details={
                            "reason": "component_index_out_of_range",
                            "component_index": component_index,
                            "component_count": len(parts),
                        },
                    )
                selected = parts[component_index]
            state["selected_smiles"] = selected
            return {
                "success": True,
                "data": {
                    "selection_smiles": raw,
                    "selected_smiles": selected,
                    "component_index": component_index,
                    "component_count": len(parts),
                },
                "error": None,
                "metadata": {
                    "operation": "validate_smiles",
                    "duration_ms": 0.0,
                    "target_path": None,
                    "warnings": [],
                    "tool": "workflow_validate_smiles",
                },
            }

        if not aborted and state["selection"] is not None:
            ok, _ = run_step(
                "validate_smiles",
                "workflow_validate_smiles",
                {"selection_smiles": (state["selection"] or {}).get("smiles")},
                compute_selected_smiles,
            )

        # 7. RDKit 解析 SMILES
        if not aborted and state["selected_smiles"]:
            ok, parsed = run_step(
                "rdkit_parse_smiles",
                "rdkit_parse_smiles",
                {"smiles": state["selected_smiles"]},
                lambda: rdkit.parse_smiles(state["selected_smiles"]),
            )
            if ok and parsed and isinstance(parsed.get("data"), dict):
                state["molecule_info"] = parsed["data"]
                report["result"]["molecule_info"] = state["molecule_info"]

        # 8. 获取分子基础信息
        if not aborted and state["selected_smiles"]:
            ok, info_out = run_step(
                "rdkit_get_molecule_info",
                "rdkit_get_molecule_info",
                {"smiles": state["selected_smiles"]},
                lambda: rdkit.get_molecule_info(smiles=state["selected_smiles"]),
            )
            if ok and info_out and isinstance(info_out.get("data"), dict):
                state["molecule_info"] = info_out["data"]
                report["result"]["molecule_info"] = state["molecule_info"]

        molecule_id = (state["molecule_info"] or {}).get("molecule_id")

        # 9. 生成三维构象
        if not aborted and state["selected_smiles"]:
            ok, conformer_out = run_step(
                "rdkit_generate_3d_conformer",
                "rdkit_generate_3d_conformer",
                {
                    "smiles": state["selected_smiles"],
                    "seed": seed,
                    "output_path": state["intermediate_3d_path"],
                },
                lambda: rdkit.generate_3d_conformer(
                    smiles=state["selected_smiles"],
                    seed=seed,
                    output_path=state["intermediate_3d_path"],
                    molecule_id=molecule_id,
                ),
            )
            if ok and conformer_out and isinstance(conformer_out.get("data"), dict):
                state["conformer"] = conformer_out["data"]
                report["result"]["conformer"] = state["conformer"]

        # 10. 执行 MMFF 优化
        if not aborted and state["conformer"]:
            ok, opt_out = run_step(
                "rdkit_optimize_conformer",
                "rdkit_optimize_conformer",
                {
                    "input_path": state["intermediate_3d_path"],
                    "output_path": state["intermediate_opt_path"],
                    "force_field": force_field,
                    "max_iterations": max_iterations,
                },
                lambda: rdkit.optimize_conformer(
                    state["intermediate_3d_path"],
                    output_path=state["intermediate_opt_path"],
                    force_field=force_field,
                    max_iterations=max_iterations,
                    molecule_id=molecule_id,
                ),
            )
            if ok and opt_out and isinstance(opt_out.get("data"), dict):
                state["optimization"] = opt_out["data"]
                report["result"]["optimization"] = state["optimization"]

        # 11. 导出 SDF
        if not aborted and state["optimization"]:
            optimization = state["optimization"]
            ok, export_out = run_step(
                "rdkit_export_sdf",
                "rdkit_export_molecule",
                {
                    "input_path": state["intermediate_opt_path"],
                    "output_path": str(resolved_output),
                    "output_format": "sdf",
                },
                lambda: rdkit.export_molecule(
                    str(resolved_output),
                    input_path=state["intermediate_opt_path"],
                    output_format="sdf",
                    overwrite=overwrite,
                    molecule_id=optimization.get("molecule_id") or molecule_id,
                    force_field=optimization.get("force_field"),
                    optimization_status=optimization.get("status"),
                    energy=optimization.get("energy"),
                ),
            )
            if ok and export_out:
                state["export"] = export_out.get("data")
                report["result"]["export"] = state["export"]

        # 12. 验证输出文件存在且可重新解析
        def validate_output(_: dict[str, Any]) -> dict[str, Any] | None:
            if not resolved_output.exists() or not resolved_output.is_file():
                return _make_step_error(
                    message="输出 SDF 文件不存在",
                    code="FILE_OPERATION",
                    details={"output_path": str(resolved_output)},
                )
            if resolved_output.stat().st_size <= 0:
                return _make_step_error(
                    message="输出 SDF 文件为空",
                    code="FILE_OPERATION",
                    details={"output_path": str(resolved_output)},
                )
            if resolved_output.resolve() == resolved_input.resolve():
                return _make_step_error(
                    message="输出路径与输入路径相同，拒绝覆盖原始输入",
                    code="WORKSPACE_VIOLATION",
                )
            if input_hash_before is not None:
                if not resolved_input.exists() or _sha256(resolved_input) != input_hash_before:
                    return _make_step_error(
                        message="原始输入文件在流程执行期间发生变化",
                        code="WORKSPACE_VIOLATION",
                        details={"input_path": str(resolved_input)},
                    )
            return None

        if not aborted and state["export"]:
            ok, verify_out = run_step(
                "verify_output",
                "rdkit_read_molecule",
                {"input_path": str(resolved_output), "record_index": 0},
                lambda: _verify_output_output(rdkit, resolved_output),
                validate_output,
            )
            if ok and verify_out:
                state["verification"] = verify_out.get("data")
                report["result"]["verification"] = state["verification"]
                report["result"]["input_unchanged"] = (
                    input_hash_before is not None
                    and resolved_input.exists()
                    and _sha256(resolved_input) == input_hash_before
                )
                report["result"]["input_sha256"] = input_hash_before or (
                    _sha256(resolved_input) if resolved_input.exists() else None
                )
                report["result"]["output_size_bytes"] = resolved_output.stat().st_size
                report["result"]["output_sha256"] = _sha256(resolved_output)

        # 找到首个失败步骤作为报告主错误
        for step in steps:
            if step["status"] == "failed":
                primary_error = step.get("error") or _make_step_error(message=f"步骤 {step['name']} 失败")
                break

    finally:
        # 安全关闭本轮打开的受管文档（即使前序步骤失败也执行）
        close_step_output: dict[str, Any] | None = None
        if state["document_token"]:
            started_at = _now_iso()
            step_t0 = time.perf_counter()
            try:
                close_out = chemdraw.close_document(state["document_token"])
                close_step_output = close_out
                close_ok = bool(close_out.get("success"))
                close_err = close_out.get("error")
            except Exception as exc:  # noqa: BLE001
                close_out = None
                close_ok = False
                close_err = _make_step_error(
                    message="关闭文档步骤发生未预期异常",
                    details={"exception_type": type(exc).__name__},
                )
            steps.append(
                {
                    "name": "close_document",
                    "status": "success" if close_ok else "failed",
                    "tool": "chemdraw_close_document",
                    "input": {"document_token": state["document_token"]},
                    "output": _compact_output(close_out),
                    "started_at": started_at,
                    "ended_at": _now_iso(),
                    "duration_ms": round((time.perf_counter() - step_t0) * 1000.0, 3),
                    "error": None if close_ok else close_err,
                }
            )
            executed_names.add("close_document")
            if not close_ok and primary_error is None:
                primary_error = close_err or _make_step_error(message="关闭文档失败")
            if not close_ok:
                aborted = True
        elif "close_document" not in executed_names:
            # 未打开任何文档时标记 close_document 为 skipped
            steps.append(
                {
                    "name": "close_document",
                    "status": "skipped",
                    "tool": "chemdraw_close_document",
                    "input": None,
                    "output": None,
                    "started_at": None,
                    "ended_at": None,
                    "duration_ms": 0.0,
                    "error": None,
                }
            )
            executed_names.add("close_document")

        # 未执行到的后续步骤标记 skipped（close_document 已在上面处理）
        for name in PLANNED_STEPS:
            if name not in executed_names:
                steps.append(
                    {
                        "name": name,
                        "status": "skipped",
                        "tool": None,
                        "input": None,
                        "output": None,
                        "started_at": None,
                        "ended_at": None,
                        "duration_ms": 0.0,
                        "error": None,
                    }
                )

        # 判断整体成功：无 failed 步骤、无 skipped（close 除外允许 skipped 未打开）、且输出验证完成
        failed_steps = [s for s in steps if s["status"] == "failed"]
        skipped_steps = [s for s in steps if s["status"] == "skipped" and s["name"] != "close_document"]
        overall_success = (
            not failed_steps
            and not skipped_steps
            and primary_error is None
            and state["export"] is not None
            and state["verification"] is not None
        )
        report["success"] = bool(overall_success)
        if not overall_success:
            report["error"] = primary_error or _make_step_error(message="工作流未完成全部步骤")
        report["finished_at"] = _now_iso()
        report["duration_ms"] = round((time.perf_counter() - t0) * 1000.0, 3)

        # 写入报告（失败不影响已生成的报告内容，但会记录错误）
        report_text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
        report_for_write = json.loads(report_text)
        actual_report_path, report_write_error = _write_report_file(
            resolved_report_path,
            report_for_write,
            workspace_root=root,
            overwrite=overwrite,
        )
        report["report_path"] = actual_report_path
        if report_write_error:
            report["report_write_error"] = report_write_error
        else:
            # 报告文件写入后再更新一次自身路径字段（保持文件内容包含 report_path）
            if actual_report_path:
                try:
                    Path(actual_report_path).write_text(
                        json.dumps(report, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8",
                    )
                except Exception:  # noqa: BLE001
                    pass

    return report


def _verify_output_output(rdkit: RDKitToolset, output_path: Path) -> dict[str, Any]:
    """重新调用 rdkit_read_molecule 工具解析输出文件，验证记录可读。"""
    output = rdkit.read_molecule(str(output_path), record_index=0, all_records=False)
    if not output.get("success"):
        return output
    data = output.get("data") or {}
    properties = data.get("properties") or {}
    required_props = ("molecule_id", "SMILES", "MolecularFormula", "force_field", "optimization_status")
    missing = [key for key in required_props if key not in properties]
    if missing:
        return error_result(
            tool_name="rdkit_read_molecule",
            operation="verify_output",
            code="FILE_OPERATION",
            category="WorkflowStepError",
            message="输出 SDF 缺少必要的分子属性",
            details={"missing_properties": missing, "available_properties": sorted(properties)},
        )
    if not data.get("has_3d_coords"):
        return error_result(
            tool_name="rdkit_read_molecule",
            operation="verify_output",
            code="FILE_OPERATION",
            category="WorkflowStepError",
            message="输出 SDF 未包含三维坐标",
            details={"has_3d_coords": False},
        )
    enriched = dict(output)
    enriched["data"] = {
        "record_count": data.get("record_count"),
        "molecule_id": data.get("molecule_id"),
        "canonical_smiles": data.get("canonical_smiles"),
        "molecular_formula": data.get("molecular_formula"),
        "molecular_weight": data.get("molecular_weight"),
        "atom_count": data.get("atom_count"),
        "bond_count": data.get("bond_count"),
        "has_3d_coords": data.get("has_3d_coords"),
        "properties": properties,
        "reparsed_successfully": True,
    }
    return enriched


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="ChemDraw CDXML → RDKit ETKDG 3D → MMFF 优化 → SDF 工作流"
    )
    parser.add_argument("--input", required=True, help="workspace 内的 CDXML 输入文件路径")
    parser.add_argument("--output", default=None, help="输出 SDF 路径（默认 workspace/output/chemdraw_to_3d_<runid>.sdf）")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="ETKDG 随机种子（默认 42）")
    parser.add_argument("--force-field", default=DEFAULT_FORCE_FIELD, help="MMFF94 或 MMFF94s（默认 MMFF94）")
    parser.add_argument("--max-iterations", type=int, default=DEFAULT_MAX_ITERATIONS, help="最大优化迭代次数（默认 200）")
    parser.add_argument("--component-index", type=int, default=None, help="多组分 SMILES 时选择第 N 个组分（从 0 开始）")
    parser.add_argument("--overwrite", action="store_true", help="允许覆盖已存在的输出与报告文件")
    parser.add_argument("--report", default=None, help="报告 JSON 路径（默认与输出同目录 <stem>_report.json）")
    args = parser.parse_args(argv)

    report = run_chemdraw_to_3d_workflow(
        args.input,
        args.output,
        seed=args.seed,
        force_field=args.force_field,
        max_iterations=args.max_iterations,
        overwrite=args.overwrite,
        component_index=args.component_index,
        report_path=args.report,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
