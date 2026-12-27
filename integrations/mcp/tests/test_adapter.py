import asyncio
import copy
import json
from pathlib import Path
import subprocess
import pytest
import yaml
from assetpipe import api
from assetpipe.brief import make, load
from integrations.mcp.tools.adapter import Adapter
from integrations.mcp.server import create_server

ROOT = Path(__file__).resolve().parents[3]

@pytest.fixture
def adapter(tmp_path):
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples'), str(ROOT / 'tests/fixtures')], 'output_root': str(tmp_path / 'outputs')}))
    return Adapter(config)

def brief():
    return make(asset_id='test', output_class='NONPIXEL_IMAGE', prompt='fantasy scout')

def test_capabilities_delegate_to_core(adapter, monkeypatch):
    monkeypatch.setattr(api, 'capabilities', lambda root, run_roots: {'same_registry': str(root), 'runs': run_roots})
    assert adapter.capabilities() == {'same_registry': str(ROOT), 'runs': [adapter.output],
                                      'runtime': {'status': 'NOT_DEPLOYED', 'runtime_revision': None, 'disk_revision': None}}

def test_path_rejection_includes_traversal_and_file_references(adapter, tmp_path):
    outside = tmp_path / 'private.json'
    outside.write_text('{}')
    with pytest.raises(ValueError, match='outside'):
        adapter.source(str(outside))
    value = brief()
    value['source']['references'] = [str(outside)]
    with pytest.raises(ValueError, match='outside'):
        adapter.route(value)
    with pytest.raises(ValueError):
        adapter.inspect('../../private')
    with pytest.raises(ValueError):
        adapter.generate(brief_file=str(outside))

def test_schema_and_tool_exclusivity(adapter):
    with pytest.raises(ValueError):
        adapter.route({'asset_id': 'x'})
    with pytest.raises(ValueError):
        adapter.generate()
    with pytest.raises(ValueError):
        adapter.generate(brief=brief(), seed=-1)
    with pytest.raises(ValueError):
        adapter.generate(brief=brief(), seed=True)

def test_unknown_workflow_and_explicit_override(adapter):
    value = brief()
    value['workflow_preferences']['id'] = 'unknown'
    assert adapter.route(value)['status'] == 'BLOCKED'
    value['workflow_preferences']['id'] = 'anima_base'
    result = adapter.route(value)
    assert result['selected_workflow'] == 'anima_base'
    assert {'selected_pipeline', 'selected_workflow', 'reason', 'required_capabilities', 'missing_requirements', 'fallback_candidates'} <= result.keys()

def test_experimental_never_auto_selected(adapter):
    value = brief()
    assert adapter.route(value)['selected_workflow'] != 'tomohi_character'
    value['workflow_preferences']['id'] = 'tomohi_character'
    assert adapter.route(value)['status'] == 'BLOCKED'

def test_document_builder_does_not_invent_canon(adapter):
    result = adapter.build_brief(request_text='Create the protagonist', output_class='NONPIXEL_IMAGE', source_documents=['tests/fixtures/character_test.md'])
    assert result['brief']['identity']['canonical_traits'] == []
    assert result['brief']['source_notes'][0]['classification'] == 'UNSPECIFIED'
    assert adapter.route(result['brief'])['status'] == 'BLOCKED'

def test_optional_output_type_is_never_guessed(adapter):
    result = adapter.build_brief(request_text='Create a character', output_class=None)
    assert result['status'] == 'BLOCKED' and result['brief'] is None

def test_launch_uses_only_fixed_cli_and_manifest_model(adapter, monkeypatch):
    calls = []
    class Child:
        pid = 123
    def popen(args, **kwargs):
        calls.append((args, kwargs))
        return Child()
    monkeypatch.setattr(subprocess, 'Popen', popen)
    result = adapter.generate(brief=brief(), seed=5)
    assert len(result['run_id']) == 32
    assert calls[0][0][1:3] == ['-m', 'assetpipe']
    assert calls[0][1]['shell'] is False
    assert adapter.inspect(result['run_id'])['status'] == 'STARTING'


def test_failed_child_without_manifest_is_reported(adapter, monkeypatch):
    class Child:
        pid = 123
        def poll(self):
            return 1
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: Child())
    result = adapter.generate(brief=brief())
    inspected = adapter.inspect(result['run_id'])
    assert inspected['status'] == 'FAILED'
    assert 'exited with code 1' in inspected['error']
    receipt = adapter.output / 'default' / 'requests' / (result['run_id'] + '.json')
    stored = json.loads(receipt.read_text())
    assert stored['status'] == 'FAILED' and stored['exit_code'] == 1


def test_killed_child_with_running_manifest_is_reported_failed(adapter, monkeypatch):
    # manifest를 RUNNING으로 쓴 뒤 강제 종료된 생성 프로세스는 이후 조회에서도 FAILED로 보인다.
    class Child:
        pid = 123
        def poll(self):
            return -9
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: Child())
    result = adapter.generate(brief=brief())
    manifest = Path(result['manifest'])
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({'status': 'RUNNING', 'asset_id': 'test', 'output_class': 'NONPIXEL_IMAGE', 'outputs': []}))
    for _ in range(2):
        inspected = adapter.inspect(result['run_id'])
        assert inspected['status'] == 'FAILED' and 'code -9' in inspected['error']


def test_projects_partition_runs_requests_and_inspection(adapter, monkeypatch):
    class Child:
        pid = 123
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: Child())
    for project in ('game-a', 'game-b'):
        value = brief()
        value['project_id'] = project
        result = adapter.generate(brief=value)
        assert Path(result['manifest']).relative_to(adapter.output).parts == (project, 'runs', 'test', result['run_id'], 'run_manifest.json')
        receipt = adapter.output / project / 'requests' / (result['run_id'] + '.json')
        assert receipt.is_file()
        assert adapter.inspect(result['run_id'])['project_id'] == project
        assert json.loads(receipt.read_text())['project_id'] == project
    assert not (adapter.output / 'requests').exists()


@pytest.mark.parametrize('project', ['../escape', 'a/b', 'a\\b', 'C:escape', 'CON', 'NUL', 'game.', '', 'a' * 65])
def test_invalid_project_cannot_launch(adapter, monkeypatch, project):
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: pytest.fail('Invalid project must not launch'))
    value = brief()
    value['project_id'] = project
    with pytest.raises(ValueError):
        adapter.generate(brief=value)


def test_builder_records_explicit_project(adapter):
    result = adapter.build_brief(request_text='scout', output_class='NONPIXEL_IMAGE', project_id='game-a')
    assert result['brief']['project_id'] == 'game-a'

def test_read_only_inspection_preserves_review_state_and_blocks_output_escape(adapter):
    result = adapter.generate
    run_id = 'a' * 32
    manifest_path = adapter.output / 'runs/test' / run_id / 'run_manifest.json'
    manifest_path.parent.mkdir(parents=True)
    manifest_path.write_text(json.dumps({'status': 'EXPORT_READY_REVIEW_REQUIRED', 'asset_id': 'test', 'output_class': 'PIXEL_STATIC', 'outputs': [], 'qa_results': []}))
    receipt = adapter.output / 'requests' / f'{run_id}.json'
    receipt.parent.mkdir()
    receipt.write_text(json.dumps({'manifest': str(manifest_path)}))
    before = manifest_path.read_bytes()
    assert adapter.inspect(run_id)['status'] == 'REVIEW_REQUIRED'
    assert manifest_path.read_bytes() == before
    document = json.loads(before)
    document['outputs'] = [str(ROOT / 'README.md')]
    manifest_path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match='outside'):
        adapter.inspect(run_id)

def test_tool_set_and_strict_arguments(adapter):
    config = adapter.output.parent / 'adapter.yaml'
    server = create_server(config)
    tools = asyncio.run(server.list_tools())
    assert {tool.name for tool in tools} == {'asset_capabilities', 'asset_build_brief', 'asset_route', 'asset_generate', 'asset_reprocess', 'asset_inspect_run'}
    assert all(tool.inputSchema['additionalProperties'] is False for tool in tools)
    with pytest.raises(Exception):
        asyncio.run(server.call_tool('asset_generate', {'command': 'arbitrary shell'}))
    with pytest.raises(Exception):
        asyncio.run(server.call_tool('asset_inspect_run', {'run_id': 3}))

def test_synth_params_must_stay_inside_source_roots(adapter, tmp_path):
    # rfxgen .rfx도 다른 입력 파일처럼 허용 루트 밖이면 거부한다.
    outside = tmp_path / 'outside.rfx'
    outside.write_bytes(b'rFX ' + bytes(100))
    value = make(asset_id='ui_confirm', output_class='SFX', prompt='UI confirm blip')
    value['synth'] = {'engine': 'rfxgen', 'params_path': str(outside), 'params_sha256': '0' * 64}
    with pytest.raises(ValueError, match='outside'):
        adapter.secure_brief(value)


def test_stale_runtime_is_reported_on_every_run_response_and_never_blocks(adapter, tmp_path, monkeypatch):
    old, new = 'a' * 40, 'b' * 40
    assert adapter.runtime()['status'] == 'NOT_DEPLOYED'
    home = tmp_path / 'mcp_runtime'
    (home / old).mkdir(parents=True)
    pointer = home / 'revision.txt'
    pointer.write_text(old + '\n', encoding='utf-8')
    adapter.root = home / old
    monkeypatch.setattr(api, 'capabilities', lambda root, run_roots: {})
    current = adapter.capabilities()
    assert current == {'runtime': {'status': 'CURRENT', 'runtime_revision': old, 'disk_revision': old}}
    pointer.write_text(new + '\n', encoding='utf-8')  # a redeploy while this server keeps running
    stale = adapter.capabilities()
    assert stale['runtime'] == {'status': 'STALE', 'runtime_revision': old, 'disk_revision': new}
    assert [w['code'] for w in stale['warnings']] == ['STALE_MCP_RUNTIME']
    monkeypatch.setattr(adapter, 'inspect', lambda run_id: {'result_v1': {'execution': 'COMPLETED'}})
    assert adapter.inspect_wait('c' * 32)['warnings'] == stale['warnings']
    pointer.write_text('', encoding='utf-8')
    assert adapter.runtime()['status'] == 'UNKNOWN'


def test_reprocess_launches_a_new_run_from_a_finished_one(adapter, monkeypatch):
    from assetpipe.pipelines.nonpixel_image import reprocess
    run = 'd' * 32
    manifest = adapter.output / 'default/runs/test' / run / 'run_manifest.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{}', encoding='utf-8')
    receipt = adapter.output / 'default/requests' / f'{run}.json'
    receipt.parent.mkdir(parents=True)
    receipt.write_text(json.dumps({'run_id': run, 'manifest': str(manifest), 'status': 'STARTING'}), encoding='utf-8')
    asked, commands = [], []
    def plan(path, root, *, clean_enclosed_hair_gaps, resolver):
        asked.append((path, clean_enclosed_hair_gaps))
        return {'brief': brief(), 'parent': {'workflow': {'id': 'krea2_base'}}}
    monkeypatch.setattr(reprocess, 'plan', plan)
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **k: commands.append(command) or type('P', (), {'pid': 1})())
    result = adapter.reprocess(run, clean_enclosed_hair_gaps=True)
    assert result['status'] == 'RUNNING' and result['reprocess_of'] == run and result['run_id'] != run
    assert asked == [(manifest, True)]
    command = commands[0]
    assert command[command.index('reprocess'):] == ['reprocess', '--run', str(manifest), '--output',
                                                    str(Path(result['manifest']).parent), '--clean-enclosed-hair-gaps']
    with pytest.raises(ValueError, match='Unknown run_id'):
        adapter.reprocess('e' * 32)
    with pytest.raises(ValueError, match='boolean'):
        adapter.reprocess(run, clean_enclosed_hair_gaps='yes')

def test_reprocess_launches_a_run_from_an_image_made_elsewhere(tmp_path, monkeypatch):
    from PIL import Image
    from assetpipe.pipelines.nonpixel_image import reprocess
    sources = tmp_path / 'game'
    sources.mkdir()
    draft, outside = sources / 'draft.jpg', tmp_path / 'outside.jpg'
    for path in (draft, outside):
        Image.new('RGB', (16, 16), 'white').save(path)
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(sources)], 'output_root': str(tmp_path / 'outputs')}))
    adapter, commands = Adapter(config), []
    monkeypatch.setattr(reprocess, 'preflight', lambda value: None)
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **k: commands.append(command) or type('P', (), {'pid': 1})())
    ask = {'path': str(draft), 'asset_id': 'pilot', 'resolution': [256, 256], 'project_id': 'sky-game', 'max_file_kb': 512}
    result = adapter.reprocess(external_image=ask)
    assert (result['status'], result['project_id'], result['workflow_id']) == ('RUNNING', 'sky-game', 'external_image')
    import hashlib
    assert result['imported_sha256'] == hashlib.sha256(draft.read_bytes()).hexdigest()
    command = commands[0]
    assert command[command.index('reprocess'):] == [
        'reprocess', '--image', str(draft), '--output', str(Path(result['manifest']).parent), '--asset-id', 'pilot',
        '--project', 'sky-game', '--asset-type', 'character', '--size', '256', '256', '--max-file-kb', '512']
    for kwargs, message in [({}, 'exactly one'), ({'run_id': 'd' * 32, 'external_image': ask}, 'exactly one'),
                            ({'external_image': {'path': str(draft)}}, 'external_image takes'),
                            ({'external_image': {**ask, 'seed': 1}}, 'external_image takes'),
                            ({'external_image': {**ask, 'path': str(outside)}}, 'outside')]:
        with pytest.raises(ValueError, match=message):
            adapter.reprocess(**kwargs)
    assert len(commands) == 1

def test_registered_project_style_reaches_route_and_launch(adapter, monkeypatch, tmp_path):
    from PIL import Image
    from assetpipe import style_references
    inside = adapter.output / 'style.png'
    Image.new('RGB', (64, 64), (200, 60, 40)).save(inside)
    style_references.register(adapter.style_book, 'game', [inside], ROOT)
    value = {**brief(), 'project_id': 'game'}
    assert adapter.route(value)['project_style_reference']['status'] == 'APPLIED'
    commands = []
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **k: commands.append(command) or type('P', (), {'pid': 1})())
    launched = adapter.generate(brief=value)
    assert launched['workflow_id'] == 'krea2_style_reference'
    assert launched['project_style_reference']['images'][0]['path'] == str(inside)
    assert commands[0][commands[0].index('--style-references') + 1] == str(adapter.style_book)
    outside = tmp_path / 'outside.png'
    Image.new('RGB', (64, 64)).save(outside)
    style_references.register(adapter.style_book, 'game', [outside], ROOT)
    with pytest.raises(ValueError, match='outside'):
        adapter.route(value)


def test_server_guidance_reaches_hosts_and_its_command_works(adapter, tmp_path):
    import shlex
    from PIL import Image
    from assetpipe.cli import main
    from integrations.mcp.server import guidance
    text = create_server(tmp_path / 'adapter.yaml').instructions
    assert text == guidance(adapter) and len(text) < 2000
    for word in ('project_id', 'asset_route', 'style_notes', 'asset_type="background"', 'only the user adopts'):
        assert word in text
    image = adapter.output / 'style.png'
    Image.new('RGB', (64, 64), (200, 60, 40)).save(image)
    line = next(line for line in text.splitlines() if ' style-reference set ' in line)
    command = shlex.split(line.split(': ', 1)[1].split(' (also:')[0].replace('IMAGE', image.as_posix()).replace('PROJECT_ID', 'game'))
    assert main(command[command.index('--root'):]) == 0
    built = adapter.build_brief(request_text='fantasy scout', output_class='NONPIXEL_IMAGE', project_id='game')['brief']
    assert adapter.route(built)['project_style_reference']['status'] == 'APPLIED'


def test_background_brief_from_text_gets_its_notes_on_route_and_launch(adapter, monkeypatch):
    value = adapter.build_brief(request_text='An empty waiting room.', output_class='NONPIXEL_IMAGE', asset_type='background')['brief']
    assert value['asset_type'] == 'background'
    notes = adapter.route(value)['style_notes']
    assert 'LIGHT_SOURCE_MISSING' in [note['code'] for note in notes]
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **k: type('P', (), {'pid': 1})())
    assert adapter.generate(brief=value)['style_notes'] == notes
    with pytest.raises(ValueError, match='asset_type'):
        adapter.build_brief(request_text='x', output_class='NONPIXEL_IMAGE', asset_type=' ')
