"""Brief-only exact dimensions for opaque reference edits on editors without exact_resolution."""
from pathlib import Path

import pytest
from PIL import Image

from assetpipe.api import route_brief
from assetpipe.brief import make
from assetpipe.prompts import compile_prompt, workflow_values
from assetpipe.registry import load_registry
from tests.unit.test_cli_providers import Sandbox

ROOT = Path(__file__).resolve().parents[2]
EDITORS = ['codex_imagegen', 'grok_imagine', 'moss_image_edit']


def edit_brief(tmp_path, workflow, source_size=(1280, 720), resolution=(1280, 720), transparency=False):
    source = tmp_path / 'source.png'
    Image.new('RGB', source_size, (210, 220, 230)).save(source)
    value = make(asset_id='scene', output_class='NONPIXEL_IMAGE', prompt='Same street, but at dusk',
                 reference=str(source))
    value['constraints'].update(resolution=list(resolution), transparency=transparency)
    value['workflow_preferences'] = {'id': workflow, 'allow_experimental': True}
    return value


@pytest.mark.parametrize('editor', EDITORS)
def test_reference_edit_with_resolution_routes_through_local_resize(editor, tmp_path):
    decision = route_brief(edit_brief(tmp_path, editor), ROOT)
    assert decision['status'] == 'ROUTED', decision
    assert decision['selected_workflow'] == editor
    assert decision['delivery_handling'] == {'operation': 'LOCAL_RESIZE_SAME_ASPECT',
        'native_transparency_supported': False, 'resolution': [1280, 720], 'human_review': 'REVIEW_REQUIRED'}


@pytest.mark.parametrize('editor', EDITORS)
def test_larger_source_with_same_aspect_is_accepted(editor, tmp_path):
    decision = route_brief(edit_brief(tmp_path, editor, source_size=(1920, 1080)), ROOT)
    assert decision['status'] == 'ROUTED', decision


@pytest.mark.parametrize('editor', EDITORS)
def test_source_aspect_mismatch_blocks_before_any_provider_call(editor, tmp_path):
    decision = route_brief(edit_brief(tmp_path, editor, source_size=(1024, 1024)), ROOT)
    assert decision['status'] == 'BLOCKED'
    assert 'DELIVERY_ASPECT_MISMATCH' in decision['rejected_candidates'][editor]


def test_profile_records_the_brief_trigger(tmp_path):
    from assetpipe.portrait_delivery import profile
    value = profile(edit_brief(tmp_path, 'codex_imagegen'), ROOT, 'codex_imagegen')
    assert value['operation'] == 'LOCAL_RESIZE_SAME_ASPECT'
    assert value['source'] == 'PIPELINE_DEFAULT' and value['trigger'] == 'BRIEF_RESOLUTION_REFERENCE_EDIT'
    assert value['human_review_required'] is True and value['resolution'] == [1280, 720]
    assert 'reference_input' not in value  # No exact-size input contract; the source keeps its own size.


@pytest.mark.parametrize('transparency', [None, False])
def test_unspecified_or_opaque_transparency_both_use_resize(transparency, tmp_path):
    from assetpipe.portrait_delivery import profile
    value = profile(edit_brief(tmp_path, 'grok_imagine', transparency=transparency), ROOT, 'grok_imagine')
    assert value['operation'] == 'LOCAL_RESIZE_SAME_ASPECT'


def test_transparent_reference_edit_keeps_the_mask_delivery(tmp_path):
    from assetpipe.portrait_delivery import profile
    value = profile(edit_brief(tmp_path, 'codex_imagegen', transparency=True), ROOT, 'codex_imagegen')
    assert value['operation'] == 'LOCAL_MASK_UNIFORM_CONTAIN'


def test_exact_resolution_workflow_and_text_to_image_are_untouched(tmp_path):
    from assetpipe.portrait_delivery import default_profile
    b = edit_brief(tmp_path, 'codex_imagegen')
    assert default_profile(b, ROOT, 'x', {'capabilities': {'exact_resolution': True}}) is None
    text = make(asset_id='scene', output_class='NONPIXEL_IMAGE', prompt='street at dusk')
    text['constraints']['resolution'] = [1280, 720]
    assert default_profile(text, ROOT, 'codex_imagegen') is None


def test_prompt_keeps_brief_composition_and_locks_aspect(tmp_path):
    b = edit_brief(tmp_path, 'codex_imagegen')
    b['prompt_spec'] = {'subject': 'street', 'composition': 'wide shot from the corner'}
    compiled = compile_prompt(b, load_registry(ROOT)['codex_imagegen'], ROOT)
    assert 'wide shot from the corner' in compiled['positive']
    assert 'Keep the reference canvas aspect ratio exactly' in compiled['positive']
    assert compiled['delivery_profile']['operation'] == 'LOCAL_RESIZE_SAME_ASPECT'
    assert 'portrait_source' not in compiled and 'Uniform solid white backdrop' not in compiled['positive']


def test_moss_graph_still_takes_its_size_from_the_source(tmp_path):
    b = edit_brief(tmp_path, 'moss_image_edit')
    workflow = load_registry(ROOT)['moss_image_edit']
    values = workflow_values(compile_prompt(b, workflow, ROOT), workflow, b)
    assert 'width' not in values and 'height' not in values


@pytest.mark.parametrize('editor', ['codex_imagegen', 'grok_imagine'])
def test_cli_edit_is_resized_to_the_exact_canvas_once(editor, tmp_path, monkeypatch):
    box = Sandbox(tmp_path, monkeypatch)
    (box.codex if editor == 'codex_imagegen' else box.grok)(size=(1536, 864))
    manifest, error, _ = box.attempt(edit_brief(tmp_path, editor))
    assert error is None, error
    assert len(box.calls(box.codex_dir if editor == 'codex_imagegen' else box.grok_dir)) == 1
    delivery = manifest['portrait_delivery'][0]
    assert delivery['operation'] == 'LOCAL_RESIZE_SAME_ASPECT' and delivery['source_size'] == [1536, 864]
    assert delivery['delivery_size'] == [1280, 720] and delivery['human_review'] == 'REVIEW_REQUIRED'
    assert manifest['qa_results'][0]['resolution'] == [1280, 720]
    assert manifest['delivery_ready'] is False
    with Image.open(manifest['outputs'][0]) as image:
        assert image.size == (1280, 720)


def test_cli_edit_that_changes_aspect_fails_after_one_call_without_retry(tmp_path, monkeypatch):
    box = Sandbox(tmp_path, monkeypatch)
    box.codex(size=(1536, 1024))
    manifest, error, _ = box.attempt(edit_brief(tmp_path, 'codex_imagegen'))
    assert error is not None and 'DELIVERY_ASPECT_MISMATCH' in str(error)
    assert len(box.calls(box.codex_dir)) == 1
