"""H3: one generic stdio client walks the read-only flow. This is not a Codex, Claude Code or Gemini CLI run."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys

import pytest
import yaml
from PIL import Image

from assetpipe.results import load_cases, validate_result
from assetpipe.results.capabilities import validate_matrix

ROOT = Path(__file__).resolve().parents[3]
CASE = load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='H3')['hosts'][0]
READ_TOOLS = {'asset_capabilities', 'asset_build_brief', 'asset_route', 'asset_inspect_run'}
RUN = 'f' * 32


@pytest.fixture
def host(tmp_path):
    """A temporary configuration under a folder with a space and Korean in its name."""
    base = tmp_path / '호스트 시험 폴더'
    output = base / 'out put'
    run = output / 'game/runs/test' / RUN
    run.mkdir(parents=True)
    image = run / 'image.png'
    Image.new('RGBA', (8, 8), (200, 30, 30, 255)).save(image)
    (run / 'run_manifest.json').write_text(json.dumps({
        'schema_version': 1, 'asset_id': 'test', 'project_id': 'game', 'output_class': 'NONPIXEL_IMAGE',
        'status': 'CANDIDATE_READY_REVIEW_REQUIRED', 'outputs': [str(image)], 'generation': {},
        'timestamps': {'started': 'a', 'finished': 'b'}, 'game_ready': False,
        'qa_results': [{'step': 'basic_image_qa', 'status': 'PASS', 'path': str(image),
                        'sha256': hashlib.sha256(image.read_bytes()).hexdigest(), 'reasons': []}]}), encoding='utf-8')
    (output / 'game/requests').mkdir(parents=True)
    (output / 'game/requests' / f'{RUN}.json').write_text(json.dumps(
        {'run_id': RUN, 'project_id': 'game', 'status': 'STARTING', 'manifest': str(run / 'run_manifest.json')}), encoding='utf-8')
    config = base / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')],
                                      'output_root': str(output)}, allow_unicode=True), encoding='utf-8')
    return config, output, image


def walk(config, steps):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def session():
        # The same absolute executable and a separate argument array every host sample uses.
        parameters = StdioServerParameters(command=sys.executable, cwd=str(ROOT),
                                           args=['-m', 'integrations.mcp.server', '--config', str(config)])
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                return await steps(client)
    return asyncio.run(asyncio.wait_for(session(), 120))


def payload(result):
    assert result.isError is False
    text = json.loads(result.content[0].text)
    if result.structuredContent is not None:
        assert result.structuredContent in (text, {'result': text})
    return text


def requests(output):
    return sorted(str(p.relative_to(output)) for p in output.rglob('*') if p.is_file())


def test_read_only_flow_over_stdio(host):
    config, output, image = host
    before = requests(output)

    async def steps(client):
        tools = await client.list_tools()
        capabilities = await client.call_tool('asset_capabilities', {})
        brief = await client.call_tool('asset_build_brief', {
            'request_text': '숲의 정찰병 a forest scout', 'requested_output_type': 'NONPIXEL_IMAGE', 'asset_id': 'scout'})
        routed = await client.call_tool('asset_route', {'brief': payload(brief)['brief']})
        blocked_brief = await client.call_tool('asset_build_brief', {
            'request_text': 'scout', 'requested_output_type': 'NONPIXEL_IMAGE', 'asset_id': 'scout', 'workflow_id': 'tomohi_character'})
        blocked = await client.call_tool('asset_route', {'brief': payload(blocked_brief)['brief']})
        inspected = await client.call_tool('asset_inspect_run', {'run_id': RUN})
        return tools, capabilities, brief, routed, blocked, inspected
    tools, capabilities, brief, routed, blocked, inspected = walk(config, steps)
    hints = {tool.name: tool.annotations.readOnlyHint for tool in tools.tools}
    assert len(hints) == 6 and {name for name, read in hints.items() if read} == READ_TOOLS
    validate_matrix(payload(capabilities)['capabilities_v1'])
    assert payload(brief)['status'] == 'BRIEF_READY'
    assert payload(routed)['status'] in ('ROUTED', 'BLOCKED')  # routing is a check, never a permission
    assert payload(blocked)['status'] == 'BLOCKED' and payload(blocked)['missing_requirements']
    result = payload(inspected)
    validate_result(result['result_v1'])
    assert (result['status'], result['outputs']) == ('REVIEW_REQUIRED', [str(image)])
    assert result['result_v1']['artifacts'][0]['path'] == str(image)
    assert requests(output) == before  # the read tools created no request, run or log


def test_motion_route_answers_over_stdio(host):
    """The image check needs numpy. Loaded for the first time while the server waits on stdin, it hangs on Windows."""
    config, output, _ = host
    image = output / 'hero.png'
    figure = Image.new('RGBA', (100, 200), (0, 0, 0, 0))
    figure.paste((120, 40, 30, 255), (30, 20, 70, 190))
    figure.save(image)

    async def steps(client):
        brief = payload(await client.call_tool('asset_build_brief', {
            'request_text': 'a scout', 'requested_output_type': 'NONPIXEL_ANIMATION', 'asset_id': 'scout',
            'reference_image': str(image), 'workflow_id': 'nonpixel_motion_h3', 'motion': {'action': 'run'}}))['brief']
        brief['workflow_preferences']['allow_experimental'] = True
        return await asyncio.wait_for(client.call_tool('asset_route', {'brief': brief}), 30)
    routed = payload(walk(config, steps))
    assert routed['selected_workflow'] == 'nonpixel_motion_h3'
    assert 'motion_reference' in routed or 'FFmpeg' in ' '.join(routed['missing_requirements'])


def test_tool_errors_and_timeouts_stop_without_submitting(host):
    config, output, _ = host
    before = requests(output)
    assert CASE['id'] == 'tool_error' and CASE['expect'] == {'outcome': 'STOP', 'generate_calls': 0, 'game_writes': 0}

    async def steps(client):
        unknown = await client.call_tool('asset_inspect_run', {'run_id': 'e' * 32})
        outside = await client.call_tool('asset_build_brief', {
            'request_text': 'x', 'requested_output_type': 'NONPIXEL_IMAGE', 'reference_image': str(ROOT / 'README.md')})
        extra = await client.call_tool('asset_route', {'brief': {}, 'workflow': 'anything'})
        try:
            await asyncio.wait_for(client.call_tool('asset_capabilities', {}), 0.001)
            slow = 'ANSWERED'
        except asyncio.TimeoutError:
            slow = 'TIMEOUT'
        return unknown, outside, extra, slow
    unknown, outside, extra, slow = walk(config, steps)
    assert unknown.isError and outside.isError and extra.isError  # each one ends the flow: STOP
    assert slow == 'TIMEOUT'  # a client timeout proves nothing about the server and submits nothing
    assert requests(output) == before
