"""Krea-2 Style Reference: one or two images set the style, the prompt sets the subject.

Offline contract only; no ComfyUI call.
"""
import copy
import hashlib
from pathlib import Path

import pytest
from PIL import Image

from assetpipe._ported.comfy_bridge import runner
from assetpipe._ported.comfy_bridge.workflow_loader import load_workflow
from assetpipe._ported.errors import ConfigurationError
from assetpipe.api import route_brief
from assetpipe.brief import make
from assetpipe.pipelines import nonpixel_image
from assetpipe.prompts import compile_prompt, workflow_values
from assetpipe.registry import _check_reference_role, load_registry
from assetpipe.router import RoutingBlocked, route

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / 'config/workflows'
ID = 'krea2_style_reference'


@pytest.fixture(scope='module')
def registry():
    return load_registry(ROOT)


@pytest.fixture
def images(tmp_path):
    paths = []
    for index in range(3):
        path = tmp_path / f'style{index}.png'
        Image.new('RGB', (64, 48), (60 * index, 90, 120)).save(path)
        paths.append(path)
    return paths


def style_brief(*references, workflow=ID, experimental=True):
    b = make(asset_id='style', output_class='NONPIXEL_IMAGE', prompt='A stout old innkeeper at a wooden counter.',
             reference=str(references[0]))
    b['source']['references'] = [str(p) for p in references[1:]]
    b['workflow_preferences'] = {'id': workflow, **({'allow_experimental': True} if experimental else {})}
    return b


def test_entry_is_experimental_explicit_only_and_not_an_edit_route(registry):
    entry = registry[ID]
    assert (entry['status'], entry['selection'], entry['reference_role']) == ('EXPERIMENTAL', 'explicit_only', 'STYLE')
    assert entry['max_reference_images'] == 2
    capabilities = entry['capabilities']
    assert capabilities['style_reference'] and capabilities['exact_resolution']
    assert not (capabilities['text_to_image'] or capabilities['image_to_image'] or capabilities['character_reference'])


@pytest.mark.parametrize('count', [1, 2])
def test_graph_scales_each_reference_smoothly_and_drops_the_empty_slot(count):
    workflow = load_workflow('krea2_style_reference_api', WORKFLOWS)
    graph = runner.patch_workflow(workflow, prompt='an innkeeper', seed=7, input_image='a.png',
                                  reference_images=['b.png'][:count - 1], workflow_inputs={'width': 768, 'height': 1152})
    encode = graph['52']['inputs']
    assert encode['prompt'] == 'an innkeeper' and graph['63']['inputs']['noise_seed'] == 7
    assert ('image2' in encode) is (count == 2) and ('50' in graph) is (count == 2)
    # Without this the encode node enlarges small references by repeating pixels, and the model copies the jagged edges.
    for name, loaded in list(zip(('image1', 'image2'), ('a.png', 'b.png')))[:count]:
        scale = graph[encode[name][0]]
        assert scale['class_type'] == 'ImageScaleToTotalPixels' and scale['inputs']['upscale_method'] == 'lanczos'
        assert graph[scale['inputs']['image'][0]]['inputs']['image'] == loaded
    # The requested size reaches both the latent and the sampling shift.
    for node in ('61', '64'):
        assert [graph[graph[node]['inputs'][key][0]]['inputs']['value'] for key in ('width', 'height')] == [768, 1152]
    linked = {value[0] for node in graph.values() for value in node['inputs'].values() if isinstance(value, list)}
    assert linked <= set(graph)


def test_graph_refuses_a_third_reference():
    workflow = load_workflow('krea2_style_reference_api', WORKFLOWS)
    with pytest.raises(ConfigurationError, match='at most 1'):
        runner.patch_workflow(workflow, prompt='x', seed=1, input_image='a.png', reference_images=['b.png', 'c.png'])


def test_route_names_the_style_role_and_records_every_image_as_style(registry, images):
    brief = style_brief(*images[:2])
    decision = route_brief(brief, ROOT)
    assert decision['status'] == 'ROUTED' and decision['selected_workflow'] == ID
    assert decision['reference_role'] == 'STYLE' and decision['max_reference_images'] == 2
    assert decision['required_capabilities'] == ['style_reference']
    rows = nonpixel_image.reference_inputs(brief, registry[ID])
    assert [(row['order'], row['role']) for row in rows] == [(0, 'style'), (1, 'style')]
    assert [row['sha256'] for row in rows] == [hashlib.sha256(p.read_bytes()).hexdigest() for p in images[:2]]


def test_route_blocks_without_opt_in_with_three_images_or_without_a_reference(images):
    assert 'explicit opt-in' in route_brief(style_brief(images[0], experimental=False), ROOT)['reason']
    assert 'REFERENCE_COUNT_UNSUPPORTED' in route_brief(style_brief(*images), ROOT)['reason']
    text_only = make(asset_id='style', output_class='NONPIXEL_IMAGE', prompt='An innkeeper.')
    text_only['workflow_preferences'] = {'id': ID, 'allow_experimental': True}
    assert route_brief(text_only, ROOT)['status'] == 'BLOCKED'


def test_style_route_is_never_chosen_for_an_identity_reference(registry, images):
    brief = style_brief(images[0])
    brief['workflow_preferences'] = {'model_profile': 'krea2', 'allow_experimental': True}
    with pytest.raises(RoutingBlocked):
        route(brief, registry)


def test_edit_routes_keep_the_source_role(registry, images):
    brief = style_brief(images[0], workflow='moss_image_edit')
    decision = route_brief(brief, ROOT)
    assert decision['status'] == 'ROUTED' and 'reference_role' not in decision
    assert decision['required_capabilities'] == ['character_reference']
    assert nonpixel_image.reference_inputs(brief, registry['moss_image_edit'])[0]['role'] == 'source'


def test_prompt_matches_krea2_and_size_comes_from_the_brief(registry, images):
    brief = style_brief(images[0])
    brief['constraints']['resolution'] = [768, 1152]
    compiled = compile_prompt(brief, registry[ID], ROOT)
    plain = make(asset_id='style', output_class='NONPIXEL_IMAGE', prompt=brief['prompt'])
    plain['workflow_preferences'] = {'id': 'krea2_base'}
    assert compiled['positive'] == compile_prompt(plain, registry['krea2_base'], ROOT)['positive']
    values = workflow_values(compiled, registry[ID], brief)
    assert (values['width'], values['height']) == (768, 1152)
    bindings = load_workflow('krea2_style_reference_api', WORKFLOWS).bindings
    assert set(values) <= set(bindings)


@pytest.mark.parametrize('change', [{'reference_role': 'OTHER'}, {'reference_role': None}, {'image_to_image': True},
                                    {'character_reference': True}, {'style_reference': False}])
def test_registry_refuses_inconsistent_reference_roles(registry, change):
    entry = copy.deepcopy(registry[ID])
    for key, value in change.items():
        if key != 'reference_role':
            entry['capabilities'][key] = value
        elif value is None:
            entry.pop(key)
        else:
            entry[key] = value
    with pytest.raises(ValueError, match='reference'):
        _check_reference_role(ID, entry, load_workflow('krea2_style_reference_api', WORKFLOWS))
