"""Chemistry Harness MCP Server。

MCP Server 只负责协议注册、参数 Schema 和结果转发；AppleScript 调用在 ChemDraw
Adapter 内，RDKit 计算在 RDKit Adapter 内，本模块不包含平台或化学计算逻辑。

所有日志写入 stderr，避免污染 STDIO MCP 协议通信。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any, Callable

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from adapters.chemdraw import ErrorCode
from harness.config import get_workspace_root
from harness.logging_config import configure_logging, get_logger
from harness.serialization import error_result
from tools import ChemDrawToolset, RDKitToolset

logger = get_logger("mcp_server")


def _make_invoker(logger_obj: Any) -> Callable[[str, str, Callable[..., dict[str, Any]], tuple[Any, ...], dict[str, Any]], dict[str, Any]]:
    def invoke(
        tool_name: str,
        operation: str,
        func: Callable[..., dict[str, Any]],
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            return func(*args, **(kwargs or {}))
        except Exception as exc:  # noqa: BLE001
            logger_obj.exception("工具 %s 执行发生未处理异常", tool_name)
            return error_result(
                tool_name=tool_name,
                operation=operation,
                code=ErrorCode.ADAPTER_ERROR,
                category="UnhandledToolError",
                message="工具执行发生未预期错误",
                details={"exception_type": type(exc).__name__},
            )

    return invoke


def create_server(workspace_root: Path | str | None = None) -> MCPServer:
    """创建并注册全部 ChemDraw / RDKit MCP 工具的 MCPServer。"""
    configure_logging()
    root = Path(workspace_root) if workspace_root is not None else get_workspace_root()
    chemdraw = ChemDrawToolset(workspace_root=root)
    rdkit = RDKitToolset(workspace_root=root)
    invoke = _make_invoker(logger)

    server = MCPServer(
        name="chemistry-harness",
        instructions=(
            "化学科研软件自动化工具集。ChemDraw 工具通过 document_token 引用受管文档，"
            "RDKit 工具通过 workspace 内的分子文件路径传递结构；所有工具返回 "
            "success/data/error/metadata 结构。"
        ),
        version="0.1.0",
        log_level="WARNING",
    )

    # ------------------------------------------------------------------
    # ChemDraw Tools
    # ------------------------------------------------------------------

    @server.tool(name="chemdraw_check_availability", description="检查 ChemDraw 是否安装、运行、可响应并返回已验证能力清单。")
    def chemdraw_check_availability() -> dict[str, Any]:
        return invoke(
            "chemdraw_check_availability",
            "check_availability",
            chemdraw.check_availability,
        )

    @server.tool(name="chemdraw_open_document", description="打开 workspace 内的 CDXML 文件并返回受管文档 document_token；不会接管已打开的同路径文档。")
    def chemdraw_open_document(
        path: Annotated[str, Field(description="workspace 内的 CDXML 文件路径（绝对路径或相对项目路径）")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_open_document",
            "open_document",
            chemdraw.open_document,
            args=(path,),
        )

    @server.tool(name="chemdraw_read_selection", description="读取受管 ChemDraw 文档当前选区的 SMILES、分子式、分子量、精确质量与元素分析。")
    def chemdraw_read_selection(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_read_selection",
            "read_selection",
            chemdraw.read_selection,
            args=(document_token,),
        )

    @server.tool(name="chemdraw_select_all", description="将受管 ChemDraw 文档窗口置前并执行全选。")
    def chemdraw_select_all(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_select_all",
            "select_all",
            chemdraw.select_all,
            args=(document_token,),
        )

    @server.tool(name="chemdraw_clean_document", description="对受管 ChemDraw 文档执行二维布局 clean；layout_changed 保持 null，不承诺布局一定变化。")
    def chemdraw_clean_document(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_clean_document",
            "clean_document",
            chemdraw.clean_document,
            args=(document_token,),
        )

    @server.tool(name="chemdraw_clean_selection", description="对受管 ChemDraw 文档当前选区执行 clean（仅验证了全选场景，结果附带警告）。")
    def chemdraw_clean_selection(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_clean_selection",
            "clean_selection",
            chemdraw.clean_selection,
            args=(document_token,),
        )

    @server.tool(name="chemdraw_save_document", description="将受管 ChemDraw 文档导出到 workspace/intermediate 或 workspace/output 中的指定格式文件。")
    def chemdraw_save_document(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
        output_path: Annotated[str, Field(description="输出文件路径，扩展名需与 format 一致，必须位于 intermediate 或 output")],
        format: Annotated[str, Field(description="导出格式：cdxml、mol、sdf 或 pdf")],
        overwrite: Annotated[bool, Field(description="是否允许覆盖已存在的输出文件；不能覆盖 input 或源文件")] = False,
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_save_document",
            "save_document",
            chemdraw.save_document,
            args=(document_token, output_path, format),
            kwargs={"overwrite": overwrite},
        )

    @server.tool(name="chemdraw_close_document", description="关闭受管 ChemDraw 文档（显式不保存策略）；若需要人工交互则返回 USER_INTERACTION_REQUIRED。")
    def chemdraw_close_document(
        document_token: Annotated[str, Field(description="chemdraw_open_document 返回的 document_token")],
    ) -> dict[str, Any]:
        return invoke(
            "chemdraw_close_document",
            "close_document",
            chemdraw.close_document,
            args=(document_token,),
        )

    # ------------------------------------------------------------------
    # RDKit Tools
    # ------------------------------------------------------------------

    @server.tool(name="rdkit_parse_smiles", description="解析 SMILES 并返回规范化 SMILES、分子式、分子量、精确质量、原子数与键数。")
    def rdkit_parse_smiles(
        smiles: Annotated[str, Field(description="待解析的 SMILES 字符串")],
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_parse_smiles",
            "parse_smiles",
            rdkit.parse_smiles,
            args=(smiles,),
        )

    @server.tool(name="rdkit_read_molecule", description="读取 workspace 内的 MOL 或 SDF 文件的一条或全部记录并返回分子信息。")
    def rdkit_read_molecule(
        input_path: Annotated[str, Field(description="workspace 内的 .mol 或 .sdf 文件路径")],
        record_index: Annotated[int, Field(description="读取的记录序号（从 0 开始），all_records=true 时忽略")] = 0,
        all_records: Annotated[bool, Field(description="是否返回 SDF 中全部记录")] = False,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_read_molecule",
            "read_molecule",
            rdkit.read_molecule,
            args=(input_path,),
            kwargs={"record_index": record_index, "all_records": all_records},
        )

    @server.tool(name="rdkit_get_molecule_info", description="根据 SMILES 或 workspace 内分子文件获取规范化 SMILES 与基础分子信息。")
    def rdkit_get_molecule_info(
        smiles: Annotated[str | None, Field(description="SMILES 字符串，与 input_path 二选一")] = None,
        input_path: Annotated[str | None, Field(description="workspace 内的 .mol 或 .sdf 文件路径，与 smiles 二选一")] = None,
        record_index: Annotated[int, Field(description="文件记录序号（从 0 开始）")] = 0,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_get_molecule_info",
            "get_molecule_info",
            rdkit.get_molecule_info,
            kwargs={
                "smiles": smiles,
                "input_path": input_path,
                "record_index": record_index,
            },
        )

    @server.tool(name="rdkit_convert_molecule", description="将 SMILES 或分子文件转换为规范化 SMILES，并可选导出为 workspace 内的 MOL/SDF 文件。")
    def rdkit_convert_molecule(
        input_path: Annotated[str | None, Field(description="workspace 内的 .mol 或 .sdf 文件路径，与 smiles 二选一")] = None,
        smiles: Annotated[str | None, Field(description="SMILES 字符串，与 input_path 二选一")] = None,
        output_path: Annotated[str | None, Field(description="可选：导出文件路径（.mol 或 .sdf）")] = None,
        output_format: Annotated[str | None, Field(description="可选：导出格式 mol 或 sdf；省略时按扩展名推断")] = None,
        record_index: Annotated[int, Field(description="输入文件记录序号（从 0 开始）")] = 0,
        overwrite: Annotated[bool, Field(description="是否允许覆盖已有输出文件")] = False,
        molecule_id: Annotated[str | None, Field(description="可选：写入输出的分子标识")] = None,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_convert_molecule",
            "convert_molecule",
            rdkit.convert_molecule,
            kwargs={
                "input_path": input_path,
                "smiles": smiles,
                "output_path": output_path,
                "output_format": output_format,
                "record_index": record_index,
                "overwrite": overwrite,
                "molecule_id": molecule_id,
            },
        )

    @server.tool(name="rdkit_generate_3d_conformer", description="按需加氢并使用 ETKDGv3 生成三维构象，支持随机种子复现；可选导出 3D MOL/SDF 文件。")
    def rdkit_generate_3d_conformer(
        smiles: Annotated[str | None, Field(description="SMILES 字符串，与 input_path 二选一")] = None,
        input_path: Annotated[str | None, Field(description="workspace 内的 .mol 或 .sdf 文件路径，与 smiles 二选一")] = None,
        seed: Annotated[int, Field(description="ETKDG 随机种子，用于可复现生成")] = 42,
        output_path: Annotated[str | None, Field(description="可选：三维构象输出文件路径（.mol 或 .sdf）")] = None,
        output_format: Annotated[str | None, Field(description="可选：输出格式 mol 或 sdf；省略时按扩展名推断")] = None,
        record_index: Annotated[int, Field(description="输入文件记录序号（从 0 开始）")] = 0,
        overwrite: Annotated[bool, Field(description="是否允许覆盖已有输出文件")] = False,
        molecule_id: Annotated[str | None, Field(description="可选：写入输出的分子标识")] = None,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_generate_3d_conformer",
            "generate_3d_conformer",
            rdkit.generate_3d_conformer,
            kwargs={
                "smiles": smiles,
                "input_path": input_path,
                "seed": seed,
                "output_path": output_path,
                "output_format": output_format,
                "record_index": record_index,
                "overwrite": overwrite,
                "molecule_id": molecule_id,
            },
        )

    @server.tool(name="rdkit_optimize_conformer", description="读取含三维构象的分子文件，检查 MMFF 支持情况并执行 MMFF94/MMFF94s 力场优化，可选导出优化后文件。")
    def rdkit_optimize_conformer(
        input_path: Annotated[str, Field(description="含三维构象的 .mol 或 .sdf 文件路径")],
        output_path: Annotated[str | None, Field(description="可选：优化结果输出文件路径")] = None,
        output_format: Annotated[str | None, Field(description="可选：输出格式 mol 或 sdf；省略时按扩展名推断")] = None,
        force_field: Annotated[str, Field(description="力场：MMFF94 或 MMFF94s")] = "MMFF94",
        max_iterations: Annotated[int, Field(description="最大优化迭代次数")] = 200,
        record_index: Annotated[int, Field(description="输入文件记录序号（从 0 开始）")] = 0,
        overwrite: Annotated[bool, Field(description="是否允许覆盖已有输出文件")] = False,
        molecule_id: Annotated[str | None, Field(description="可选：写入输出的分子标识")] = None,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_optimize_conformer",
            "optimize_conformer",
            rdkit.optimize_conformer,
            args=(input_path,),
            kwargs={
                "output_path": output_path,
                "output_format": output_format,
                "force_field": force_field,
                "max_iterations": max_iterations,
                "record_index": record_index,
                "overwrite": overwrite,
                "molecule_id": molecule_id,
            },
        )

    @server.tool(name="rdkit_export_molecule", description="将 SMILES 或分子文件导出为 workspace 内的 MOL/SDF 文件，并写入分子标识、SMILES、分子式及可选优化属性。")
    def rdkit_export_molecule(
        output_path: Annotated[str, Field(description="输出文件路径（.mol 或 .sdf），必须位于 intermediate 或 output")],
        smiles: Annotated[str | None, Field(description="SMILES 字符串，与 input_path 二选一")] = None,
        input_path: Annotated[str | None, Field(description="workspace 内的 .mol 或 .sdf 文件路径，与 smiles 二选一")] = None,
        record_index: Annotated[int, Field(description="输入文件记录序号（从 0 开始）")] = 0,
        output_format: Annotated[str | None, Field(description="可选：导出格式 mol 或 sdf；省略时按扩展名推断")] = None,
        overwrite: Annotated[bool, Field(description="是否允许覆盖已有输出文件")] = False,
        molecule_id: Annotated[str | None, Field(description="可选：输出分子标识")] = None,
        force_field: Annotated[str | None, Field(description="可选：记录到 SDF 的力场名称")] = None,
        optimization_status: Annotated[str | None, Field(description="可选：记录到 SDF 的优化状态")] = None,
        energy: Annotated[float | None, Field(description="可选：记录到 SDF 的优化能量（kcal/mol）")] = None,
    ) -> dict[str, Any]:
        return invoke(
            "rdkit_export_molecule",
            "export_molecule",
            rdkit.export_molecule,
            args=(output_path,),
            kwargs={
                "smiles": smiles,
                "input_path": input_path,
                "record_index": record_index,
                "output_format": output_format,
                "overwrite": overwrite,
                "molecule_id": molecule_id,
                "force_field": force_field,
                "optimization_status": optimization_status,
                "energy": energy,
            },
        )

    return server


def main() -> None:
    """以 STDIO 传输启动 MCP Server。"""
    configure_logging()
    logger.info("Starting chemistry-harness MCP server over STDIO")
    server = create_server()
    try:
        server.run(transport="stdio")
    except KeyboardInterrupt:
        logger.info("MCP server stopped by keyboard interrupt")
    except Exception:  # noqa: BLE001
        logger.exception("MCP server terminated with an error")
        sys.exit(1)


if __name__ == "__main__":
    main()
