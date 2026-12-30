"""Offline model-3d-rig contract: a hand-made skinned cube; ComfyUI and Blender are never started."""
import json
import struct
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from assetpipe._ported.comfy_bridge.client import ComfyClient
from assetpipe._ported.comfy_bridge.runner import _prepare_upload_image, patch_workflow
from assetpipe._ported.comfy_bridge.workflow_loader import load_workflow
from assetpipe._ported.config import load_config
from assetpipe._ported.errors import ExternalServiceError
from assetpipe.cli import main
from assetpipe.model3d import blender, glb, rig_qa
from assetpipe.paths import RootResolver
from assetpipe.pipelines.model_3d import rig as pipeline
from assetpipe.providers.base import ProviderUnavailable
from assetpipe.results.readers import summarize
from tests.unit.test_model_3d import ROOT, write_glb

PLACES = {'Hips': (0, 5, 0), 'Spine': (0, 6, 0), 'Neck': (0, 8, 0), 'Head': (0, 9, 0),
          'LeftArm': (1, 7, 0), 'LeftForeArm': (2, 7, 0), 'LeftHand': (3, 7, 0), 'LeftUpLeg': (1, 4, 0), 'LeftLeg': (1, 2, 0), 'LeftFoot': (1, 0, 0),
          'RightArm': (-1, 7, 0), 'RightForeArm': (-2, 7, 0), 'RightHand': (-3, 7, 0), 'RightUpLeg': (-1, 4, 0), 'RightLeg': (-1, 2, 0), 'RightFoot': (-1, 0, 0)}
CALM = {pose: {'stretched_percent': 0.0, 'max_ratio': 1.0} for pose in blender.POSES}


def write_rigged(source, path, *, places=PLACES, weight=1.0, shift=0.0, move_vertex=False, texture=None):
    """The source with one bone per place; every vertex follows the first bone."""
    document, binary = glb._chunks(source)
    count = document['accessors'][0]['count']
    binary = bytearray(binary)
    if move_vertex:
        binary[:4] = struct.pack('<f', 0.5)
    if texture is not None:
        binary[document['bufferViews'][2]['byteOffset'] + 40] ^= texture
    inverse = np.tile(np.eye(4, dtype='<f4'), (len(places), 1, 1))
    inverse[:, :3, 3] = [[-(x + shift), -y, -z] for x, y, z in places.values()]
    weights = np.zeros((count, 4), '<f4')
    weights[:, 0] = weight
    for name, data, kind, component in (('JOINTS_0', np.zeros((count, 4), '<u2'), 'VEC4', 5123), ('WEIGHTS_0', weights, 'VEC4', 5126),
                                        (None, inverse.transpose(0, 2, 1).astype('<f4'), 'MAT4', 5126)):
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(binary), 'byteLength': data.nbytes})
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': component, 'type': kind, 'count': len(data)})
        if name:
            document['meshes'][0]['primitives'][0]['attributes'][name] = len(document['accessors']) - 1
        binary += data.tobytes()
    first = len(document['nodes'])
    document['nodes'] += [{'name': f'mixamorig:{name}', 'translation': [float(v) for v in place]} for name, place in places.items()]
    joints = list(range(first, len(document['nodes'])))
    document['scenes'][0]['nodes'] += joints
    document['skins'] = [{'joints': joints, 'inverseBindMatrices': len(document['accessors']) - 1}]
    document['nodes'][0]['skin'] = 0
    document['buffers'][0]['byteLength'] = len(binary)
    text = json.dumps(document).encode()
    text += b' ' * (-len(text) % 4)
    binary += b'\0' * (-len(binary) % 4)
    path.write_bytes(b'glTF' + struct.pack('<II', 2, 28 + len(text) + len(binary)) + struct.pack('<I4s', len(text), b'JSON') + text
                     + struct.pack('<I4s', len(binary), b'BIN\0') + bytes(binary))
    return path


@pytest.fixture
def cube(tmp_path):
    write_glb(tmp_path / 'poppy.glb')
    return tmp_path / 'poppy.glb'


def test_a_clean_rig_passes(cube, tmp_path):
    report = rig_qa.analyze(cube, write_rigged(cube, tmp_path / 'r.glb'), CALM)
    assert (report['status'], report['reasons'], report['warnings']) == ('PASS', [], [])
    assert set(report['bones']) == set(PLACES)


@pytest.mark.parametrize('change, check', [
    ({'move_vertex': True}, 'source_data_unchanged'), ({'texture': 1}, 'source_data_unchanged'),
    ({'weight': 0.5}, 'weight_sum'), ({'shift': 0.2}, 'rest_pose_shift'),
    ({'places': {k: v for k, v in PLACES.items() if k != 'LeftArm'}}, 'humanoid_bones')])
def test_a_damaged_rig_fails(cube, tmp_path, change, check):
    report = rig_qa.analyze(cube, write_rigged(cube, tmp_path / 'r.glb', **change), CALM)
    assert report['status'] == 'FAIL' and report['checks'][check]['status'] == 'FAIL'


def test_suspicious_rigs_only_warn(cube, tmp_path):
    crossed = {**PLACES, 'LeftArm': PLACES['RightArm'], 'RightArm': PLACES['LeftArm']}
    del crossed['Neck']
    report = rig_qa.analyze(cube, write_rigged(cube, tmp_path / 'r.glb', places=crossed),
                            {**CALM, 'arms_up': {'stretched_percent': 4.67, 'max_ratio': 26.4}})
    assert report['status'] == 'PASS'
    assert [line.split(':')[0] for line in report['warnings']] == ['bone_layout', 'optional_bones', 'stretched_percent']
    assert report['checks']['stretched_percent']['pose'] == 'arms_up'


def test_workflow_and_glb_upload(cube, tmp_path):
    workflow = load_workflow(pipeline.WORKFLOW, ROOT / 'config/workflows')
    graph = patch_workflow(workflow, prompt='', seed=7, input_image='up.glb', filename_prefix='x')
    assert (graph['2']['inputs']['model_file'], graph['3']['inputs']['seed'], graph['4']['inputs']['filename_prefix']) == ('up.glb', 7, 'x')
    assert graph['1']['inputs']['model_name'] == workflow.models['checkpoints']
    assert _prepare_upload_image(cube, tmp_path / 'up', 'source') == (cube, None)


@pytest.fixture
def server(monkeypatch, tmp_path):
    """A ComfyUI that has everything; tests remove parts of it."""
    state = {'nodes': set(pipeline.NODES), 'checkpoints': ['skintokens_bf16.safetensors'], 'rig': {}, 'runs': 0, 'poses': CALM}
    monkeypatch.setattr(ComfyClient, 'check_connection', lambda self: {'system': {}})
    monkeypatch.setattr(ComfyClient, '_json', lambda self, path, **_: {n: {} for n in state['nodes'] if path == f'/object_info/{n}'})
    monkeypatch.setattr(ComfyClient, 'list_models', lambda self, folder: state['checkpoints'])
    monkeypatch.setattr(blender, 'find_blender', lambda config: tmp_path / 'blender.exe')

    def generate(config, *, input_image, output_dir, **_):
        state['runs'] += 1
        output_dir.mkdir()
        return [write_rigged(input_image, output_dir / '001.glb', **state['rig'])]

    def pose(config, model, directory):
        pictures = {view: {name: directory / f'{view}_{name}.png' for name in blender.POSES} for view in blender.POSE_VIEWS}
        for path in (p for row in pictures.values() for p in row.values()):
            Image.new('RGBA', (32, 32)).save(path)
        return {'poses': state['poses'], 'missing_bones': []}, pictures
    monkeypatch.setattr(pipeline, 'run_workflow', generate)
    monkeypatch.setattr(blender, 'render_poses', pose)
    return state


def run(cube, tmp_path, **options):
    return pipeline.rig(cube, tmp_path / 'run', load_config(ROOT / 'config/pipeline.yaml'), **{'seed': 0, **options})


def test_a_run_records_hashes_and_is_a_candidate(server, cube, tmp_path):
    before = cube.read_bytes()
    path = run(cube, tmp_path)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    receipt = json.loads((path.parent / '020_model/model_receipt.json').read_text(encoding='utf-8'))
    assert manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and not manifest['game_ready']
    assert manifest['generation']['reference_inputs'][0]['sha256'] == pipeline.sha(cube) and cube.read_bytes() == before
    assert [row['role'] for row in receipt['artifacts']] == ['MODEL_GLB', 'MODEL_QA', 'REVIEW_SHEET']
    assert all(row['sha256'] == pipeline.sha(Path(row['path'])) for row in receipt['artifacts'])
    result = summarize(path, kind='MODEL_RUN', resolver=RootResolver([tmp_path]))
    assert (result['execution'], result['review']) == ('COMPLETED', 'CANDIDATE')
    assert result['artifacts'][0]['path'].endswith('poppy_rigged.glb')


def test_a_failed_check_fails_the_run_and_keeps_the_files(server, cube, tmp_path):
    server['rig'] = {'weight': 0.5}
    with pytest.raises(ValueError, match='MODEL_3D_RIG_QA_FAILED'):
        run(cube, tmp_path)
    assert json.loads((tmp_path / 'run/run_manifest.json').read_text(encoding='utf-8'))['status'] == 'FAILED'
    assert (tmp_path / 'run/020_model/review_sheet.png').is_file() and server['runs'] == 1


def test_refusals_leave_no_run_folder(server, cube, tmp_path, monkeypatch):
    rigged = write_rigged(cube, tmp_path / 'has_bones.glb')
    with pytest.raises(ValueError, match='already has a skeleton'):
        run(rigged, tmp_path)
    for options in ({'seed': -1}, {'asset_id': '../x'}, {'project_id': 'a b'}):
        with pytest.raises(ValueError, match='MODEL_3D_RIG'):
            run(cube, tmp_path, **options)
    server['checkpoints'] = []
    with pytest.raises(ProviderUnavailable, match='COMFYUI_MODEL_MISSING'):
        run(cube, tmp_path)
    server['nodes'].discard('SkinTokensGenerator')
    with pytest.raises(ProviderUnavailable, match='SkinTokensGenerator'):
        run(cube, tmp_path)

    def down(self):
        raise ExternalServiceError('refused')
    monkeypatch.setattr(ComfyClient, 'check_connection', down)
    with pytest.raises(ProviderUnavailable, match='COMFYUI_NOT_RUNNING.*Start ComfyUI'):
        run(cube, tmp_path)
    assert not (tmp_path / 'run').exists() and server['runs'] == 0


def test_readiness_names_what_is_missing(server):
    config = load_config(ROOT / 'config/pipeline.yaml')
    assert pipeline.readiness(config) == {'ready': True}
    server['checkpoints'] = []
    assert pipeline.readiness(config)['code'] == 'COMFYUI_MODEL_MISSING'
    server['nodes'].discard('SkinTokensModelLoader')
    state = pipeline.readiness(config)
    assert not state['ready'] and 'SkinTokensModelLoader' in state['reason']


def test_cli(server, cube, tmp_path, capsys):
    assert main(['--root', str(ROOT), 'model-3d-rig', '--model', str(cube), '--seed', '3', '--output', str(tmp_path / 'run')]) == 0
    assert capsys.readouterr().out.strip().endswith('run_manifest.json')
    assert main(['--root', str(ROOT), 'model-3d-rig', '--model', str(cube), '--seed', '3', '--output', str(tmp_path / 'run')]) == 1
