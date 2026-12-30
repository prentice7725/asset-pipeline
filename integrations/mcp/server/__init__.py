"""Local stdio MCP server exposing the asset pipeline tools (tool set and schemas pinned by tests)."""
import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Annotated
from mcp.server.fastmcp import FastMCP
from pydantic import ConfigDict, Field
from typing_extensions import TypedDict
from mcp.types import ToolAnnotations
from ..tools.adapter import Adapter
from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

class RigModel(TypedDict, total=False):
    """One humanoid model to add a skeleton to: run_id or path, not both."""
    __pydantic_config__ = ConfigDict(extra='forbid')
    run_id: Annotated[str, Field(description='A finished MODEL_3D run; its ids are kept. Use this or path.')]
    path: Annotated[str, Field(description='A GLB without a skeleton, inside the allowed source folders. Use this or run_id.')]
    asset_id: Annotated[str, Field(description='Only with path. Default: the file name.')]
    project_id: Annotated[str, Field(description="Only with path. The project's own id. Default: default.")]
    seed: Annotated[int, Field(ge=0, description='Default 0. Another seed is a new run.')]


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
        problem = best_match(Draft202012Validator(tools[name].inputSchema).iter_errors(arguments))
        if problem is not None:
            # The library's own text repeats the whole schema; say which argument is wrong and why.
            where = '.'.join(map(str, problem.absolute_path))
            raise ValueError(f'{name}: {where + ": " if where else ""}{problem.message}')
        return await super().call_tool(name, arguments)

# Every connected host reads this, with or without the plugin's skill. Keep it under 2,000 characters.
GUIDANCE = '''Makes game asset candidates: images, pixel sprites, sprite animations, sound, music and 3D models.
Steps: asset_build_brief from the project's sources, asset_route, fix or accept what it reports, asset_generate, asset_inspect_run, then look at the result. Outputs are candidates; only the user adopts or rejects them.

project_id: always set the project's own id. If the user registered a style image for it, text briefs are drawn in that style automatically. project_style_reference says APPLIED or NOT_APPLIED (naming a workflow or style skips it); tell the user.
Register a style image only when the user picks one: {command} style-reference set IMAGE --project PROJECT_ID --asset-type character --book {book} (also: list, clear).

style_notes are advice on gaps in the art direction. Fill them before generating unless intended. For every image name the medium, the shading method, where detail gathers and what stays simple; avoid gloss words such as cinematic, vibrant or masterpiece.

Backgrounds: pass asset_type="background" (the default is character). Do not list props. Name the hour, one main light and where it lands, the viewpoint, what is near, in the middle and far, a few objects that identify the place, and clear floor if a character stands there.'''


def guidance(adapter):
    def shell(path):
        # Forward slashes without quotes run in both PowerShell and bash.
        text = Path(path).as_posix()
        return f'"{text}"' if ' ' in text else text
    return GUIDANCE.format(command=f'{shell(sys.executable)} -m assetpipe --root {shell(adapter.root)}', book=shell(adapter.style_book))


def create_server(config):
    adapter = Adapter(config)
    server = StrictMCP('Asset Pipeline', instructions=guidance(adapter), log_level='WARNING')
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=read)
    async def asset_capabilities() -> dict:
        """Return registry-backed capabilities and actual local provider readiness."""
        return await asyncio.to_thread(adapter.capabilities)

    @server.tool(annotations=read)
    def asset_build_brief(request_text: str, requested_output_type: str | None = None, asset_id: str = 'asset', source_document_paths: list[str] | None = None, reference_image: str | None = None, prepared_brief: dict | None = None, workflow_id: str | None = None, project_id: str | None = None, duration_seconds: float | None = None, model_3d: dict | None = None, asset_type: str | None = None, motion: dict | None = None) -> dict:
        """Validate a brief; project canon must come from explicit source extraction, never inference.

        Set project_id to the project's own id. Set asset_type to "background" for places without a subject; it
        defaults to "character".
        MODEL_3D: reference_image is the front view; model_3d takes left_image, back_image, right_image (left is
        the character's own left side), target_triangles, texture_size, max_silhouette_difference_percent, texture_focus
        and view_projection (default true: the input views are painted onto the texture). If the character will be animated,
        draw it in an A-pose without props first; asset_reprocess rig_model adds a skeleton to the finished model.
        NONPIXEL_ANIMATION: reference_image is one full-body character on a transparent or plain background; motion takes
        action (idle, walk, run, attack, hit, downed) and optionally cell_size (192), pivot, subject_height, frame_count,
        fps and note (one movement detail). Pass workflow_id nonpixel_motion_h3 and set workflow_preferences.allow_experimental
        in the returned brief. asset_route lists background enclosed by the figure; put its seed_xy in motion.holes to clear it.
        source_video with frames cuts an earlier run's video again without generating."""
        return adapter.build_brief(request_text=request_text, output_class=requested_output_type, asset_id=asset_id, source_documents=source_document_paths or [], reference_image=reference_image, prepared_brief=prepared_brief, workflow_id=workflow_id, project_id=project_id, duration_seconds=duration_seconds, model_3d=model_3d, asset_type=asset_type, motion=motion)

    @server.tool(annotations=read)
    def asset_route(brief: dict) -> dict:
        """Route without generation and report missing production requirements.

        Call it before asset_generate. style_notes list gaps in an image brief's art direction (advice, never a block);
        project_style_reference says whether the project's registered style image is used."""
        return adapter.route(brief)

    @server.tool(annotations=write)
    def asset_generate(brief: dict | None = None, brief_file: str | None = None, seed: int | None = None) -> dict:
        """Launch the existing assetpipe CLI; return run ID immediately and inspect its manifest later.

        Returns the same style_notes and project_style_reference as asset_route; the run has already started then."""
        return adapter.generate(brief=brief, brief_file=brief_file, seed=seed)

    @server.tool(annotations=write)
    def asset_reprocess(run_id: str | None = None, clean_enclosed_hair_gaps: bool = False, external_image: dict | None = None, rig_model: RigModel | None = None) -> dict:
        """Remove only the background of an image, cut a loop out of finished music, or add a skeleton to a finished 3D model, as a new run with recorded hashes. Free and local.

        Give exactly one of run_id, external_image or rig_model. run_id: a finished NONPIXEL_IMAGE run; its kept source image is
        converted with the current matting model and settings and the earlier run is not changed. Or a finished BGM run whose
        end does not run into its start (also one that FAILED only for that): cuts a seamless loop out of the same track, which
        gets shorter. Do not generate music again for the seam. seam_preview.wav is the join; let the user listen.
        external_image: an opaque PNG, JPEG or WebP made outside this pipeline, on a plain white or light neutral backdrop:
        path (inside the allowed source folders), asset_id, resolution [width, height], and optionally project_id,
        asset_type ("character") and max_file_kb. The result is a transparent PNG of that size, scaled without cropping.
        rig_model (EXPERIMENTAL, only when the user asks for a skeleton): {"run_id": "<finished MODEL_3D run>"} or
        {"path": "C:/game/hero.glb"}. Writes a new GLB with Mixamo bone names and no animation in about 20 seconds; the model is
        not changed. asset_capabilities model_3d_rig says whether it is ready and what is missing. It works for a humanoid made
        from A-pose views (front, left and back) without props touching the body; a fused bag or weapon stretches with the arm.
        Look at review_sheet.png: the checks can miss a skeleton that reads wings or guns as arms.
        Returns a new run_id for asset_inspect_run. clean_enclosed_hair_gaps also removes
        backdrop enclosed between hair strands near the outline; check the listed regions by eye."""
        return adapter.reprocess(run_id, clean_enclosed_hair_gaps, external_image, rig_model)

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
    # numpy must be loaded before the server reads stdin: on Windows its first import hangs while that read
    # is pending, and asset_route then never answers for NONPIXEL_ANIMATION.
    import assetpipe.nonpixel_motion.frames  # noqa: F401
    import assetpipe.pixel.transparent  # noqa: F401
    create_server(args.config).run(transport='stdio')
