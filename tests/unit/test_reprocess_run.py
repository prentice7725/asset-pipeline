"""Reprocess: a finished run's kept source becomes a new logged run without generation."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from assetpipe import portrait_delivery
from assetpipe.api import inspect_manifest
from assetpipe.brief import make
from assetpipe.pipelines.nonpixel_image import reprocess
from assetpipe.providers.comfyui import ComfyUIProvider
from assetpipe.results.images import read_static_run
from assetpipe.paths import RootResolver

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setattr(ComfyUIProvider, 'generate', lambda *a, **k: pytest.fail('generation'))
    monkeypatch.setattr(reprocess, 'preflight', lambda value: None)
    seen = []

    def process(source, resolution, value, directory, max_file_kb=None):
        seen.append(value)
        output = Path(directory) / 'portrait.png'
        output.parent.mkdir(parents=True)
        Image.new('RGBA', tuple(resolution), (9, 9, 9, 0)).save(output)
        return output, {'operation': value['operation'], 'source': str(source), 'source_sha256': digest(source),
                        'output_sha256': digest(output), 'preview': {'path': str(output)},
                        'alpha_checks': {'semi_transparent_ratio': 0.1, 'warnings': ['SEMI_TRANSPARENT_RATIO_HIGH']}}
    monkeypatch.setattr(portrait_delivery, 'process', process)
    run = tmp_path / 'runs/hero/first'
    raw = run / '010_generation/001_raw.png'
    raw.parent.mkdir(parents=True)
    Image.new('RGB', (16, 16), 'white').save(raw)
    brief = make(asset_id='hero', output_class='NONPIXEL_IMAGE', prompt='a scout')
    brief['constraints'].update(resolution=[8, 8], transparency=True)
    manifest = {'schema_version': 1, 'project_id': 'default', 'asset_id': 'hero', 'input_type': 'DIRECT_PROMPT',
                'asset_brief': brief, 'output_class': 'NONPIXEL_IMAGE', 'workflow': {'id': 'krea2_base'},
                'generation': {'seed': 5, 'raw_outputs': [str(raw)]}, 'status': 'CANDIDATE_READY_REVIEW_REQUIRED',
                'portrait_delivery': [{'source': str(raw), 'source_sha256': digest(raw)}], 'outputs': [],
                'timestamps': {'started': 'a', 'finished': 'b'}}

    def save(**changes):
        (run / 'run_manifest.json').write_text(json.dumps({**manifest, **changes}), encoding='utf-8')
        return run / 'run_manifest.json'
    return type('Lab', (), {'run': run, 'raw': raw, 'save': staticmethod(save), 'seen': seen, 'tmp': tmp_path,
                            'resolver': RootResolver([tmp_path], base=tmp_path)})


def files(root):
    return {str(p): digest(p) for p in root.rglob('*') if p.is_file()}


def test_reprocess_makes_a_new_candidate_run_and_leaves_the_first_alone(lab):
    first = lab.save()
    before = files(lab.run)
    path = reprocess.reprocess_run(first, ROOT, lab.run.parent / 'second', clean_enclosed_hair_gaps=True)
    assert files(lab.run) == before
    assert lab.seen[0][portrait_delivery.ENCLOSED_GAP_OPTION] is True
    made = json.loads(path.read_text(encoding='utf-8'))
    assert made['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and made['generation']['mode'] == 'REPROCESS'
    assert made['reprocess_of']['manifest_sha256'] == digest(first)
    assert made['reprocess_of']['sources'] == [{'path': str(lab.raw), 'sha256': digest(lab.raw), 'hash_check': 'MATCHED'}]
    result = read_static_run(path, resolver=lab.resolver)
    assert (result['execution'], result['review'], result['dispatch']) == ('COMPLETED', 'CANDIDATE', 'NOT_SENT')
    # The warning is shown, and the image is still a candidate.
    seen = inspect_manifest(path, lab.resolver)
    assert seen['qa'] == [{'status': 'PASS', 'step': 'basic_image_qa', 'warnings': ['SEMI_TRANSPARENT_RATIO_HIGH']}]
    assert seen['delivery_previews'] == seen['outputs']


def test_reprocess_recovers_a_run_that_failed_during_delivery(lab):
    path = reprocess.reprocess_run(lab.save(status='FAILED', portrait_delivery=[]), ROOT, lab.run.parent / 'second')
    made = json.loads(path.read_text(encoding='utf-8'))
    assert made['reprocess_of']['sources'][0]['hash_check'] == 'MEASURED_NOW'
    assert portrait_delivery.ENCLOSED_GAP_OPTION not in lab.seen[0]


@pytest.mark.parametrize('changes,code', [
    ({'status': 'RUNNING'}, 'REPROCESS_RUN_NOT_FINISHED'), ({'generation': {}}, 'REPROCESS_NO_SOURCE'),
    ({'output_class': 'PIXEL_STATIC'}, 'REPROCESS_UNSUPPORTED')])
def test_reprocess_refuses_before_making_a_folder(lab, changes, code):
    with pytest.raises(ValueError, match=code):
        reprocess.reprocess_run(lab.save(**changes), ROOT, lab.run.parent / 'second')
    assert not (lab.run.parent / 'second').exists()


def test_reprocess_refuses_a_changed_source_and_an_output_inside_the_first_run(lab):
    first = lab.save()
    with pytest.raises(ValueError, match='REPROCESS_OUTPUT_INSIDE_SOURCE'):
        reprocess.reprocess_run(first, ROOT, lab.run / '021_again')
    Image.new('RGB', (16, 16), 'black').save(lab.raw)
    with pytest.raises(ValueError, match='REPROCESS_SOURCE_CHANGED'):
        reprocess.reprocess_run(first, ROOT, lab.run.parent / 'second')


def test_a_failed_conversion_is_recorded_as_failed(lab, monkeypatch):
    def broken(*a, **k):
        raise ValueError('no separation')
    monkeypatch.setattr(portrait_delivery, 'process', broken)
    with pytest.raises(ValueError, match='no separation'):
        reprocess.reprocess_run(lab.save(), ROOT, lab.run.parent / 'second')
    made = json.loads((lab.run.parent / 'second/run_manifest.json').read_text(encoding='utf-8'))
    assert made['status'] == 'FAILED' and made['error'] == 'no separation' and made['outputs'] == []


def external(lab, name='draft.jpg', mode='RGB', colour='white'):
    path = lab.tmp / name
    Image.new(mode, (16, 16), colour).save(path)
    return path


ASK = {'asset_id': 'pilot', 'resolution': [8, 8], 'project_id': 'sky-game'}


def test_an_outside_image_becomes_a_candidate_run_that_keeps_its_own_copy(lab):
    draft = external(lab)
    before = digest(draft)
    path = reprocess.import_image(draft, ROOT, lab.tmp / 'runs/pilot/one', max_file_kb=512, **ASK)
    assert digest(draft) == before
    made = json.loads(path.read_text(encoding='utf-8'))
    assert (made['status'], made['game_ready']) == ('CANDIDATE_READY_REVIEW_REQUIRED', False)
    assert (made['project_id'], made['input_type'], made['workflow']['id']) == ('sky-game', 'EXTERNAL_IMAGE', 'external_image')
    assert made['imported_from']['sha256'] == before and made['imported_from']['origin'] == 'NOT_RECORDED'
    assert made['asset_brief']['constraints']['max_file_kb'] == 512
    kept = path.parent / '010_source/external.jpg'
    assert digest(kept) == before and made['asset_brief']['source']['paths'] == [str(kept)]
    # The run stands on its own: the original may live outside the allowed folders or disappear.
    draft.unlink()
    result = read_static_run(path, resolver=RootResolver([path.parent], base=path.parent))
    assert (result['execution'], result['review'], result['dispatch']) == ('COMPLETED', 'CANDIDATE', 'NOT_SENT')


def test_an_imported_run_can_be_reprocessed(lab):
    first = reprocess.import_image(external(lab), ROOT, lab.tmp / 'runs/pilot/one', **ASK)
    again = reprocess.reprocess_run(first, ROOT, lab.tmp / 'runs/pilot/two', clean_enclosed_hair_gaps=True)
    made = json.loads(again.read_text(encoding='utf-8'))
    assert made['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and made['workflow']['id'] == 'external_image'
    assert lab.seen[1][portrait_delivery.ENCLOSED_GAP_OPTION] is True


def test_import_refuses_before_making_a_folder(lab):
    output = lab.tmp / 'runs/pilot/one'
    text = lab.tmp / 'note.png'
    text.write_text('not an image', encoding='utf-8')
    for source, changes, code in [
            (external(lab, 'cut.png', 'RGBA', (1, 2, 3, 0)), {}, 'IMPORT_ALREADY_TRANSPARENT'),
            (external(lab, 'draft.bmp'), {}, 'IMPORT_FORMAT_UNSUPPORTED'), (text, {}, 'IMPORT_UNREADABLE'),
            (lab.tmp, {}, 'IMPORT_NO_SOURCE'), (external(lab), {'project_id': 'isekai_examiner'}, 'IMPORT_NO_PROFILE'),
            (external(lab), {'resolution': [0, 8]}, 'resolution')]:
        with pytest.raises(ValueError, match=code):
            reprocess.import_image(source, ROOT, output, **{**ASK, **changes})
    assert not output.exists()


def test_cli_imports_an_image_and_keeps_the_two_inputs_apart(lab, capsys):
    from assetpipe.cli import main
    draft, output = str(external(lab)), lab.tmp / 'runs/pilot/one'
    base = ['--root', str(ROOT), 'reprocess']
    assert main([*base, '--image', draft, '--output', str(output)]) == 1
    assert '--asset-id and --size' in capsys.readouterr().err
    assert main([*base, '--run', str(lab.save()), '--project', 'sky-game']) == 1
    assert '--project only applies' in capsys.readouterr().err
    assert main([*base, '--image', draft, '--asset-id', 'pilot', '--size', '8', '8', '--project', 'sky-game', '--output', str(output)]) == 0
    assert json.loads((output / 'run_manifest.json').read_text(encoding='utf-8'))['project_id'] == 'sky-game'
