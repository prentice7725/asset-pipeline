"""Offline MODEL_3D contract: hand-made GLBs and pictures; ComfyUI and Blender are never started."""
import io
import json
import shutil
import struct
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from assetpipe import adoption, api
from assetpipe._ported.comfy_bridge.client import ComfyClient
from assetpipe._ported.comfy_bridge.runner import patch_workflow
from assetpipe._ported.comfy_bridge.workflow_loader import load_workflow
from assetpipe._ported.config import load_config
from assetpipe._ported.errors import ConfigurationError, ExternalServiceError
from assetpipe.brief import make, validate
from assetpipe.model3d import apply, blender, glb, projection, qa, settings, view_paths
from assetpipe.paths import RootResolver
from assetpipe.pipelines import create, model_3d
from assetpipe.providers.base import ProviderError
from assetpipe.registry import load_registry
from assetpipe.results.readers import summarize
from assetpipe.router import route
from tests.unit.test_bgm import check_graph_against_object_info

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = 'model_3d_pixal3d_multiview'
CUBE = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], '<f4')
FACES = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1],
                  [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4], [1, 5, 7], [1, 7, 3]], '<u2')


def write_glb(path, *, faces=FACES, corners=CUBE, texture=64, textures=1, embedded=True, node=None, extra=None):
    """A cube whose faces do not share vertices, as an exporter leaves it after splitting at UV seams."""
    points = corners[faces].reshape(-1, 3).astype('<f4')
    index = np.arange(len(points), dtype='<u2')
    stream = io.BytesIO()
    Image.new('RGB', (texture, texture), (200, 80, 20)).save(stream, 'PNG')
    parts = [points.tobytes(), index.tobytes() + b'\0' * (-index.nbytes % 4), stream.getvalue() + b'\0' * (-stream.tell() % 4)]
    parts += [value.astype('<f4').tobytes() for value in (extra or {}).values()]
    views, offset = [], 0
    for part in parts:
        views.append({'buffer': 0, 'byteOffset': offset, 'byteLength': len(part)})
        offset += len(part)
    image = {'bufferView': 2, 'mimeType': 'image/png'} if embedded else {'uri': 'color.png'}
    document = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0, **(node or {})}],
                'meshes': [{'primitives': [{'attributes': {'POSITION': 0}, 'indices': 1, 'material': 0}]}],
                'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}}], 'textures': [{'source': 0}], 'images': [image] * textures, 'bufferViews': views, 'buffers': [{'byteLength': offset}],
                'accessors': [{'bufferView': 0, 'componentType': 5126, 'type': 'VEC3', 'count': len(points)},
                              {'bufferView': 1, 'componentType': 5123, 'type': 'SCALAR', 'count': len(index)}]}
    for number, (name, value) in enumerate((extra or {}).items(), 3):
        document['meshes'][0]['primitives'][0]['attributes'][name] = len(document['accessors'])
        document['accessors'].append({'bufferView': number, 'componentType': 5126, 'type': f'VEC{value.shape[1]}', 'count': len(value)})
    text = json.dumps(document).encode()
    text += b' ' * (-len(text) % 4)
    binary = b''.join(parts)
    binary += b'\0' * (-len(binary) % 4)
    body = struct.pack('<I4s', len(text), b'JSON') + text + struct.pack('<I4s', len(binary), b'BIN\0') + binary
    path.write_bytes(b'glTF' + struct.pack('<II', 2, 12 + len(body)) + body)
    return path


COLORS = {'front': (220, 40, 40), 'left': (40, 220, 40), 'back': (40, 40, 220), 'right': (220, 220, 40), 'above': (200, 200, 200)}


def render(path, color, *, width=60, mode='RGBA'):
    image = Image.new(mode, (128, 128))
    ImageDraw.Draw(image).rectangle((64 - width // 2, 14, 63 + width // 2, 113), fill=color)
    image.save(path)
    return path


def renders(folder, key, *, width=60, colors=COLORS):
    return {view: render(folder / f'{key}_{view}.png', colors[view], width=width) for view in blender.VIEWS}


@pytest.fixture
def pictures(tmp_path):
    folder = tmp_path / 'inputs'
    folder.mkdir()
    return {view: str(render(folder / f'{view}.png', COLORS[view], mode='RGB')) for view in ('front', 'left', 'back', 'right')}


def model_brief(pictures, views=('left', 'back'), **values):
    brief = make(asset_id='hero', output_class='MODEL_3D', reference=pictures['front'])
    brief['workflow_preferences'].update(id='model_3d_pixal3d', allow_experimental=True)
    return apply(brief, views={view: pictures[view] for view in views}, **values)


# ---- Brief and routing ----

def test_front_is_required_and_other_views_are_named(pictures):
    brief = validate(model_brief(pictures, ('back', 'left')))
    assert brief['model_3d']['reference_views'] == ['left', 'back']  # rig order, whatever order was given
    assert view_paths(brief) == {'front': pictures['front'], 'left': pictures['left'], 'back': pictures['back']}
    assert settings(brief)['target_triangles'] == 10000 and settings(brief)['texture_size'] == 1024
    assert view_paths(validate(make(asset_id='hero', output_class='MODEL_3D', reference=pictures['front']))) == {'front': pictures['front']}
    with pytest.raises(ValueError, match='front image'):
        make(asset_id='hero', output_class='MODEL_3D', prompt='a hero')
    del brief['model_3d']
    with pytest.raises(ValueError, match='reference_views must name each image'):
        validate(brief)


@pytest.mark.parametrize('values', [{'target_triangles': 100}, {'texture_size': 1000}, {'max_silhouette_difference_percent': 0},
                                    {'texture_focus': {'box': [0.6, 0.1, 0.4, 0.3]}}, {'texture_focus': {'box': [0, 0, 1]}}, {'rig': True}])
def test_invalid_settings_are_rejected(pictures, values):
    with pytest.raises(ValueError):
        validate(model_brief(pictures, **values))


@pytest.mark.parametrize('change', [{'negative_prompt': 'hat'}, {'forbidden_elements': ['hat']}, {'prompt_spec': {'subject': 'hero'}}])
def test_settings_the_model_cannot_use_are_refused_not_ignored(pictures, change):
    with pytest.raises(ValueError, match='images only'):
        validate({**model_brief(pictures), **change})


def test_model_settings_belong_to_model_3d_only(pictures):
    with pytest.raises(ValueError, match='only supported for MODEL_3D'):
        validate({**make(asset_id='a', output_class='SFX', prompt='hit'), 'model_3d': {}})
    with pytest.raises(ValueError, match='only supported for MODEL_3D'):
        apply(make(asset_id='a', output_class='SFX', prompt='hit'), target_triangles=3000)
    with pytest.raises(ValueError, match='got above'):
        apply(make(asset_id='a', output_class='MODEL_3D', reference=pictures['front']), views={'above': 'x.png'})


def test_workflow_is_experimental_and_explicit_only(pictures):
    registry = load_registry(ROOT)
    entry = registry['model_3d_pixal3d']
    assert (entry['status'], entry['selection'], entry['max_reference_images']) == ('EXPERIMENTAL', 'explicit_only', 4)
    brief = model_brief(pictures, ('left', 'back', 'right'))
    decision = api.route_brief(brief, ROOT)
    assert decision['status'] == 'ROUTED' and decision['selected_workflow'] == 'model_3d_pixal3d'
    brief['workflow_preferences'] = {}
    with pytest.raises(ValueError, match='explicit_only'):
        route(brief, registry)
    Path(pictures['left']).write_text('not an image')
    brief['workflow_preferences'] = {'id': 'model_3d_pixal3d', 'allow_experimental': True}
    assert api.route_brief(brief, ROOT)['missing_requirements'][0].startswith('REFERENCE_FORMAT_UNSUPPORTED')


# ---- ComfyUI graph and client ----

def test_graph_matches_the_captured_node_definitions():
    _, workflow, graph = check_graph_against_object_info('comfy_object_info_model_3d.json', f'{WORKFLOW}.json')
    assert [graph[node]['class_type'] for node in workflow['output_nodes']] == ['SaveGLB'] + ['SaveImage'] * 4
    assert graph['94']['inputs']['target_resolution'] == 1024 and graph['288']['inputs']['value'] == 2048
    assert graph['186']['inputs']['target_face_count'] == 200000
    # The reducer reads only the source's base color, so other maps would be baked for nothing.
    assert not [node for node in graph.values() if node['class_type'] in ('BakeNormalMapFromMesh', 'BakeAmbientOcclusion')]
    samplers = [node for node in graph.values() if node['class_type'] == 'KSampler']
    assert len(samplers) == 4 and all(node['inputs']['seed'] == ['400', 0] for node in samplers)


@pytest.mark.parametrize('views', [(), ('back',), ('left', 'right'), ('left', 'back', 'right')])
def test_only_the_given_views_stay_in_the_graph(views):
    workflow = load_workflow(WORKFLOW, ROOT / 'config/workflows')
    graph = patch_workflow(workflow, prompt='', seed=7, input_image='front.png',
                           reference_images={f'view_{view}': f'{view}.png' for view in views})
    rig = graph['324']['inputs']
    assert {name for name in ('front', 'left', 'back', 'right') if name in rig} == {'front', *views}
    for view in ('front', *views):  # crop <- picture
        assert graph[graph[rig[view][0]]['inputs']['images'][0]]['inputs']['image'] == f'{view}.png'
    assert sum(node['class_type'] == 'LoadImage' for node in graph.values()) == 1 + len(views)
    saved = [graph[node]['inputs']['images'][0] for node in workflow.output_nodes[1:] if node in graph]
    assert saved == [rig[view][0] for view in ('front', 'left', 'back', 'right') if view in rig]  # the run names crops by this order
    assert all(link[0] in graph for node in graph.values() for link in node['inputs'].values() if isinstance(link, list))
    with pytest.raises(ConfigurationError, match='no reference slot named'):
        patch_workflow(workflow, prompt='', seed=7, input_image='front.png', reference_images={'view_top': 'x.png'})


def test_a_graph_without_text_must_say_so(tmp_path):
    source = json.loads((ROOT / f'config/workflows/{WORKFLOW}.json').read_text(encoding='utf-8'))
    del source['prompt_input']
    (tmp_path / 'w.json').write_text(json.dumps(source), encoding='utf-8')
    with pytest.raises(ConfigurationError, match="'prompt' binding"):
        load_workflow('w', tmp_path)


def comfy(monkeypatch, queue):
    client, sent = ComfyClient('http://test.invalid'), []
    monkeypatch.setattr(client, '_json', lambda path, **_: queue if path == '/queue' else
                        {'system': {'ram_free': 5}, 'devices': [{'vram_free': 6}]})
    monkeypatch.setattr(client, '_request', lambda path, **values: sent.append((path, json.loads(values['payload']))) or b'')
    return client, sent


def test_models_are_released_only_when_comfyui_is_idle(monkeypatch):
    client, sent = comfy(monkeypatch, {'queue_running': [], 'queue_pending': []})
    assert client.release_models(settle_seconds=0)['status'] == 'RELEASED'
    assert sent == [('/free', {'unload_models': True, 'free_memory': True})]
    for busy in ({'queue_running': [[0, 'a']], 'queue_pending': []}, {'queue_running': [], 'queue_pending': [[0, 'a']]}):
        client, sent = comfy(monkeypatch, busy)
        assert client.release_models(settle_seconds=0)['status'] == 'SKIPPED_QUEUE_BUSY'
        assert sent == []


def test_downloaded_model_must_be_a_glb(monkeypatch, tmp_path):
    client = ComfyClient('http://test.invalid')
    monkeypatch.setattr(client, '_request', lambda path: b'<html>')
    with pytest.raises(ExternalServiceError, match='not a GLB'):
        client.download_asset({'filename': 'a.glb'}, tmp_path / 'a.glb')
    assert not (tmp_path / 'a.glb').exists()


# ---- Measuring and checks ----

def test_glb_measurement(tmp_path):
    closed = glb.measure(write_glb(tmp_path / 'closed.glb'))
    assert (closed['triangles'], closed['edges'], closed['open_edges']) == (12, 18, 0)
    assert closed['textures'] == [{'embedded': True, 'mime_type': 'image/png', 'width': 64, 'height': 64}]
    assert glb.measure(write_glb(tmp_path / 'open.glb', faces=FACES[1:]))['open_edges'] == 3
    moved = glb.measure(write_glb(tmp_path / 'moved.glb', node={'translation': [1, 0, 0], 'scale': [2, 1, 1]}))
    assert (moved['bounds_min'], moved['bounds_max']) == ([1, 0, 0], [3, 1, 1])
    (tmp_path / 'bad.glb').write_bytes(b'glTF' + b'\0' * 30)
    with pytest.raises(ValueError, match='GLB_INVALID'):
        glb.measure(tmp_path / 'bad.glb')


def check(tmp_path, *, width=60, colors=COLORS, limits=None, **model):
    chosen = {'target_triangles': 12, 'texture_size': 64, 'max_silhouette_difference_percent': 2.0, **(limits or {})}
    return qa.analyze(write_glb(tmp_path / 'm.glb', **model), chosen, source_renders=renders(tmp_path, 'source', colors=colors),
                      model_renders=renders(tmp_path, 'reduced', width=width, colors=colors),
                      front_image=render(tmp_path / 'front.png', COLORS['front'], mode='RGB'))


def test_a_good_model_passes_every_check(tmp_path):
    report = check(tmp_path)
    assert report['status'] == 'PASS' and report['reasons'] == []
    assert {row['status'] for row in report['checks'].values()} == {'PASS'} and len(report['checks']) == 8
    assert report['orientation']['best_match'] == 'front' and report['silhouette']['mean_percent'] == 0


@pytest.mark.parametrize('name,values', [
    ('triangles', {'limits': {'target_triangles': 10}}), ('texture_count', {'textures': 2}), ('texture_size', {'texture': 32}),
    ('textures_embedded', {'embedded': False}), ('open_edges', {'faces': FACES[1:]}), ('silhouette_difference_percent', {'width': 56}),
    ('front_is_plus_z', {'colors': {**COLORS, 'front': COLORS['back'], 'back': COLORS['front']}})])
def test_each_limit_fails_the_report(tmp_path, name, values):
    report = check(tmp_path, **values)
    assert report['status'] == 'FAIL' and report['checks'][name]['status'] == 'FAIL'
    assert any(reason.startswith(name) for reason in report['reasons'])


def test_color_spill_warns_without_failing_and_ignores_small_shifts(tmp_path):
    chosen = {'target_triangles': 12, 'texture_size': 64, 'max_silhouette_difference_percent': 2.0}
    source, reduced = renders(tmp_path, 'source'), renders(tmp_path, 'reduced')

    def stripe(path, x):
        with Image.open(path) as image:
            image = image.copy()
        ImageDraw.Draw(image).rectangle((x, 40, x + 9, 70), fill=(250, 250, 250))
        image.save(path)

    def report():
        return qa.analyze(write_glb(tmp_path / 'm.glb'), chosen, source_renders=source, model_renders=reduced,
                          front_image=render(tmp_path / 'front.png', COLORS['front'], mode='RGB'))

    stripe(source['left'], 60)
    stripe(reduced['left'], 62)  # the same pattern, two pixels off
    assert report()['checks']['color_spill_percent'] == {'value': 0, 'limit': qa.MAX_COLOR_SPILL_PERCENT, 'status': 'PASS'}
    stripe(reduced['back'], 60)  # a color the source does not have there
    result = report()
    assert result['checks']['color_spill_percent']['status'] == 'WARNING' and result['color_spill']['worst_view'] == 'back'
    assert result['status'] == 'PASS' and result['reasons'] == [] and 'from back' in result['warnings'][0]


def test_an_object_alike_from_every_side_has_no_wrong_front(tmp_path):
    assert check(tmp_path, colors=dict.fromkeys(COLORS, COLORS['front']))['checks']['front_is_plus_z']['status'] == 'PASS'


# ---- Blender lookup ----

class Config:
    def __init__(self, **section):
        self.values = section

    def section(self, name):
        return self.values if name == 'blender' else {}


def test_blender_location_is_explicit_and_never_falls_through(monkeypatch, tmp_path):
    monkeypatch.delenv(blender.ENVIRONMENT, raising=False)
    monkeypatch.setattr(blender.shutil, 'which', lambda name: None)
    with pytest.raises(ProviderError, match='blender.executable') as missing:
        blender.find_blender(Config())
    assert missing.value.status == 'UNAVAILABLE' and missing.value.code == 'BLENDER_UNAVAILABLE'
    assert blender.find_blender(Config(executable=sys.executable)) == Path(sys.executable).resolve()
    monkeypatch.setenv(blender.ENVIRONMENT, str(tmp_path / 'missing.exe'))
    with pytest.raises(ProviderError, match=blender.ENVIRONMENT):
        blender.find_blender(Config(executable=sys.executable))


def test_a_failing_blender_keeps_its_log_and_is_not_retried(monkeypatch, tmp_path):
    monkeypatch.setenv(blender.ENVIRONMENT, sys.executable)  # exits with an error on Blender's options
    with pytest.raises(ProviderError, match='BLENDER_FAILED'):
        blender.render_views(Config(), {'source': tmp_path / 'a.glb'}, tmp_path)
    assert (tmp_path / 'render.log').stat().st_size and json.loads((tmp_path / 'render_job.json').read_text(encoding='utf-8'))


# ---- Whole run with stand-ins for ComfyUI and Blender ----

@pytest.mark.parametrize('faces,open_edges,after,removed', [
    (np.vstack([FACES, [[1, 3, 8]]]).astype('<u2'), 2, 0, 1),  # a lone triangle hanging on a closed cube
    (FACES[:-1], 3, 3, 0)])  # a real hole
def test_real_blender_drops_a_dangling_face_but_not_a_hole(tmp_path, faces, open_edges, after, removed):
    config = load_config(ROOT / 'config/pipeline.yaml')
    try:
        blender.find_blender(config)
    except ConfigurationError as exc:
        pytest.skip(str(exc))
    source = write_glb(tmp_path / 'source.glb', faces=faces, corners=np.vstack([CUBE, [[.5, .5, 1.5]]]).astype('<f4'))
    assert glb.measure(source)['open_edges'] == open_edges
    result = blender.reduce_model(config, source, tmp_path / 'light.glb', tmp_path, name='cube', target_triangles=500, texture_size=256)
    assert (result['dangling_faces_removed'], glb.measure(tmp_path / 'light.glb')['open_edges']) == (removed, after)


def test_real_blender_keeps_normals_of_a_thin_part_on_their_own_side(tmp_path):
    config = load_config(ROOT / 'config/pipeline.yaml')
    try:
        blender.find_blender(config)
    except ConfigurationError as exc:
        pytest.skip(str(exc))
    source = write_glb(tmp_path / 'source.glb', corners=(CUBE * [1, 1, .01]).astype('<f4'))
    result = blender.reduce_model(config, source, tmp_path / 'light.glb', tmp_path, name='flap', target_triangles=500, texture_size=256)
    data = (tmp_path / 'light.glb').read_bytes()
    size = int.from_bytes(data[12:16], 'little')
    tree, binary = json.loads(data[20:20 + size]), data[28 + size:]

    def read(index, kind, width):
        accessor = tree['accessors'][index]
        start = tree['bufferViews'][accessor['bufferView']].get('byteOffset', 0) + accessor.get('byteOffset', 0)
        return np.frombuffer(binary, kind, accessor['count'] * width, start).reshape(-1, width)

    primitive = tree['meshes'][0]['primitives'][0]
    faces = read(primitive['indices'], '<u2', 1).reshape(-1, 3)
    points, normals = (read(primitive['attributes'][name], '<f4', 3) for name in ('POSITION', 'NORMAL'))
    a, b, c = (points[faces[:, i]] for i in range(3))
    assert result['flipped_normals_restored'] > 0
    assert (np.einsum('ij,ikj->ik', np.cross(b - a, c - a), normals[faces]) > 0).all()


@pytest.fixture
def stand_ins(monkeypatch):
    calls = []

    def generate(config, **values):
        calls.append(values)
        output = values['output_dir']
        output.mkdir()
        crops = [render(output / f'00{i}_{view}.png', COLORS[view], mode='RGB') for i, view in enumerate(
            ['front', *(name[5:] for name in values['reference_images'])], 2)]
        model = write_glb(output / '001_source.glb', texture=128)
        (output / 'generation.json').write_text(json.dumps({'seed': values['seed'], 'prompt': '', 'negative_prompt': '',
            'prompt_id': 'p1', 'generation_parameters': {'seed': values['seed']}, 'status': 'COMPLETED'}), encoding='utf-8')
        return [model, *crops]

    def reduce_model(config, source, output, directory, **values):
        write_glb(output, texture=values['texture_size'])
        return {'source_triangles': 12, 'triangles': 12}

    def project(source, pictures, output):
        calls[-1]['painted'] = {view: Path(path).name for view, path in pictures.items()}
        shutil.copyfile(source, output)
        return {'status': 'PAINTED', 'views': {view: {'status': 'PAINTED', 'outline_match': .96} for view in pictures}, 'painted_percent': 50.0}

    monkeypatch.setattr(model_3d, 'run_workflow', generate)
    monkeypatch.setattr(model_3d.projection, 'project', project)
    monkeypatch.setattr(model_3d.ComfyClient, 'release_models', lambda self: {'status': 'RELEASED'})
    monkeypatch.setattr(blender, 'find_blender', lambda config: Path(sys.executable))
    monkeypatch.setattr(blender, 'reduce_model', reduce_model)
    monkeypatch.setattr(blender, 'render_views', lambda config, models, directory: ({}, {key: renders(directory, key) for key in models}))
    return calls


def test_run_ends_as_a_candidate_that_a_person_adopts(pictures, stand_ins, tmp_path):
    path = create(model_brief(pictures, texture_size=256), ROOT, tmp_path / 'run', seed=5)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    assert manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and manifest['game_ready'] is False
    assert [Path(p).name for p in manifest['outputs']] == ['hero.glb', 'review_sheet.png']
    assert 'resolution' not in manifest['generation'] and manifest['generation']['prompt_sent'] is False
    assert [(row['view'], len(row['sha256'])) for row in manifest['generation']['reference_inputs']] == [('front', 64), ('left', 64), ('back', 64)]
    assert len(stand_ins) == 1 and set(stand_ins[0]['reference_images']) == {'view_left', 'view_back'}
    receipt = json.loads(Path(manifest['model_receipt_path']).read_text(encoding='utf-8'))
    assert receipt['memory_release'] == {'before_generation': {'status': 'RELEASED'}, 'after_generation': {'status': 'RELEASED'}}
    assert [row['role'] for row in receipt['artifacts']] == [
        'MODEL_SOURCE_GLB', 'FRONT_REFERENCE_CROP', 'LEFT_REFERENCE_CROP', 'BACK_REFERENCE_CROP',
        'MODEL_BAKED_GLB', 'MODEL_GLB', 'MODEL_QA', 'REVIEW_SHEET']
    assert stand_ins[0]['painted'] == {'front': '002_front.png', 'left': '003_left.png', 'back': '004_back.png'}
    resolver = RootResolver([tmp_path])
    result = summarize(path, kind='MODEL_RUN', resolver=resolver)
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'PASS')
    assert [(row['role'], row['usage']) for row in result['artifacts']] == [('MODEL_GLB', 'CANDIDATE'), ('MODEL_SOURCE', 'DIAGNOSTIC'),
                                                                          ('MODEL_BAKED', 'DIAGNOSTIC'),
                                                                          ('REPORT', 'DIAGNOSTIC'), ('PREVIEW', 'DIAGNOSTIC')]
    model = Path(manifest['outputs'][0])
    adoption.decide(tmp_path / 'ledger.jsonl', model, 'ADOPTED', reason='test')
    adopted = summarize(path, kind='MODEL_RUN', resolver=resolver, decisions=adoption.decisions(tmp_path / 'ledger.jsonl'))
    assert adopted['review'] == 'ADOPTED' and adopted['game_ready'] is True
    assert api.inspect_manifest(path)['model_receipt'] == manifest['model_receipt_path']
    model.write_bytes(model.read_bytes() + b'\0')
    assert summarize(path, kind='MODEL_RUN', resolver=resolver)['blocked_reason']['code'] == 'HASH_MISMATCH'


def test_a_failed_check_fails_the_run_but_keeps_the_review_sheet(pictures, stand_ins, tmp_path, monkeypatch):
    monkeypatch.setattr(blender, 'render_views', lambda config, models, directory: (
        {}, {key: renders(directory, key, width=60 if key == 'source' else 40) for key in models}))
    with pytest.raises(ValueError, match='MODEL_3D_QA_FAILED: silhouette_difference_percent'):
        create(model_brief(pictures), ROOT, tmp_path / 'run', seed=5)
    path = tmp_path / 'run/run_manifest.json'
    assert json.loads(path.read_text(encoding='utf-8'))['status'] == 'FAILED'
    result = summarize(path, kind='MODEL_RUN', resolver=RootResolver([tmp_path]))
    assert (result['execution'], result['technical_qa'], result['review']) == ('FAILED', 'FAIL', 'NOT_ELIGIBLE')
    assert {row['role'] for row in result['artifacts']} == {'MODEL_GLB', 'MODEL_BAKED', 'MODEL_SOURCE', 'REPORT', 'PREVIEW'}
    assert {row['usage'] for row in result['artifacts']} == {'DIAGNOSTIC'}


def test_projection_can_be_turned_off_and_a_skipped_view_is_reported(pictures, stand_ins, tmp_path, monkeypatch):
    def skipped(source, pictures, output):
        return {'status': 'SKIPPED', 'views': {view: {'status': 'SKIPPED', 'outline_match': .4} for view in pictures}}
    path = create(model_brief(pictures, view_projection=False), ROOT, tmp_path / 'off', seed=5)
    receipt = json.loads((path.parent / '020_model/model_receipt.json').read_text(encoding='utf-8'))
    assert receipt['projection']['status'] == 'OFF' and 'painted' not in stand_ins[-1]
    assert 'MODEL_BAKED_GLB' not in [row['role'] for row in receipt['artifacts']]
    monkeypatch.setattr(model_3d.projection, 'project', skipped)
    path = create(model_brief(pictures), ROOT, tmp_path / 'skipped', seed=5)
    folder = path.parent / '020_model'
    report = json.loads((folder / 'model_qa.json').read_text(encoding='utf-8'))
    assert [line.split(' image')[0] for line in report['warnings']] == [f'view_projection: the {v}' for v in ('front', 'left', 'back')]
    assert (folder / 'hero.glb').read_bytes() == (folder / 'hero_baked.glb').read_bytes()


# ---- Painting the views onto the texture ----

def painted_cube(tmp_path):
    """A plain gray cube in rig coordinates, one texture cell per side, and its picture from a view."""
    corners = (CUBE - .5) * .7
    points = corners[FACES].reshape(-1, 3)
    normals = np.repeat(np.cross(points[1::3] - points[::3], points[2::3] - points[::3]), 3, axis=0)
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)
    normals *= np.sign((normals * points).sum(1))[:, None]
    side = np.abs(normals).argmax(1) * 2 + (normals.max(1) > .5)
    plane = np.array([np.delete(point, axis // 2) for point, axis in zip(points, side)]) / .7 + .5
    uv = (np.stack([side % 3, side // 3], 1) + .05 + plane * .9) / 3
    return write_glb(tmp_path / 'cube.glb', corners=corners, texture=256, extra={'NORMAL': normals, 'TEXCOORD_0': uv})


def seen_from(path, view, color=None):
    _, _, faces, points, _, uv, texture = projection._read(path)
    xy, distance = projection.camera(points, view)
    drawn, shown = projection.rasterize(xy[faces], np.concatenate([uv, points], 1)[faces], projection.SIZE, 1 / distance[faces])
    colors = color(drawn[..., 2:]) if color else projection.sample(texture, drawn[..., :2] * len(texture))
    return np.where(shown[..., None], colors, 0), shown


def stripes(place):
    return np.where((place[..., 1:2] * 10 % 1) > .5, (150, 90, 70), (110, 70, 50)).astype(float)


def test_a_drawing_missing_from_the_texture_is_painted_on_its_own_side_only(tmp_path):
    cube = painted_cube(tmp_path)
    picture, shown = seen_from(cube, 'left', stripes)
    Image.fromarray(picture.astype('u1')).save(tmp_path / 'left.png')
    report = projection.project(cube, {'left': tmp_path / 'left.png'}, tmp_path / 'out.glb')
    assert report['status'] == 'PAINTED' and report['views']['left']['outline_match'] > .99
    middle = np.s_[400:620, 400:620]
    after, _ = seen_from(tmp_path / 'out.glb', 'left')
    assert np.abs(after - picture)[middle].mean() < 5 and after[middle].std(axis=(0, 1)).max() > 15
    assert seen_from(tmp_path / 'out.glb', 'right')[0][middle].std(axis=(0, 1)).max() < 3
    before, now = glb.measure(cube), glb.measure(tmp_path / 'out.glb')
    assert all(before[key] == now[key] for key in ('triangles', 'open_edges', 'textures'))


def test_a_part_the_model_does_not_have_there_is_not_painted(tmp_path):
    cube = painted_cube(tmp_path)
    picture, shown = seen_from(cube, 'front')
    picture[450:570, 450:570] = (20, 200, 40)  # another part in front of the cube in the picture only
    Image.fromarray(picture.astype('u1')).save(tmp_path / 'front.png')
    assert projection.project(cube, {'front': tmp_path / 'front.png'}, tmp_path / 'out.glb')['status'] == 'PAINTED'
    red, green, _ = seen_from(tmp_path / 'out.glb', 'front')[0][480:540, 480:540].mean((0, 1))
    assert red > 150 > green


def test_a_view_that_does_not_line_up_is_skipped_not_forced(tmp_path):
    cube = painted_cube(tmp_path)
    render(tmp_path / 'front.png', (250, 0, 0), width=20, mode='RGB')
    report = projection.project(cube, {'front': tmp_path / 'front.png'}, tmp_path / 'out.glb')
    assert report['status'] == report['views']['front']['status'] == 'SKIPPED' and not (tmp_path / 'out.glb').exists()


def test_a_missing_blender_stops_before_generation(pictures, stand_ins, tmp_path, monkeypatch):
    def missing(config):
        raise blender.ProviderUnavailable('BLENDER_UNAVAILABLE', 'BLENDER_UNAVAILABLE: not found')
    monkeypatch.setattr(blender, 'find_blender', missing)
    with pytest.raises(ProviderError, match='BLENDER_UNAVAILABLE'):
        create(model_brief(pictures), ROOT, tmp_path / 'run', seed=5)
    assert stand_ins == []
    manifest = json.loads((tmp_path / 'run/run_manifest.json').read_text(encoding='utf-8'))
    assert (manifest['status'], manifest['error_code']) == ('UNAVAILABLE', 'BLENDER_UNAVAILABLE')


def test_one_file_cannot_stand_for_two_views(pictures, stand_ins, tmp_path):
    with pytest.raises(ValueError, match='same image file'):
        create(model_brief({**pictures, 'left': pictures['front']}), ROOT, tmp_path / 'run', seed=5)
    assert stand_ins == []


# ---- CLI, MCP and capabilities ----

def test_cli_builds_the_same_brief(pictures, tmp_path, monkeypatch):
    from assetpipe import cli
    seen = []
    monkeypatch.setattr(cli, 'create', lambda brief, *rest, **extra: seen.append(brief) or tmp_path)
    assert cli.main(['--root', str(ROOT), 'create', '--type', 'model-3d', '--asset-id', 'hero', '--reference', pictures['front'],
                     '--view-left', pictures['left'], '--view-back', pictures['back'], '--triangles', '3000', '--texture-size', '512', '--no-view-projection',
                     '--workflow', 'model_3d_pixal3d', '--allow-experimental']) in (0, None)
    assert validate(seen[0])['model_3d'] == {'reference_views': ['left', 'back'], 'target_triangles': 3000, 'texture_size': 512, 'view_projection': False}
    assert view_paths(seen[0])['back'] == str(Path(pictures['back']).resolve())


def test_mcp_brief_takes_the_views_from_allowed_folders_only(pictures, tmp_path):
    import yaml
    from integrations.mcp.tools.adapter import Adapter
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(tmp_path / 'inputs')],
                                      'output_root': str(tmp_path / 'out')}), encoding='utf-8')
    adapter = Adapter(config)
    arguments = {'request_text': 'hero model', 'output_class': 'MODEL_3D', 'reference_image': pictures['front']}
    result = adapter.build_brief(**arguments, model_3d={'left_image': pictures['left'], 'target_triangles': 3000})
    assert result['status'] == 'BRIEF_READY'
    assert result['brief']['model_3d'] == {'reference_views': ['left'], 'target_triangles': 3000}
    assert result['brief']['source']['references'] == [str(Path(pictures['left']).resolve())]
    outside = render(tmp_path / 'outside.png', COLORS['left'], mode='RGB')
    with pytest.raises(ValueError):
        adapter.build_brief(**arguments, model_3d={'left_image': str(outside)})


def test_capabilities_name_blender_as_a_requirement():
    from assetpipe.results.capabilities import matrix
    def row(ready):
        rows = matrix(load_registry(ROOT), environment={'comfyui': {'ready': True}, 'blender': {'ready': ready}})['rows']
        return next(r for r in rows if r['workflow_id'] == 'model_3d_pixal3d')
    assert {'BLENDER', 'FRONT_IMAGE', 'ALLOW_EXPERIMENTAL'} <= set(row(True)['requirements'])
    assert row(True)['environment'] == 'UNKNOWN' and row(False)['environment'] == 'BLOCKED'


def test_config_names_a_blender_section():
    assert load_config(ROOT / 'config/pipeline.yaml').section('blender')['timeout_seconds'] == 900
