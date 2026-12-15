"""H1: the tool set and input schemas match the recorded baseline, checked over a real stdio round trip.

Changing a tool or schema is allowed (AGENTS.md, 2026-12-15) but must update fixtures/tool_schemas.json."""
import asyncio
import json
from importlib.metadata import version
from pathlib import Path
import sys

import pytest
import yaml
from PIL import Image

from integrations.mcp.server import create_server

ROOT = Path(__file__).resolve().parents[3]
BASELINE = json.loads((Path(__file__).parent / 'fixtures/tool_schemas.json').read_text(encoding='utf-8'))
RUN = 'd' * 32


@pytest.fixture
def config(tmp_path):
    path = tmp_path / 'adapter.yaml'
    path.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')],
                                    'output_root': str(tmp_path / 'out put')}), encoding='utf-8')
    return path


def test_tool_names_and_input_schemas_match_the_baseline(config):
    tools = {tool.name: tool.inputSchema for tool in asyncio.run(create_server(config).list_tools())}
    assert sorted(tools) == sorted(BASELINE['tools'])
    for name, schema in tools.items():
        old = BASELINE['tools'][name]
        assert schema['additionalProperties'] is False
        assert sorted(schema.get('properties', {})) == sorted(old.get('properties', {})), name
        assert sorted(schema.get('required', [])) == sorted(old.get('required', [])), name
    assert not any('idempotency' in json.dumps(schema) or 'result_v1' in json.dumps(schema) for schema in tools.values())
    if (version('mcp'), version('pydantic')) != (BASELINE['mcp'], BASELINE['pydantic']):
        pytest.skip(f"Byte-level schema comparison needs mcp {BASELINE['mcp']} and pydantic {BASELINE['pydantic']}; "
                    'names, fields and required keys were compared')
    assert json.dumps(tools, sort_keys=True) == json.dumps(BASELINE['tools'], sort_keys=True)


def plant(output):
    run = output / 'game/runs/test' / RUN
    run.mkdir(parents=True)
    image = run / 'image.png'
    Image.new('RGBA', (8, 8), (200, 30, 30, 255)).save(image)
    import hashlib
    manifest = {'schema_version': 1, 'asset_id': 'test', 'project_id': 'game', 'output_class': 'NONPIXEL_IMAGE',
                'status': 'CANDIDATE_READY_REVIEW_REQUIRED', 'outputs': [str(image)], 'generation': {},
                'timestamps': {'started': 'a', 'finished': 'b'}, 'game_ready': False,
                'qa_results': [{'step': 'basic_image_qa', 'status': 'PASS', 'path': str(image),
                                'sha256': hashlib.sha256(image.read_bytes()).hexdigest(), 'reasons': []}]}
    (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    requests = output / 'game/requests'
    requests.mkdir(parents=True)
    (requests / f'{RUN}.json').write_text(json.dumps({'run_id': RUN, 'project_id': 'game', 'status': 'STARTING',
                                                     'manifest': str(run / 'run_manifest.json')}), encoding='utf-8')
    return image


def test_stdio_round_trip_keeps_text_and_structured_content_equal(config):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    output = Path(yaml.safe_load(config.read_text(encoding='utf-8'))['output_root'])
    output.mkdir(parents=True)
    image = plant(output)

    async def session():
        parameters = StdioServerParameters(command=sys.executable, cwd=str(ROOT),
                                           args=['-m', 'integrations.mcp.server', '--config', str(config)])
        async with stdio_client(parameters) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                listed = await client.list_tools()
                good = await client.call_tool('asset_inspect_run', {'run_id': RUN})
                missing = await client.call_tool('asset_inspect_run', {'run_id': 'e' * 32})
                extra = await client.call_tool('asset_inspect_run', {'run_id': RUN, 'idempotency_key': 'x'})
                return listed, good, missing, extra
    listed, good, missing, extra = asyncio.run(asyncio.wait_for(session(), 90))
    assert sorted(tool.name for tool in listed.tools) == sorted(BASELINE['tools'])
    assert {tool.name: sorted(tool.inputSchema.get('properties', {})) for tool in listed.tools} == {
        name: sorted(schema.get('properties', {})) for name, schema in BASELINE['tools'].items()}
    assert good.isError is False
    text = json.loads(good.content[0].text)
    if good.structuredContent is not None:
        assert good.structuredContent in (text, {'result': text})
    assert (text['status'], text['engine_status'], text['outputs'], text['run_id']) == (
        'REVIEW_REQUIRED', 'CANDIDATE_READY_REVIEW_REQUIRED', [str(image)], RUN)
    assert (text['result_v1']['execution'], text['result_v1']['review']) == ('COMPLETED', 'HUMAN_REQUIRED')
    # A wrong request is a protocol error, not a run state; an unknown argument is refused, not ignored.
    assert missing.isError is True and extra.isError is True
