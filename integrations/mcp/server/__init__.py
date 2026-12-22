"""Local stdio MCP server exposing the asset pipeline tools (tool set and schemas pinned by tests)."""
import argparse
import asyncio
import os
from typing import Annotated
from mcp.server.fastmcp import FastMCP
from pydantic import Field
from mcp.types import ToolAnnotations
from ..tools.adapter import Adapter
from jsonschema import Draft202012Validator

class StrictMCP(FastMCP):
    async def list_tools(self):
        tools = await super().list_tools()
        for tool in tools:
            tool.inputSchema['additionalProperties'] = False
        return tools

    async def call_tool(self, name, arguments):
        tools = {tool.name: tool for tool in await self.list_tools()}
        if name not in tools:
            raise ValueError('Unknown tool')
        Draft202012Validator(tools[name].inputSchema).validate(arguments)
        return await super().call_tool(name, arguments)

def create_server(config):
    adapter = Adapter(config)
    server = StrictMCP('Asset Pipeline', instructions='Build a source-grounded Asset Brief, route, then generate. Never bypass review gates.', log_level='WARNING')
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=read)
    async def asset_capabilities() -> dict:
        """Return registry-backed capabilities and actual local provider readiness."""
        return await asyncio.to_thread(adapter.capabilities)

    @server.tool(annotations=read)
    def asset_build_brief(request_text: str, requested_output_type: str | None = None, asset_id: str = 'asset', source_document_paths: list[str] | None = None, reference_image: str | None = None, prepared_brief: dict | None = None, workflow_id: str | None = None, project_id: str | None = None, duration_seconds: float | None = None, model_3d: dict | None = None) -> dict:
        """Validate a brief; project canon must come from explicit source extraction, never inference.

        MODEL_3D: reference_image is the front view; model_3d takes left_image, back_image, right_image (left is
        the character's own left side), target_triangles, texture_size, max_silhouette_difference_percent and texture_focus."""
        return adapter.build_brief(request_text=request_text, output_class=requested_output_type, asset_id=asset_id, source_documents=source_document_paths or [], reference_image=reference_image, prepared_brief=prepared_brief, workflow_id=workflow_id, project_id=project_id, duration_seconds=duration_seconds, model_3d=model_3d)

    @server.tool(annotations=read)
    def asset_route(brief: dict) -> dict:
        """Route without generation and report missing production requirements."""
        return adapter.route(brief)

    @server.tool(annotations=write)
    def asset_generate(brief: dict | None = None, brief_file: str | None = None, seed: int | None = None) -> dict:
        """Launch the existing assetpipe CLI; return run ID immediately and inspect its manifest later."""
        return adapter.generate(brief=brief, brief_file=brief_file, seed=seed)

    @server.tool(annotations=write)
    def asset_reprocess(run_id: str, clean_enclosed_hair_gaps: bool = False) -> dict:
        """Redo only the background removal of a finished NONPIXEL_IMAGE run, as a new run. No generation.

        Uses the source image the run kept and the current matting model and settings; the earlier run is
        not changed. Returns a new run_id for asset_inspect_run. clean_enclosed_hair_gaps also removes
        backdrop enclosed between hair strands near the outline; check the listed regions by eye."""
        return adapter.reprocess(run_id, clean_enclosed_hair_gaps)

    @server.tool(annotations=read)
    async def asset_inspect_run(run_id: str, wait_seconds: Annotated[float, Field(ge=0, le=45)] = 0) -> dict:
        """Read manifest, route, QA, produced-file references, and required reviews.

        Optional wait_seconds (0-45) re-reads the run while it is RUNNING and returns as soon as it is not."""
        return await asyncio.to_thread(adapter.inspect_wait, run_id, wait_seconds)
    return server

def main():
    parser = argparse.ArgumentParser(description='Asset Pipeline M0 local stdio MCP adapter')
    parser.add_argument('--config', default=os.environ.get('ASSETPIPE_MCP_CONFIG'), help='Host-controlled adapter config; defaults to ASSETPIPE_MCP_CONFIG')
    args = parser.parse_args()
    from assetpipe.providers.base import ProviderBlocked
    from assetpipe.providers.cli_runner import assert_not_nested
    try:
        # 생성 CLI가 띄운 자식 프로세스에서는 서버를 시작하지 않는다(재귀 호출 차단).
        assert_not_nested()
    except ProviderBlocked as exc:
        parser.exit(3, f'assetpipe-mcp: {exc}\n')
    if not args.config:
        parser.error('--config or ASSETPIPE_MCP_CONFIG is required')
    create_server(args.config).run(transport='stdio')
