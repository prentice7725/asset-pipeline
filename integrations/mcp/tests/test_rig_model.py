"""asset_reprocess rig_model: starts model-3d-rig as a new run. ComfyUI, Blender and the child process are never started."""
import asyncio
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from assetpipe.pipelines.model_3d import rig as pipeline
from assetpipe.providers.base import ProviderUnavailable
from integrations.mcp.server import create_server
from integrations.mcp.tools.adapter import Adapter
from tests.unit.test_model_3d import ROOT
from tests.unit.test_model_3d_rig import cube, run, server  # noqa: F401  (fixtures)


@pytest.fixture
def adapter(tmp_path, monkeypatch, cube, server):  # noqa: F811
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(cube.parent)], 'output_root': str(tmp_path / 'outputs')}))
    made = Adapter(config)
    made.commands = []
    monkeypatch.setattr(subprocess, 'Popen', lambda command, **_: made.commands.append(command) or type('P', (), {'pid': 1})())
    return made


def finished(adapter, source, *, project='game', asset='poppy'):
    """A finished MODEL_3D run known to the adapter."""
    run_id = 'c' * 32
    folder = adapter.output / project / 'runs' / asset / run_id
    folder.parent.mkdir(parents=True)
    from assetpipe._ported.config import load_config
    manifest = pipeline.rig(source, folder, load_config(ROOT / 'config/pipeline.yaml'), seed=0, asset_id=asset, project_id=project)
    # A generation run also keeps the heavy model it was reduced from; that one must not be picked.
    receipt_path = folder / '020_model/model_receipt.json'
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    heavy = folder / '010_heavy.glb'
    heavy.write_bytes(source.read_bytes())
    receipt['artifacts'].insert(0, {**receipt['artifacts'][0], 'role': 'MODEL_SOURCE_GLB', 'path': str(heavy), 'sha256': pipeline.sha(heavy),
                                    'bytes': heavy.stat().st_size})
    receipt_path.write_text(json.dumps(receipt), encoding='utf-8')
    requests = adapter.output / project / 'requests'
    requests.mkdir(parents=True, exist_ok=True)
    (requests / f'{run_id}.json').write_text(json.dumps({'run_id': run_id, 'project_id': project, 'asset_id': asset, 'manifest': str(manifest)}))
    return run_id, manifest


def test_a_glb_file_starts_a_rig_run(adapter, cube):  # noqa: F811
    result = adapter.reprocess(rig_model={'path': str(cube), 'asset_id': 'poppy', 'seed': 4, 'project_id': 'game'})
    assert (result['status'], result['output_class'], result['workflow_id']) == ('RUNNING', 'MODEL_3D', pipeline.WORKFLOW)
    assert result['source_model_sha256'] == pipeline.sha(cube)
    command = adapter.commands[0]
    assert command[command.index('model-3d-rig'):] == ['model-3d-rig', '--model', str(cube), '--seed', '4', '--output',
                                                       str(Path(result['manifest']).parent), '--asset-id', 'poppy', '--project', 'game']


def test_only_the_path_is_required(adapter, cube):  # noqa: F811
    result = adapter.reprocess(rig_model={'path': str(cube)})
    assert (result['asset_id'], result['project_id'], result['seed']) == ('poppy', 'default', 0)


def test_inspecting_a_finished_run_says_what_comes_next(adapter, cube, server):  # noqa: F811
    server['poses'] = {**server['poses'], 'arms_up': {'stretched_percent': 4.67, 'max_ratio': 26.4}}
    run_id, manifest = finished(adapter, cube)
    rigged = adapter.inspect(run_id)
    assert 'review_sheet.png' in rigged['review_advice'] and 'optional_next_step' not in rigged
    assert 'stretched_percent' in rigged['qa'][0]['warnings'][0]
    generated = json.loads(manifest.read_text(encoding='utf-8'))
    del generated['operation']
    generated['workflow']['id'] = 'model_3d_pixal3d'
    manifest.write_text(json.dumps(generated), encoding='utf-8')
    step = adapter.inspect(run_id)['optional_next_step']
    assert (step['tool'], step['arguments']) == ('asset_reprocess', {'rig_model': {'run_id': run_id}})


def test_a_wrong_argument_is_named(adapter, tmp_path):
    server = create_server(tmp_path / 'adapter.yaml')
    for arguments, message in [({'rig_model': {'path': 'x.glb', 'seed': 'x'}}, "rig_model.seed: 'x' is not of type 'integer'"),
                               ({'rig_model': {'path': 'x.glb', 'sed': 1}}, "'sed' was unexpected"), ({'rigmodel': {}}, "'rigmodel' was unexpected")]:
        with pytest.raises(ValueError, match=re.escape(message)) as caught:
            asyncio.run(server.call_tool('asset_reprocess', arguments))
        assert len(str(caught.value)) < 200


def test_a_finished_run_gives_its_model_and_ids(adapter, cube, monkeypatch):  # noqa: F811
    run_id, manifest = finished(adapter, cube)
    with pytest.raises(ValueError, match='already has a skeleton'):
        adapter.reprocess(rig_model={'run_id': run_id, 'seed': 1})
    monkeypatch.setattr(pipeline, 'preflight', lambda *_: None)
    result = adapter.reprocess(rig_model={'run_id': run_id, 'seed': 1})
    assert (result['project_id'], result['asset_id'], result['rig_of']) == ('game', 'poppy', run_id)
    model = manifest.parent / '020_model/poppy_rigged.glb'
    assert adapter.commands[0][adapter.commands[0].index('--model') + 1] == str(model)
    model.write_bytes(model.read_bytes() + b'\0\0\0\0')
    with pytest.raises(ValueError, match='no finished, unchanged model'):
        adapter.reprocess(rig_model={'run_id': run_id, 'seed': 1})
    assert len(adapter.commands) == 1


def test_refusals_start_nothing(adapter, cube, server, tmp_path_factory):  # noqa: F811
    ask = {'path': str(cube), 'asset_id': 'poppy', 'seed': 0}
    outside = tmp_path_factory.mktemp('elsewhere') / 'x.glb'
    outside.write_bytes(cube.read_bytes())
    for kwargs, message in [({'rig_model': ask, 'run_id': 'd' * 32}, 'exactly one'),
                            ({'rig_model': ask, 'clean_enclosed_hair_gaps': True}, 'does not apply'),
                            ({'rig_model': {'seed': 0}}, 'exactly one of run_id'),
                            ({'rig_model': {**ask, 'run_id': 'd' * 32}}, 'exactly one of run_id'),
                            ({'rig_model': {'run_id': 'd' * 32, 'asset_id': 'a'}}, 'keeps the ids of that run'),
                            ({'rig_model': {**ask, 'sed': 1}}, 'does not take sed'),
                            ({'rig_model': {'run_id': 'd' * 32, 'seed': 0}}, 'Unknown run_id'),
                            ({'rig_model': {**ask, 'seed': True}}, 'seed must be'),
                            ({'rig_model': {**ask, 'asset_id': '../x'}}, 'not a usable id'),
                            ({'rig_model': {**ask, 'path': str(outside)}}, 'outside')]:
        with pytest.raises(ValueError, match=message):
            adapter.reprocess(**kwargs)
    server['nodes'].clear()
    with pytest.raises(ProviderUnavailable, match='COMFYUI_CUSTOM_NODE_MISSING'):
        adapter.reprocess(rig_model=ask)
    assert adapter.commands == [] and not list(adapter.output.glob('*/requests/*'))
