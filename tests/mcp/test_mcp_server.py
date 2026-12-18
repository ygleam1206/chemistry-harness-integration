"""MCP Server 真实 STDIO 协议测试。

通过官方 MCP 客户端以 STDIO 启动 `python3 -m mcp_server`，验证：
- initialize 握手与服务端信息；
- 工具列表包含全部 ChemDraw/RDKit 工具且输入 Schema 明确；
- 工具调用返回可序列化的 success/data/error/metadata；
- 工具失败路径返回结构化错误而不是协议异常。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

EXPECTED_TOOLS = {
    "chemdraw_check_availability",
    "chemdraw_open_document",
    "chemdraw_read_selection",
    "chemdraw_select_all",
    "chemdraw_clean_document",
    "chemdraw_clean_selection",
    "chemdraw_save_document",
    "chemdraw_close_document",
    "rdkit_parse_smiles",
    "rdkit_read_molecule",
    "rdkit_get_molecule_info",
    "rdkit_convert_molecule",
    "rdkit_generate_3d_conformer",
    "rdkit_optimize_conformer",
    "rdkit_export_molecule",
}


def _payload_from_result(result) -> dict:
    """从 CallToolResult 中提取工具返回字典（content 中的 JSON 文本）。"""
    content = result.content
    if content and getattr(content[0], "text", None):
        return json.loads(content[0].text)
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        if isinstance(structured, dict) and "success" in structured:
            return structured
        if isinstance(structured, dict) and "result" in structured:
            return structured["result"]
    raise AssertionError(f"无法从 MCP 返回中提取 JSON：{result}")


class MCPServerStdioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        self.params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_server"],
            cwd=str(PROJECT_ROOT),
            env=env,
        )

    async def test_initialize_list_tools_and_call_tools_over_stdio(self) -> None:
        async with stdio_client(self.params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                init = await asyncio.wait_for(session.initialize(), timeout=30)
                self.assertEqual(init.server_info.name, "chemistry-harness")
                self.assertEqual(init.server_info.version, "0.1.0")

                tools_result = await asyncio.wait_for(session.list_tools(), timeout=30)
                tools = {tool.name: tool for tool in tools_result.tools}
                self.assertEqual(set(tools.keys()), EXPECTED_TOOLS)
                self.assertEqual(len(tools), 15)

                # Schema 检查：关键参数明确。
                open_schema = tools["chemdraw_open_document"].input_schema
                self.assertIn("path", open_schema.get("properties", {}))
                self.assertIn("path", open_schema.get("required", []))

                parse_schema = tools["rdkit_parse_smiles"].input_schema
                self.assertIn("smiles", parse_schema.get("properties", {}))
                self.assertIn("smiles", parse_schema.get("required", []))

                save_schema = tools["chemdraw_save_document"].input_schema
                for key in ("document_token", "output_path", "format"):
                    self.assertIn(key, save_schema.get("properties", {}))

                opt_schema = tools["rdkit_optimize_conformer"].input_schema
                for key in ("input_path", "force_field", "max_iterations", "output_path"):
                    self.assertIn(key, opt_schema.get("properties", {}))

                # RDKit 解析成功路径
                parsed_result = await asyncio.wait_for(
                    session.call_tool("rdkit_parse_smiles", {"smiles": "OCC"}),
                    timeout=30,
                )
                self.assertFalse(parsed_result.is_error)
                parsed = _payload_from_result(parsed_result)
                self.assertTrue(parsed["success"])
                self.assertEqual(parsed["data"]["canonical_smiles"], "CCO")
                self.assertEqual(parsed["metadata"]["tool"], "rdkit_parse_smiles")
                self.assertIsNone(parsed["error"])

                # RDKit 解析失败路径：以正常 MCP 结果返回结构化错误。
                invalid_result = await asyncio.wait_for(
                    session.call_tool("rdkit_parse_smiles", {"smiles": "C1CC"}),
                    timeout=30,
                )
                self.assertFalse(invalid_result.is_error)
                invalid = _payload_from_result(invalid_result)
                self.assertFalse(invalid["success"])
                self.assertIsNone(invalid["data"])
                self.assertEqual(invalid["error"]["code"], "ADAPTER_ERROR")
                self.assertEqual(invalid["error"]["category"], "MoleculeParseError")

                # RDKit 文件不存在路径：统一错误返回。
                missing_result = await asyncio.wait_for(
                    session.call_tool(
                        "rdkit_read_molecule",
                        {"input_path": str(PROJECT_ROOT / "workspace" / "input" / "does_not_exist.sdf")},
                    ),
                    timeout=30,
                )
                self.assertFalse(missing_result.is_error)
                missing = _payload_from_result(missing_result)
                self.assertFalse(missing["success"])
                self.assertEqual(missing["error"]["code"], "FILE_OPERATION")
                self.assertEqual(missing["error"]["details"]["reason"], "not_found")

                # ChemDraw 可用性检查（真实调用；未安装/未运行也会返回 avail 状态结构）。
                chemdraw_result = await asyncio.wait_for(
                    session.call_tool("chemdraw_check_availability", {}),
                    timeout=60,
                )
                self.assertFalse(chemdraw_result.is_error)
                chemdraw = _payload_from_result(chemdraw_result)
                self.assertTrue(chemdraw["success"])
                self.assertIn("available", chemdraw["data"])
                self.assertEqual(chemdraw["metadata"]["tool"], "chemdraw_check_availability")
                print(
                    "\n[MCP] chemdraw_check_availability:",
                    {k: chemdraw["data"].get(k) for k in ("available", "installed", "running", "version", "reason")},
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
