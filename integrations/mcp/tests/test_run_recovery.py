"""H1: asset_inspect_run after the adapter lost track of a run. Synthetic requests only; nothing is submitted."""
import hashlib
import json
from pathlib import Path
import subprocess

import pytest
import yaml
from PIL import Image

from assetpipe.brief import make
from assetpipe.manifests.execution import ExecutionRecord
from assetpipe.results import load_cases, validate_result
from integrations.mcp.tools.adapter import Adapter

ROOT = Path(__file__).resolve().parents[3]
CASE = load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='H1')['hosts'][0]
RUN = 'c' * 32


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def snapshot(root):
    return {str(p.relative_to(root)): digest(p) for p in sorted(Path(root).rglob('*')) if p.is_file()}


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A fresh adapter per inspection (no child handle), with process creation forbidden."""
    config = tmp_path / 'adapter.yaml'
    config.write_text(yaml.safe_dump({'core_root': str(ROOT), 'source_roots': [str(ROOT / 'examples')],
                                      'output_root': str(tmp_path / '출력 폴더')}), encoding='utf-8')
    calls = []

    def popen(*args, **kwargs):
        calls.append(args)
        raise AssertionError('Inspection must never start a process')
    monkeypatch.setattr(subprocess, 'Popen', popen)
    output = Adapter(config).output

    def plant(status='STARTING', manifest=None, project='game', output_class='NONPIXEL_IMAGE', run_id=RUN):
        requests = output / project / 'requests'
        requests.mkdir(parents=True, exist_ok=True)
        run = output / project / 'runs/test' / run_id
        brief = {'asset_id': 'test', 'output_class': output_class}
        (requests / f'{run_id}.brief.json').write_text(json.dumps(brief), encoding='utf-8')
        (requests / f'{run_id}.json').write_text(json.dumps({
            'run_id': run_id, 'project_id': project, 'status': status, 'asset_id': 'test',
            'manifest': str(run / 'run_manifest.json'), 'brief': str(requests / f'{run_id}.brief.json')}), encoding='utf-8')
        if manifest is not None:
            run.mkdir(parents=True, exist_ok=True)
            (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        return run

    def image(run, name='image.png'):
        run.mkdir(parents=True, exist_ok=True)
        Image.new('RGBA', (8, 8), (200, 30, 30, 255)).save(run / name)
        return run / name

    def manifest(status, outputs=(), output_class='NONPIXEL_IMAGE', qa='PASS', **extra):
        return {'schema_version': 1, 'asset_id': 'test', 'project_id': 'game', 'output_class': output_class, 'status': status,
                'outputs': [str(p) for p in outputs], 'generation': {}, 'timestamps': {'started': 'a', 'finished': 'b'},
                'qa_results': [{'step': 'basic_image_qa', 'status': qa, 'path': str(p), 'sha256': digest(p), 'reasons': []}
                               for p in outputs], 'game_ready': False, **extra}

    def inspect(run_id=RUN):
        before = snapshot(output)
        result = Adapter(config).inspect(run_id)
        assert snapshot(output) == before and calls == []
        validate_result(result['result_v1'])
        assert result['result_v1']['game_ready'] is False
        return result
    return type('Host', (), {'output': output, 'plant': staticmethod(plant), 'image': staticmethod(image),
                             'manifest': staticmethod(manifest), 'inspect': staticmethod(inspect), 'config': config,
                             'calls': calls})


def unknown(result):
    v1 = result['result_v1']
    return (result['status'], result.get('error_code'), result['outputs'], v1['execution'], v1['next_actions'])


def test_lost_child_without_manifest_is_unknown_not_starting(host):
    assert CASE['id'] == 'lost_child' and CASE['events'] == ['STARTING', 'NO_CHILD', 'NO_MANIFEST']
    host.plant('STARTING')
    result = host.inspect()
    assert unknown(result) == ('FAILED', CASE['expect']['outcome'], [], 'UNKNOWN', ['RECONCILE_ONLY'])
    assert len(host.calls) == CASE['expect']['generate_calls'] == 0
    # The request record still says what really happened; FAILED is not written over it.
    assert json.loads((host.output / 'game/requests' / f'{RUN}.json').read_text(encoding='utf-8'))['status'] == 'STARTING'
    assert 'private' not in json.dumps(result) and result['manifest'].endswith('run_manifest.json')


def test_running_manifest_without_liveness_is_unknown(host):
    host.plant('STARTING', host.manifest('RUNNING'))
    assert unknown(host.inspect()) == ('FAILED', 'RUN_STATE_UNKNOWN', [], 'UNKNOWN', ['RECONCILE_ONLY'])


def test_running_manifest_with_a_live_execution_record_keeps_running(host):
    run = host.plant('STARTING', host.manifest('RUNNING'))
    ExecutionRecord.start(run)  # this test process is the recorded, living owner
    result = host.inspect()
    assert (result['status'], result.get('error_code')) == ('RUNNING', None)
    assert (result['result_v1']['execution'], result['result_v1']['next_actions']) == ('RUNNING', ['POLL'])


def test_tracked_child_that_has_not_written_a_manifest_is_still_starting(host, monkeypatch):
    class Child:
        pid = 123

        def poll(self):
            return None
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: Child())
    adapter = Adapter(host.config)
    started = adapter.generate(brief=make(asset_id='test', output_class='NONPIXEL_IMAGE', prompt='fantasy scout'))
    result = adapter.inspect(started['run_id'])
    assert (result['status'], result['outputs']) == ('STARTING', [])
    assert (result['result_v1']['execution'], result['result_v1']['next_actions']) == ('RUNNING', ['POLL'])
    # Another server process has no handle and no evidence for the same request.
    assert unknown(Adapter(host.config).inspect(started['run_id']))[:2] == ('FAILED', 'RUN_STATE_UNKNOWN')


def test_failed_run_files_are_for_inspection_only(host):
    run = host.plant()
    bad = host.image(run)
    host.plant('STARTING', host.manifest('FAILED', [bad], qa='FAIL', error='C:/private/token failed'))
    result = host.inspect()
    assert (result['status'], result['engine_status'], result['outputs']) == ('FAILED', 'FAILED', [])
    assert result['review_files'] == [str(bad)] and result.get('error_code') != 'RUN_STATE_UNKNOWN'
    v1 = result['result_v1']
    assert (v1['execution'], v1['review']) == ('FAILED', 'NOT_ELIGIBLE')
    assert {row['usage'] for row in v1['artifacts']} <= {'DIAGNOSTIC'} and 'private' not in json.dumps(v1)


@pytest.mark.parametrize('status', ['RESOLUTION_REVIEW_REQUIRED', 'PIXEL_GATE_REVIEW_REQUIRED'])
def test_pending_technical_and_resolution_reviews_are_candidates(host, status):
    run = host.plant(output_class='PIXEL_STATIC')
    out = host.image(run)
    host.plant('STARTING', host.manifest(status, [out], output_class='PIXEL_STATIC'), output_class='PIXEL_STATIC')
    result = host.inspect()
    assert (result['status'], result['engine_status'], result['outputs']) == ('REVIEW_REQUIRED', status, [str(out)])
    assert (result['result_v1']['execution'], result['result_v1']['review']) == ('COMPLETED', 'CANDIDATE')
    assert not any(row['usage'] == 'ADOPTED' for row in result['result_v1']['artifacts'])


def test_a_verified_candidate_keeps_the_existing_fields(host):
    run = host.plant()
    out = host.image(run)
    host.plant('STARTING', host.manifest('CANDIDATE_READY_REVIEW_REQUIRED', [out]))
    result = host.inspect()
    for key in ('status', 'engine_status', 'outputs', 'qa', 'run_id', 'review_items', 'project_id', 'manifest'):
        assert key in result
    assert (result['status'], result['outputs'], result['run_id']) == ('REVIEW_REQUIRED', [str(out)], RUN)
    assert 'review_files' not in result and result['game_ready'] is False
    v1 = result['result_v1']
    assert (v1['execution'], v1['review'], v1['next_actions']) == ('COMPLETED', 'CANDIDATE', ['DECIDE'])
    assert [(row['role'], row['usage'], row['sha256']) for row in v1['artifacts']] == [('IMAGE', 'CANDIDATE', digest(out))]
    # One changed byte: the old field is emptied too, so an older consumer cannot adopt it.
    Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(out)
    result = host.inspect()
    assert result['outputs'] == [] and result['result_v1']['execution'] == 'BLOCKED'


def test_a_person_s_ledger_decision_is_read_back(host):
    from assetpipe import adoption
    run = host.plant()
    out = host.image(run)
    host.plant('STARTING', host.manifest('CANDIDATE_READY_REVIEW_REQUIRED', [out]))
    adapter = Adapter(host.config)
    assert adapter.ledger == host.output.parent / 'adoptions.jsonl'
    adoption.decide(adapter.ledger, out, 'ADOPTED', reason='fits the scene')
    v1 = adapter.inspect(RUN)['result_v1']
    assert (v1['review'], v1['next_actions'], v1['game_ready']) == ('ADOPTED', ['USE'], True)
    assert [row['usage'] for row in v1['artifacts']] == ['ADOPTED']
    adoption.decide(adapter.ledger, out, 'REJECTED', reason='second look')
    assert adapter.inspect(RUN)['result_v1']['review'] == 'REJECTED'
    Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(out)  # changed bytes: the decision no longer applies
    assert adapter.inspect(RUN)['result_v1']['execution'] == 'BLOCKED'


def test_run_recorded_for_another_project_is_blocked(host):
    run = host.plant()
    out = host.image(run)
    host.plant('STARTING', host.manifest('CANDIDATE_READY_REVIEW_REQUIRED', [out], project_id='other-game'))
    result = host.inspect()
    assert result['outputs'] == [] and result['project_id'] == 'game'
    assert (result['result_v1']['execution'], result['result_v1']['blocked_reason']['code']) == ('BLOCKED', 'BUNDLE_INVALID')
    host.plant('STARTING', project='second')  # the same id under two projects is refused outright
    with pytest.raises(ValueError, match='Unknown run_id'):
        Adapter(host.config).inspect(RUN)


def test_legacy_animation_run_is_classified_without_files(host):
    run = host.plant(output_class='PIXEL_ANIMATION')
    out = host.image(run, 'sheet.png')
    host.plant('STARTING', host.manifest('EXPORT_READY_REVIEW_REQUIRED', [out], output_class='PIXEL_ANIMATION'),
               output_class='PIXEL_ANIMATION')
    result = host.inspect()
    assert (result['status'], result['outputs']) == ('REVIEW_REQUIRED', [str(out)])  # legacy path unchanged
    assert (result['result_v1']['review'], result['result_v1']['artifacts']) == ('CANDIDATE', [])


def test_run_recorded_for_another_asset_is_blocked(host):
    run = host.plant()
    out = host.image(run)
    host.plant('STARTING', host.manifest('CANDIDATE_READY_REVIEW_REQUIRED', [out], asset_id='another-asset'))
    result = host.inspect()
    assert result['outputs'] == [] and result['review_files'] == [str(out)]
    assert (result['result_v1']['execution'], result['result_v1']['blocked_reason']['code']) == ('BLOCKED', 'BUNDLE_INVALID')


@pytest.mark.parametrize('listening,adoptable', [(None, True), ('LISTENED', True), ('HOLD', True)])
def test_audio_listening_notes_leave_the_file_adoptable(listening, adoptable):
    from assetpipe.results import classify
    evidence = {'final_gate': 'PASS', **({'listening': listening} if listening else {})}
    summary = classify('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'SFX', evidence)
    response = Adapter._legacy({'status': 'REVIEW_REQUIRED', 'outputs': ['sound.wav']}, summary)
    assert response['outputs'] == (['sound.wav'] if adoptable else [])
    assert response.get('review_files') == (None if adoptable else ['sound.wav'])
