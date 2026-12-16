"""Multi-reference edits (MOSS-Image): one edit source plus ordered extra references.

Fake ComfyUI clients and providers only; nothing is generated or uploaded to a real server.
"""
import copy
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe._ported.comfy_bridge import runner
from assetpipe._ported.comfy_bridge.workflow_loader import load_workflow
from assetpipe._ported.config import load_config
from assetpipe._ported.errors import ConfigurationError
from assetpipe.api import route_brief
from assetpipe.brief import make
from assetpipe.pipelines import nonpixel_image
from assetpipe.prompts import workflow_values
from assetpipe.providers.comfyui import ComfyUIProvider
from assetpipe.registry import load_registry

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / 'config/workflows'


def png(path, color=(200, 40, 40)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (64, 48), color).save(path)
    return path


def edit_brief(source, *references, workflow='moss_image_edit', experimental=True):
    b = make(asset_id='edit', output_class='NONPIXEL_IMAGE', prompt='Change only the jacket to the uniform in image 2.',
             reference=str(source))
    b['source'] = {'type': 'REFERENCE_IMAGE', 'paths': [str(source)], 'references': [str(r) for r in references]}
    b['workflow_preferences'] = {'id': workflow, **({'allow_experimental': True} if experimental else {})}
    return b


@pytest.fixture
def images(tmp_path):
    return [png(tmp_path / f'img{i}.png', (40 * i, 80, 120)) for i in range(5)]


# ---- workflow graph ----------------------------------------------------------------

def test_moss_workflow_declares_three_ordered_reference_slots():
    workflow = load_workflow('moss_image_edit_api', WORKFLOWS)
    assert [slot['binding'] for slot in workflow.reference_slots] == ['reference_image_1', 'reference_image_2', 'reference_image_3']
    assert load_registry(ROOT)['moss_image_edit']['max_reference_images'] == 4


@pytest.mark.parametrize('count', [0, 1, 2, 3])
def test_empty_slots_leave_the_graph_and_filled_slots_keep_order(count):
    workflow = load_workflow('moss_image_edit_api', WORKFLOWS)
    names = [f'ref_{k}.png' for k in range(1, count + 1)]
    graph = runner.patch_workflow(workflow, prompt='edit', seed=1, input_image='src.png', reference_images=names)
    assert graph['8']['inputs']['image'] == 'src.png'
    for k in (1, 2, 3):
        load, scale = str(49 + k), str(59 + k)
        for encoder in ('36', '39'):
            assert (f'images.image_{k}' in graph[encoder]['inputs']) is (k <= count)
        if k <= count:
            assert graph[load]['inputs']['image'] == f'ref_{k}.png' and graph[encoder]['inputs'][f'images.image_{k}'] == [scale, 0]
        else:
            assert load not in graph and scale not in graph
    linked = {value[0] for node in graph.values() for value in node['inputs'].values() if isinstance(value, list)}
    assert linked <= set(graph)


def test_too_many_references_or_slot_overrides_are_refused():
    workflow = load_workflow('moss_image_edit_api', WORKFLOWS)
    with pytest.raises(ConfigurationError, match='at most 3'):
        runner.patch_workflow(workflow, prompt='e', seed=1, input_image='s.png', reference_images=['a', 'b', 'c', 'd'])
    with pytest.raises(ConfigurationError, match='only from reference_images'):
        runner.patch_workflow(workflow, prompt='e', seed=1, input_image='s.png', workflow_inputs={'reference_image_1': 'x'})


def test_a_slot_that_would_leave_a_dangling_link_is_rejected(tmp_path):
    value = json.loads((WORKFLOWS / 'moss_image_edit_api.json').read_text(encoding='utf-8'))
    value['reference_slots'][0]['detach'] = value['reference_slots'][0]['detach'][:1]
    (tmp_path / 'broken.json').write_text(json.dumps(value), encoding='utf-8')
    with pytest.raises(ConfigurationError, match='linked to a removed node'):
        load_workflow('broken', tmp_path)


class UploadClient:
    uploads = []
    graphs = []

    def __init__(self, base_url, **kwargs):
        self.base_url = base_url

    def check_connection(self):
        return {'system': {'comfyui_version': 'fake'}}

    def upload_image(self, path):
        UploadClient.uploads.append(Path(path).name)
        return 'up_' + Path(path).name

    def queue_prompt(self, prompt, client_id):
        UploadClient.graphs.append(prompt)
        return 'prompt-1'

    def wait_for_outputs(self, prompt_id, nodes):
        return []


def test_runner_uploads_source_then_references_in_order_and_records_hashes(monkeypatch, tmp_path, images):
    UploadClient.uploads, UploadClient.graphs = [], []
    monkeypatch.setattr(runner, 'ComfyClient', UploadClient)
    config = load_config(ROOT / 'config/pipeline.yaml')
    runner.run_workflow(config, workflow_name='moss_image_edit_api', prompt='edit', seed=1, input_image=images[0],
                        reference_images=[images[2], images[1]], output_dir=tmp_path / 'out')
    assert UploadClient.uploads == ['img0.png', 'img2.png', 'img1.png']
    graph = UploadClient.graphs[0]
    assert [graph['50']['inputs']['image'], graph['51']['inputs']['image']] == ['up_img2.png', 'up_img1.png']
    assert '52' not in graph
    record = json.loads((tmp_path / 'out/generation.json').read_text(encoding='utf-8'))
    assert [(r['order'], r['role'], r['sha256']) for r in record['reference_images']] == [
        (1, 'reference', hashlib.sha256(images[2].read_bytes()).hexdigest()),
        (2, 'reference', hashlib.sha256(images[1].read_bytes()).hexdigest())]


def test_single_reference_workflows_keep_their_old_record(monkeypatch, tmp_path, images):
    UploadClient.uploads, UploadClient.graphs = [], []
    monkeypatch.setattr(runner, 'ComfyClient', UploadClient)
    config = load_config(ROOT / 'config/pipeline.yaml')
    with pytest.raises(ConfigurationError, match='need an input image'):
        runner.run_workflow(config, workflow_name='concept_character', prompt='fox', seed=1,
                            reference_images=[images[1]], output_dir=tmp_path / 'a')
    with pytest.raises(ConfigurationError, match='at most 0'):
        runner.patch_workflow(load_workflow('concept_character', WORKFLOWS), prompt='fox', seed=1,
                              reference_images=['x.png'])
    assert UploadClient.uploads == [] and UploadClient.graphs == []


# ---- route and generate share one check --------------------------------------------

def test_two_references_route_with_their_limit(images):
    decision = route_brief(edit_brief(images[0], images[1], images[2]), ROOT)
    assert decision['status'] == 'ROUTED' and decision['selected_workflow'] == 'moss_image_edit'
    assert decision['max_reference_images'] == 4


def test_single_reference_still_routes_to_cli_editors(images):
    decision = route_brief(edit_brief(images[0], workflow='codex_imagegen'), ROOT)
    assert decision['status'] == 'ROUTED' and decision['max_reference_images'] == 1


@pytest.mark.parametrize('case,code', [
    ('cli_two', 'REFERENCE_COUNT_UNSUPPORTED'),
    ('five', 'REFERENCE_COUNT_UNSUPPORTED'),
    ('missing', 'REFERENCE_MISSING'),
    ('corrupt', 'REFERENCE_FORMAT_UNSUPPORTED'),
    ('no_consent', 'EXPERIMENTAL requires explicit opt-in'),
])
def test_route_blocks_before_generation(images, tmp_path, case, code):
    bad = tmp_path / 'bad.png'
    bad.write_text('not an image', encoding='utf-8')
    brief = {'cli_two': lambda: edit_brief(images[0], images[1], workflow='codex_imagegen'),
             'five': lambda: edit_brief(*images),
             'missing': lambda: edit_brief(images[0], tmp_path / 'gone.png'),
             'corrupt': lambda: edit_brief(images[0], bad),
             'no_consent': lambda: edit_brief(images[0], images[1], experimental=False)}[case]()
    decision = route_brief(brief, ROOT)
    assert decision['status'] == 'BLOCKED'
    assert code in json.dumps(decision)


def run_pipeline(brief, workflow, tmp_path):
    manifest = {'generation': {}, 'qa_results': [], 'pipeline_steps': []}
    return manifest, nonpixel_image.run(brief, workflow, load_config(ROOT / 'config/pipeline.yaml'), tmp_path / 'run', manifest, 7)


def test_generate_refuses_over_limit_with_zero_provider_calls(images, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(ComfyUIProvider, 'generate', lambda *a, **k: calls.append(1) or [])
    workflow = load_registry(ROOT)['moss_image_edit']
    with pytest.raises(ValueError, match='REFERENCE_COUNT_UNSUPPORTED'):
        run_pipeline(edit_brief(*images), workflow, tmp_path)
    codex = load_registry(ROOT)['codex_imagegen']
    with pytest.raises(ValueError, match='REFERENCE_COUNT_UNSUPPORTED'):
        run_pipeline(edit_brief(images[0], images[1], workflow='codex_imagegen'), codex, tmp_path)
    assert calls == []


def test_generate_passes_references_in_order_and_records_roles(images, tmp_path, monkeypatch):
    seen = {}

    def fake_run(config, **kwargs):
        seen.update(kwargs)
        out = Path(kwargs['output_dir'])
        out.mkdir(parents=True)
        return [png(out / '001_edit.png')]
    monkeypatch.setattr('assetpipe.providers.comfyui.run_workflow', fake_run)
    monkeypatch.setattr('assetpipe.providers.comfyui.custom_nodes.require', lambda *a, **k: None, raising=False)
    workflow = load_registry(ROOT)['moss_image_edit']
    manifest, _ = run_pipeline(edit_brief(images[0], images[3], images[1]), workflow, tmp_path)
    assert seen['input_image'] == images[0]
    assert seen['reference_images'] == [images[3], images[1]]
    assert 'width' not in seen['workflow_inputs'] and 'height' not in seen['workflow_inputs']
    rows = manifest['generation']['reference_inputs']
    assert [(r['order'], r['role'], Path(r['path']).name) for r in rows] == [
        (0, 'source', 'img0.png'), (1, 'reference', 'img3.png'), (2, 'reference', 'img1.png')]
    assert rows[1]['sha256'] == hashlib.sha256(images[3].read_bytes()).hexdigest()


def test_source_sized_workflow_drops_size_and_refuses_aspect_ratio(images):
    workflow = load_registry(ROOT)['moss_image_edit']
    brief = edit_brief(images[0])
    values = workflow_values({'defaults': {}, 'aspect_ratio': None}, workflow, brief)
    assert 'width' not in values and values['steps'] == 30
    with pytest.raises(ValueError, match='SOURCE_SIZED_OUTPUT'):
        workflow_values({'defaults': {}, 'aspect_ratio': '16:9'}, workflow, copy.deepcopy(brief))


def test_runner_flattens_rgba_reference_onto_white_backdrop_and_keeps_source_hash(monkeypatch, tmp_path):
    import numpy as np

    rgba_path = tmp_path / 'rgba_src.png'
    arr = np.zeros((64, 64, 4), dtype=np.uint8)
    arr[16:48, 16:48] = [200, 150, 120, 255]
    Image.fromarray(arr, 'RGBA').save(rgba_path)

    uploaded_samples = []

    class InspectUploadClient(UploadClient):
        def upload_image(self, path):
            with Image.open(path) as im:
                uploaded_samples.append((im.mode, np.asarray(im)[0, 0].tolist(), np.asarray(im)[32, 32].tolist()))
            return super().upload_image(path)

    UploadClient.uploads, UploadClient.graphs = [], []
    monkeypatch.setattr(runner, 'ComfyClient', InspectUploadClient)
    config = load_config(ROOT / 'config/pipeline.yaml')
    runner.run_workflow(config, workflow_name='moss_image_edit_api', prompt='Change expression only.', seed=1,
                        input_image=rgba_path, output_dir=tmp_path / 'out')
    assert uploaded_samples == [('RGB', [255, 255, 255], [200, 150, 120])]
    record = json.loads((tmp_path / 'out/generation.json').read_text(encoding='utf-8'))
    assert record['input_image_sha256'] == hashlib.sha256(rgba_path.read_bytes()).hexdigest()
    assert record['input_image_flattened_white_bg'] is True
    flattened = tmp_path / 'out/_comfy_upload/source_rgba_src_whitebg.png'
    assert record['input_image_flattened_sha256'] == hashlib.sha256(flattened.read_bytes()).hexdigest()


def test_flatten_handles_palette_transparency_and_leaves_opaque_images_alone(tmp_path):
    import numpy as np

    palette = Image.new('P', (8, 8), 0)
    palette.putpalette([0, 0, 0, 200, 30, 30] + [0] * 762)
    palette.paste(1, (2, 2, 6, 6))
    palette.save(tmp_path / 'indexed.png', transparency=0)
    dest, digest = runner._prepare_upload_image(tmp_path / 'indexed.png', tmp_path / 'up', 'ref1')
    with Image.open(dest) as im:
        assert im.mode == 'RGB' and im.getpixel((0, 0)) == (255, 255, 255) and im.getpixel((3, 3)) == (200, 30, 30)
    assert digest == hashlib.sha256(dest.read_bytes()).hexdigest()

    opaque = np.full((8, 8, 4), 255, dtype=np.uint8)
    Image.fromarray(opaque, 'RGBA').save(tmp_path / 'opaque.png')
    Image.new('RGB', (8, 8), (10, 20, 30)).save(tmp_path / 'rgb.png')
    for name in ('opaque.png', 'rgb.png'):
        assert runner._prepare_upload_image(tmp_path / name, tmp_path / 'up', 'src') == (tmp_path / name, None)


def test_runner_records_flattened_hash_for_each_extra_reference(monkeypatch, tmp_path, images):
    import numpy as np

    rgba = np.zeros((32, 32, 4), dtype=np.uint8)
    rgba[8:24, 8:24] = [30, 60, 90, 255]
    Image.fromarray(rgba, 'RGBA').save(tmp_path / 'ref_rgba.png')
    UploadClient.uploads, UploadClient.graphs = [], []
    monkeypatch.setattr(runner, 'ComfyClient', UploadClient)
    config = load_config(ROOT / 'config/pipeline.yaml')
    runner.run_workflow(config, workflow_name='moss_image_edit_api', prompt='edit', seed=1, input_image=images[0],
                        reference_images=[tmp_path / 'ref_rgba.png', images[1]], output_dir=tmp_path / 'out')
    record = json.loads((tmp_path / 'out/generation.json').read_text(encoding='utf-8'))
    first, second = record['reference_images']
    assert first['flattened_white_bg'] is True and len(first['flattened_sha256']) == 64
    assert 'flattened_sha256' not in second and 'input_image_flattened_sha256' not in record


def test_moss_reference_edit_keeps_direct_prompt_without_t2i_boilerplate(images):
    from assetpipe.prompts import compile_prompt

    b = edit_brief(images[0])
    b['prompt'] = 'Change only the facial expression to a gentle warm smile. Keep everything else identical.'
    b['constraints'].update(resolution=[512, 512], transparency=True)
    compiled = compile_prompt(b, load_registry(ROOT)['moss_image_edit'], ROOT)
    assert compiled['positive'] == b['prompt']
    assert 'Subject:' not in compiled['positive']
    assert 'Composition:' not in compiled['positive']
    assert 'Uniform solid white backdrop' not in compiled['positive']


