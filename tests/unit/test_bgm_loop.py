"""Cutting a loop out of a finished BGM run: synthetic tracks only; no model calls."""
import json
import shutil

import numpy as np
import pytest

from assetpipe import api
from assetpipe.audio.bgm import CHECKS, seam_check, validate_receipt
from assetpipe.audio.loop import find_loop
from assetpipe.paths import RootResolver
from assetpipe.pipelines.bgm import loop as pipeline
from assetpipe.results import readers
from tests.unit.test_bgm import RATE, box, ffmpeg, save_wav  # noqa: F401  (fixtures)

BAR = 2.0
TUNE = [262, 330, 392, 523, 440, 349, 294, 494]


def song(bars=16, fade=4.0):
    """An eight-bar tune played twice that fades in and out, as generated tracks do."""
    t = np.arange(int(BAR * RATE)) / RATE
    notes = [np.sin(2 * np.pi * TUNE[i % 8] * t) + .5 * np.sin(2 * np.pi * TUNE[i % 8] * 1.5 * t) for i in range(bars)]
    samples, edge = np.concatenate(notes) * 7000, int(fade * RATE)
    samples[:edge] *= np.linspace(0, 1, edge) ** 2
    samples[-edge:] *= np.linspace(1, 0, edge) ** 2
    return samples


@pytest.fixture
def finished(box):  # noqa: F811
    execute, _, make_source, tmp_path = box
    make_source(song())
    run, _, manifest = execute(duration_seconds=32)
    (run / 'run_manifest.json').write_text(json.dumps(manifest))
    return run, tmp_path / 'fixture_project/cut'


def test_find_loop_joins_the_tune_to_its_own_repeat():
    samples = (song() / 32768).astype(np.float32)[:, None]
    assert seam_check(samples, RATE)['status'] == 'FAIL'
    loop, found = find_loop(samples, RATE)
    assert abs(len(loop) / RATE - 8 * BAR) < .02  # one full round of the tune
    assert found['source_end_sample'] - found['source_start_sample'] == len(loop)
    assert found['similarity'] > .9 and seam_check(loop, RATE)['status'] == 'PASS'


def test_find_loop_refuses_short_and_silent_tracks():
    with pytest.raises(ValueError, match='TOO_SHORT'):
        find_loop(np.ones((RATE * 11, 1), np.float32), RATE)
    with pytest.raises(ValueError, match='NOT_FOUND'):
        find_loop(np.zeros((RATE * 30, 1), np.float32), RATE)


def test_cut_is_a_new_reviewable_run_and_the_source_is_unchanged(finished):
    run, output = finished
    before = {p: p.read_bytes() for p in run.rglob('*') if p.is_file()}
    path = pipeline.cut(run / 'run_manifest.json', output)
    assert before == {p: p.read_bytes() for p in run.rglob('*') if p.is_file()}
    manifest = json.loads(path.read_text(encoding='utf-8'))
    assert (manifest['status'], manifest['operation'], manifest['game_ready']) == ('AUDIO_CANDIDATE_READY_REVIEW_REQUIRED', 'LOOP_CUT', False)
    assert manifest['generation']['reference_inputs'][0]['sha256'] == pipeline.sha(run / '020_audio/forest.wav')
    _, receipt, _ = validate_receipt(output)
    assert receipt['cut_from']['sha256'] == pipeline.sha(run / '020_audio/forest.wav')
    assert receipt['cut']['source_start_seconds'] > 0 and receipt['music']['loop']
    assert set(json.loads((output / '020_audio/listening_review_template.json').read_text())['checks']) == set(CHECKS)
    summary = readers.summarize(path, kind='AUDIO_RUN', resolver=RootResolver([output], base=output))
    assert summary['execution'] == 'COMPLETED'
    assert [row['path'] for row in summary['artifacts'] if row['role'] == 'AUDIO_WAV'] == [str(output / '020_audio/forest_loop.wav')]
    with pytest.raises(ValueError, match='already a loop cut'):
        pipeline.plan(path)


def test_a_track_from_a_run_that_failed_its_checks_can_be_cut(finished):
    run, output = finished
    for name in ('run_manifest.json', '020_audio/bgm_receipt.json'):  # how such runs were recorded before
        record = json.loads((run / name).read_text(encoding='utf-8'))
        (run / name).write_text(json.dumps({**record, 'status': 'FAILED'}))
    assert json.loads(pipeline.cut(run / 'run_manifest.json', output).read_text(encoding='utf-8'))['qa_results'][0]['status'] == 'PASS'


def test_changed_or_missing_tracks_are_refused_before_a_run_exists(finished):
    run, output = finished
    wav = run / '020_audio/forest.wav'
    wav.write_bytes(wav.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='SOURCE_CHANGED'):
        pipeline.cut(run / 'run_manifest.json', output)
    shutil.rmtree(run / '020_audio')
    with pytest.raises(ValueError, match='no finished track'):
        pipeline.cut(run / 'run_manifest.json', output)
    assert not output.exists()


def test_a_failed_cut_is_recorded(finished, monkeypatch):
    run, output = finished
    def refuse(*_):
        raise ValueError('BGM_LOOP_NOT_FOUND: synthetic')
    monkeypatch.setattr(pipeline, 'find_loop', refuse)
    with pytest.raises(ValueError, match='NOT_FOUND'):
        pipeline.cut(run / 'run_manifest.json', output)
    assert json.loads((output / 'run_manifest.json').read_text(encoding='utf-8'))['status'] == 'FAILED'
    assert api.inspect_manifest(output / 'run_manifest.json')['error'].startswith('BGM_LOOP_NOT_FOUND')
