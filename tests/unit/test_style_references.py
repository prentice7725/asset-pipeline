"""Per-project style reference registration. Fake ComfyUI only; nothing is generated."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe import style_references as refs
from assetpipe.api import route_project_brief
from assetpipe.brief import make
from assetpipe.cli import main
from assetpipe.pipelines import create
from assetpipe.providers.comfyui import ComfyUIProvider

ROOT = Path(__file__).resolve().parents[2]


def image(path, color):
    Image.new('RGB', (1024, 1024), color).save(path)
    return path


@pytest.fixture
def one(tmp_path):
    return image(tmp_path / 'one.png', (200, 60, 40))


@pytest.fixture
def two(tmp_path):
    return image(tmp_path / 'two.png', (40, 60, 200))


@pytest.fixture
def book(tmp_path):
    return tmp_path / 'book.jsonl'


def brief(project='game', asset_type='character', **preferences):
    b = make(asset_id='hero', output_class='NONPIXEL_IMAGE', prompt='A stout old innkeeper.')
    b.update(asset_type=asset_type, workflow_preferences=preferences)
    if project:
        b['project_id'] = project
    return b


def test_registered_images_are_used_and_reported_with_their_hashes(book, one, two):
    refs.register(book, 'game', [one, two], ROOT)
    source = brief()
    bound, decision = route_project_brief(source, ROOT, style_book=book)
    assert decision['status'] == 'ROUTED' and decision['selected_workflow'] == 'krea2_style_reference'
    assert bound['source'] == {'type': 'REFERENCE_IMAGE', 'paths': [str(one)], 'references': [str(two)]}
    note = decision['project_style_reference']
    assert note['status'] == 'APPLIED' and note['registered_by'] == 'user'
    assert [i['sha256'] for i in note['images']] == [hashlib.sha256(p.read_bytes()).hexdigest() for p in (one, two)]
    assert source['source']['type'] == 'PROMPT' and source['workflow_preferences'] == {}


def test_nothing_changes_without_a_registration(book, one):
    refs.register(book, 'game', [one], ROOT)
    for value in (brief('other'), brief(None)):
        bound, decision = route_project_brief(value, ROOT, style_book=book)
        assert bound == value and 'project_style_reference' not in decision
        assert decision['selected_workflow'] != 'krea2_style_reference'
    assert route_project_brief(brief(), ROOT)[1]['selected_workflow'] != 'krea2_style_reference'


def test_latest_registration_wins_asset_type_is_more_specific_and_clear_removes(book, one, two):
    refs.register(book, 'game', [two], ROOT)
    refs.register(book, 'game', [one], ROOT)
    refs.register(book, 'game', [two], ROOT, asset_type='environment')
    used = lambda b: b['source']['paths']
    assert used(refs.bind(brief(), ROOT, book)[0]) == [str(one)]
    assert used(refs.bind(brief(asset_type='environment'), ROOT, book)[0]) == [str(two)]
    refs.clear(book, 'game')
    assert refs.bind(brief(), ROOT, book) == (brief(), None)
    assert used(refs.bind(brief(asset_type='environment'), ROOT, book)[0]) == [str(two)]
    with pytest.raises(ValueError, match='STYLE_REFERENCE_NOT_REGISTERED'):
        refs.clear(book, 'game')
    assert len(book.read_text(encoding='utf-8').splitlines()) == 4


@pytest.mark.parametrize('change, reason', [
    ({'workflow_preferences': {'id': 'krea2_base'}}, 'workflow krea2_base'),
    ({'workflow_preferences': {'model_profile': 'krea2'}}, 'model_profile krea2'),
    ({'art_style': 'ink_storybook'}, 'art_style'),
    ({'style_id': 'STYLE-101'}, 'style_id'),
    ({'project_contract_required': True}, 'Visual SOT'),
])
def test_a_brief_with_its_own_choice_keeps_it_and_the_route_says_so(book, one, change, reason):
    refs.register(book, 'game', [one], ROOT)
    value = {**brief(), **change}
    bound, note = refs.bind(value, ROOT, book)
    assert bound == value and note['status'] == 'NOT_APPLIED' and reason in note['reason']


def test_project_with_a_visual_contract_keeps_it(book, one):
    refs.register(book, 'isekai_examiner', [one], ROOT)
    value = brief('isekai_examiner')
    value['asset_type'] = 'character_portrait'
    assert refs.bind(value, ROOT, book)[1]['status'] == 'NOT_APPLIED'


def test_images_given_in_the_brief_win_over_the_registration(book, one, two):
    refs.register(book, 'game', [one], ROOT)
    value = brief(id='krea2_style_reference', allow_experimental=True)
    value['source'] = {'type': 'REFERENCE_IMAGE', 'paths': [str(two)], 'references': []}
    assert refs.bind(value, ROOT, book) == (value, None)


def test_changed_or_missing_image_blocks_instead_of_drawing_another_style(book, one, two):
    refs.register(book, 'game', [one], ROOT)
    one.write_bytes(two.read_bytes())
    _, decision = route_project_brief(brief(), ROOT, style_book=book)
    assert decision['status'] == 'BLOCKED' and 'STYLE_REFERENCE_CHANGED' in decision['reason']
    one.unlink()
    _, decision = route_project_brief(brief(), ROOT, style_book=book)
    assert decision['status'] == 'BLOCKED' and 'REFERENCE_MISSING' in decision['reason']


def test_a_need_the_style_route_lacks_blocks_and_never_switches(book, one):
    refs.register(book, 'game', [one], ROOT)
    _, decision = route_project_brief({**brief(), 'forbidden_elements': ['helmet']}, ROOT, style_book=book)
    assert decision['status'] == 'BLOCKED' and decision['project_style_reference']['status'] == 'APPLIED'


def test_registration_refuses_bad_input(book, one, two, tmp_path):
    with pytest.raises(ValueError, match='REFERENCE_COUNT_UNSUPPORTED'):
        refs.register(book, 'game', [one, two, one], ROOT)
    with pytest.raises(ValueError, match='REFERENCE_MISSING'):
        refs.register(book, 'game', [tmp_path / 'none.png'], ROOT)
    with pytest.raises(ValueError, match='PROJECT_INVALID'):
        refs.register(book, 'bad/name', [one], ROOT)
    assert not book.exists()
    book.write_text('{"schema": 1}\n', encoding='utf-8')
    with pytest.raises(ValueError, match='BOOK_INVALID: line 1'):
        refs.current(book)


def test_run_records_the_registration_and_sends_the_image(book, one, tmp_path, monkeypatch):
    refs.register(book, 'game', [one], ROOT)
    seen = {}

    def generate(self, value, workflow, output, seed):
        seen.update(brief=value, workflow=workflow['id'])
        output.mkdir(parents=True)
        return [image(output / 'out.png', (90, 90, 90))]

    monkeypatch.setattr(ComfyUIProvider, 'generate', generate)
    path = create(brief(), ROOT, tmp_path / 'run', 7, style_book=book)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    digest = hashlib.sha256(one.read_bytes()).hexdigest()
    assert seen['workflow'] == 'krea2_style_reference' and seen['brief']['source']['paths'] == [str(one)]
    assert manifest['project_style_reference']['status'] == 'APPLIED' and manifest['asset_brief'] == seen['brief']
    assert manifest['generation']['reference_inputs'] == [{'order': 0, 'role': 'style', 'path': str(one), 'sha256': digest}]
    decision = json.loads((tmp_path / 'run/route_decision.json').read_text(encoding='utf-8'))
    assert decision['project_style_reference'] == manifest['project_style_reference']


def test_cli_sets_lists_and_clears(book, one, capsys):
    base = ['--root', str(ROOT), 'style-reference']
    assert main([*base, 'set', str(one), '--project', 'game', '--by', 'reviewer', '--book', str(book)]) == 0
    capsys.readouterr()
    assert main([*base, 'list', '--book', str(book)]) == 0
    row, = json.loads(capsys.readouterr().out)
    assert (row['project_id'], row['by'], row['images'][0]['path']) == ('game', 'reviewer', str(one))
    assert main([*base, 'clear', '--project', 'game', '--book', str(book)]) == 0
    assert refs.current(book) == {}
