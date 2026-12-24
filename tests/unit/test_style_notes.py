"""Advisory art-direction notes: reported beside the prompt, never a block or a prompt change."""
import copy
from pathlib import Path

import pytest

from assetpipe.api import route_brief
from assetpipe.brief import make
from assetpipe.prompts import compile_prompt, from_brief
from assetpipe.prompts.style_notes import style_notes
from assetpipe.registry import load_registry

ROOT = Path(__file__).resolve().parents[2]
MISSING = ['STYLE_MEDIUM_MISSING', 'SHADING_METHOD_MISSING', 'DETAIL_FOCUS_MISSING']
DIRECTED = ('Gouache on rough paper, two hard-edged shadow tones, detail concentrated on the face, '
            'clothes and background simplified.')


@pytest.fixture(scope='module')
def registry():
    return load_registry(ROOT)


def brief(prompt, workflow='krea2_base', **preferences):
    b = make(asset_id='note', output_class='NONPIXEL_IMAGE', prompt=prompt)
    b['workflow_preferences'] = {'id': workflow, **preferences}
    return b


def codes(b, workflow, **options):
    return [note['code'] for note in style_notes(b, workflow, from_brief(b), **options)]


def test_undirected_prompt_lists_every_gap_and_directed_prompt_lists_none(registry):
    krea = registry['krea2_base']
    assert codes(brief('A mercenary captain in plate armor.'), krea) == MISSING
    assert codes(brief('A mercenary captain in plate armor. ' + DIRECTED), krea) == []
    assert codes(brief('용병 대장. 과슈 채색, 명암은 두 단계, 배경은 단순하게.'), krea) == []


@pytest.mark.parametrize('text', ['A foil hat on the soil.', 'A desaturated plain wool coat with loose sleeves.',
                                  'A focused woman with a warm skin tone.'])
def test_lookalike_words_do_not_count(registry, text):
    assert codes(brief(text), registry['krea2_base']) == MISSING


# Phrases agents wrote after reading our own guidance ("where detail gathers and what stays simple").
@pytest.mark.parametrize('text', ['Detail gathers around the lamp and the door.', 'The focus of detail is the lamp, the net and the alley opening.',
                                  'Concentrate fine brushwork on the sunlit knots of the net.', 'Details are concentrated on the hands.',
                                  'The near paving, upper walls and sky stay simple with broad quiet shapes.', 'The upper walls are left simple.',
                                  'Keep the distant roofs simple and the lower quarter low in contrast.',
                                  '세부는 등불, 그물에 모으고 하늘은 비운다.', '디테일은 얼굴에 집중한다.'])
def test_detail_focus_is_recognized_in_the_words_of_the_guidance(registry, text):
    assert codes(brief('A harbor alley. ' + text), registry['krea2_base']) == MISSING[:2]

@pytest.mark.parametrize('text', ['A simple coat with gathered sleeves and brass details.', 'On the left plain wooden stairs lead up.',
                                  'Travelers keep the simple lanterns by the door.', 'A detailed belt, a brush and a concentrated stare.'])
def test_plain_objects_are_not_a_detail_focus(registry, text):
    assert codes(brief(text), registry['krea2_base']) == MISSING

def test_gloss_terms_are_named_once(registry):
    b = brief('Cinematic 3D rendered knight, gentle rim light, cinematic mood. ' + DIRECTED)
    note, = style_notes(b, registry['krea2_base'], from_brief(b))
    assert note['code'] == 'GLOSS_TERMS' and note['terms'] == ['rim light', '3d rendered', 'cinematic']


def test_style_from_elsewhere_silences_only_the_missing_notes(registry):
    b = brief('A glossy knight.')
    assert codes(b, registry['krea2_base'], style_covered=True) == ['GLOSS_TERMS']
    b['source'] = {'type': 'REFERENCE_IMAGE', 'paths': ['style.png'], 'references': []}
    assert codes(b, registry['krea2_style_reference']) == ['GLOSS_TERMS']


BACKGROUND = ['LIGHT_SOURCE_MISSING', 'CAMERA_MISSING', 'FOREGROUND_MISSING']
SCENE = ('An empty waiting room at nine in the morning, seen from standing eye height beside the last bench. One light source: '
         'hard sun through a tall window on the left. Near: a dark bench back cropped by the left edge. ')


def test_backgrounds_also_need_a_light_a_viewpoint_and_something_near(registry):
    listed = brief('An empty waiting room, wooden benches, tall windows with morning light, potted plants, a wall clock. ' + DIRECTED)
    assert codes(listed, registry['krea2_base']) == []
    for kind in ('background', 'environment'):
        listed['asset_type'] = kind
        assert codes(listed, registry['krea2_base']) == BACKGROUND
        assert codes(listed, registry['krea2_base'], style_covered=True) == BACKGROUND
    scene = brief(SCENE + DIRECTED)
    scene['asset_type'] = 'background'
    assert codes(scene, registry['krea2_base']) == []
    scene['prompt'] = '빈 대기실. 눈높이 시점, 왼쪽 창에서 들어오는 아침 빛, 앞쪽에 의자 등받이. 과슈, 명암 두 단계, 벽은 단순하게.'
    assert codes(scene, registry['krea2_base']) == []


def test_background_notes_never_block_or_change_the_prompt():
    b = brief('An empty waiting room.')
    b['asset_type'] = 'background'
    decision = route_brief(b, ROOT)
    assert decision['status'] == 'ROUTED' and [n['code'] for n in decision['style_notes']] == MISSING + BACKGROUND
    assert b['prompt'] == 'An empty waiting room.'


def test_edits_and_other_outputs_get_no_notes(registry):
    b = brief('Change only the expression to a glossy smile.')
    b['source'] = {'type': 'REFERENCE_IMAGE', 'paths': ['source.png'], 'references': []}
    assert codes(b, registry['moss_image_edit']) == []
    pixel = make(asset_id='note', output_class='PIXEL_STATIC', prompt='A knight.')
    assert codes(pixel, registry['krea2_pixel64']) == []


def test_exclusions_written_into_the_krea_prompt_are_flagged(registry):
    b = brief('A knight. ' + DIRECTED)
    note, = style_notes(b, registry['krea2_base'], from_brief(b), instructed_exclusions=['helmet'])
    assert note['code'] == 'EXCLUSIONS_IN_PROMPT_TEXT' and note['terms'] == ['helmet']
    assert codes(b, registry['codex_imagegen'], instructed_exclusions=['helmet']) == []


def test_route_and_compiled_prompt_report_the_same_notes_without_changing_the_result(registry):
    b = brief('A mercenary captain in plate armor.')
    before = copy.deepcopy(b)
    decision, compiled = route_brief(b, ROOT), compile_prompt(b, registry['krea2_base'], ROOT)
    assert decision['status'] == 'ROUTED' and decision['style_notes'] == compiled['style_notes']
    assert compiled['positive'] == 'A mercenary captain in plate armor.' and b == before
    directed = brief('A mercenary captain. ' + DIRECTED)
    assert 'style_notes' not in route_brief(directed, ROOT)
    assert 'style_notes' not in compile_prompt(directed, registry['krea2_base'], ROOT)


def test_plain_anima_profile_drops_only_the_quality_tags(registry):
    prompt = 'A mercenary captain in plate armor.'
    plain, rebuilt = (compile_prompt(brief(prompt, key, allow_experimental=True), registry[key], ROOT)
                      for key in ('anima_base_plain', 'anima_base_rebuilt'))
    assert plain['positive'].startswith('safe. ')
    assert plain['positive'] == rebuilt['positive'].replace('masterpiece, best quality, score_7, safe', 'safe')
    assert plain['negative'] == rebuilt['negative']
    assert registry['anima_base_plain']['hash'] == registry['anima_base_rebuilt']['hash']
