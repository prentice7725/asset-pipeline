"""E6: SFX/BGM results. Fake rfxgen, fake workflows and synthetic tones only; no listening is simulated as real."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from assetpipe.audio import bgm as bgm_audio
from assetpipe.audio import sfx as sfx_audio
from assetpipe.audio.rfxgen import RfxgenUnavailable
from assetpipe.paths import RootResolver
from assetpipe.providers.base import ProviderUnavailable
from assetpipe.registry import load_registry
from assetpipe.results import load_cases, validate_result
from assetpipe.results.audio import read_audio_run
from tests.unit.test_bgm import box as bgm_box, ffmpeg, save_wav, tone  # noqa: F401  (fixtures)
from tests.unit.test_sfx_operations import box as sfx_box, calibration  # noqa: F401  (fixtures)
from tests.unit.test_sfx_rfxgen import lab, make_rfx  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
CASES = {row['id']: row for row in load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='E6')['engine']}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def snapshot(root):
    return {str(p.relative_to(root)): digest(p) for p in sorted(Path(root).rglob('*')) if p.is_file()}


def expect(case_id, result):
    validate_result(result)
    want = CASES[case_id]['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])
    assert result['engine_status'] == CASES[case_id]['raw_status']


def summary(run, **kwargs):
    return read_audio_run(run / 'run_manifest.json', resolver=RootResolver([run], base=run), **kwargs)


def listen(run, module, outcome, **checks):
    """Write the listening record through the existing explicit human-submission function."""
    review = read(run / '020_audio/listening_review_template.json')
    review.update(listened=True, reviewed_by='SYNTHETIC_TEST', reason='contract fixture, not a real listening',
                  outcome=outcome, checks={key: True for key in review['checks']} | checks)
    return module.record_review(run, review, listened=True)


def roles(result):
    return [(a['role'], a['usage']) for a in result['artifacts']]


# ---- rfxgen synth SFX: .rfx + WAV, no FLAC ---------------------------------------------

def test_synth_wav_awaits_listening_and_never_requires_flac(lab):
    rfx = make_rfx(lab.tmp / 'library/ui_confirm.rfx', seed=4242)
    code, run, manifest = lab.create(rfx)
    assert code == 0
    before = snapshot(run)
    result = summary(run)
    expect('wav_review', result)
    assert roles(result) == [('AUDIO_WAV', 'CANDIDATE'), ('SOURCE', 'REVIEW_ONLY')]
    assert result['artifacts'][1]['sha256'] == digest(rfx)  # the explicit human-made parameters
    assert (result['technical_qa'], result['dispatch']) == ('PASS', 'CONFIRMED')
    assert snapshot(run) == before and len(lab.calls()) == 1
    # No FLAC exists for a synth render, and asking for one is a blocked request, not a fallback.
    asked = summary(run, role='AUDIO_ORIGINAL')
    assert (asked['execution'], asked['blocked_reason']['code']) == ('BLOCKED', 'MISSING_ARTIFACT')
    assert len(lab.calls()) == 1


def test_listening_hold_and_pass_never_become_approval(lab):
    _, run, _ = lab.create(make_rfx(lab.tmp / 'a.rfx'))
    listen(run, sfx_audio, 'HOLD', no_unwanted_noise=False)
    held = summary(run)
    expect('listening_hold', held)
    assert roles(held) == [('SOURCE', 'REVIEW_ONLY'), ('AUDIO_WAV', 'REVIEW_ONLY')] or set(roles(held)) == {
        ('SOURCE', 'REVIEW_ONLY'), ('AUDIO_WAV', 'REVIEW_ONLY')}
    assert held['blocked_reason'] is None

    _, other, _ = lab.create(make_rfx(lab.tmp / 'b.rfx'), 'ui_ok')
    listen(other, sfx_audio, 'PASS')
    listened = summary(other)
    validate_result(listened)
    assert (listened['review'], listened['next_actions'], listened['game_ready']) == (
        'LISTENED', ['REQUEST_HUMAN_REVIEW'], False)
    assert roles(listened)[0] == ('AUDIO_WAV', 'CANDIDATE')
    # A contract test that passes does not turn the provider into a verified, active one.
    workflow = load_registry(lab.root)['sfx_rfxgen']
    assert workflow['status'] == 'EXPERIMENTAL' and workflow.get('selection') == 'explicit_only'

    _, third, _ = lab.create(make_rfx(lab.tmp / 'c.rfx'), 'ui_no')
    listen(third, sfx_audio, 'REJECT', intent_matches=False)
    assert (summary(third)['review'], summary(third)['next_actions']) == ('HOLD', ['INSPECT_FAILURE'])


@pytest.mark.parametrize('change', [{'listened': False}, {'receipt_sha256': '0' * 64}, {'reviewed_by': ' '},
                                    {'game_ready': True}, {'status': 'APPROVED'}, {'asset_id': 'other'},
                                    {'type': 'BGM_LISTENING_REVIEW'}, {'checks': {}}])
def test_only_a_valid_human_record_counts_as_listened(lab, change):
    _, run, _ = lab.create(make_rfx(lab.tmp / 'a.rfx'))
    path = listen(run, sfx_audio, 'PASS')
    path.write_text(json.dumps({**read(path), **change}), encoding='utf-8')
    result = summary(run)
    validate_result(result)
    assert (result['execution'], result['review'], result['artifacts']) == ('UNKNOWN', 'NOT_ELIGIBLE', [])
    assert result['blocked_reason']['code'] == 'INVALID_EVIDENCE'


def test_pass_record_with_a_failed_check_is_not_listened(lab):
    _, run, _ = lab.create(make_rfx(lab.tmp / 'a.rfx'))
    path = listen(run, sfx_audio, 'HOLD', intent_matches=False)
    path.write_text(json.dumps({**read(path), 'status': 'AUDIO_LISTENING_REVIEW_PASS'}), encoding='utf-8')
    assert summary(run)['execution'] == 'UNKNOWN'


def test_missing_rfxgen_is_unavailable_and_nothing_was_sent(lab):
    lab.tool(executable=False)
    code, run, manifest = lab.create(make_rfx(lab.tmp / 'a.rfx'), 'no_tool')
    assert code == 1 and (manifest['status'], manifest['error_code']) == ('UNAVAILABLE', 'RFXGEN_UNAVAILABLE')
    assert not (run / '010_generation').exists() and lab.calls() == []
    result = summary(run)
    expect('missing_rfxgen', result)
    assert result['dispatch'] == CASES['missing_rfxgen']['evidence']['dispatch'] == 'NOT_SENT'
    assert result['artifacts'] == []
    assert issubclass(RfxgenUnavailable, ProviderUnavailable) and issubclass(RfxgenUnavailable, ValueError)


@pytest.mark.parametrize('target', ['wav', 'params'])
def test_one_changed_byte_blocks_the_candidate(lab, target):
    _, run, _ = lab.create(make_rfx(lab.tmp / 'a.rfx'))
    path = run / '010_generation' / ('ui_confirm.wav' if target == 'wav' else 'params.rfx')
    data = bytearray(path.read_bytes())
    data[-1] ^= 1
    path.write_bytes(bytes(data))
    result = summary(run)
    assert (result['execution'], result['review'], result['artifacts']) == ('BLOCKED', 'NOT_ELIGIBLE', [])
    assert result['blocked_reason']['code'] == 'OUTPUT_DAMAGED'


@pytest.mark.parametrize('mode', ['silent', 'long', 'wrong_format', 'nonzero'])
def test_failed_renders_are_failed_with_diagnostics_only(lab, mode):
    lab.tool(mode=mode)
    _, run, manifest = lab.create(make_rfx(lab.tmp / 'a.rfx'), mode)
    result = summary(run)
    validate_result(result)
    assert (result['execution'], result['review'], result['next_actions']) == ('FAILED', 'NOT_ELIGIBLE', ['INSPECT_FAILURE'])
    assert {a['usage'] for a in result['artifacts']} <= {'DIAGNOSTIC'}
    assert len(lab.calls()) == 1  # one attempt; the summary renders nothing again


def test_clipping_is_reported_not_auto_failed_for_sfx(tmp_path):
    # No new automatic rejection: SFX records the clipped fraction and leaves it to listening.
    from assetpipe.pipelines.sfx import analyze_audio
    loud = save_wav(tmp_path / 'loud.wav', np.clip(tone(1) * 10, -32768, 32767))
    report = analyze_audio(loud, 1)
    assert report['status'] == 'PASS' and report['clipped_sample_fraction'] > 0.1
    assert report['listening_review'] == 'REQUIRED'


# ---- generated SFX: FLAC original and WAV are different roles ---------------------------

def test_generated_sfx_distinguishes_flac_and_wav(sfx_box):
    execute, calls, _, _ = sfx_box
    run, _, manifest = execute()
    (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    result = summary(run)
    assert (result['review'], result['next_actions']) == ('LISTENING_REQUIRED', ['REQUEST_LISTENING'])
    assert roles(result) == [('AUDIO_WAV', 'CANDIDATE'), ('AUDIO_ORIGINAL', 'REVIEW_ONLY')]
    assert result['artifacts'][0]['path'].endswith('.wav') and result['artifacts'][1]['path'].endswith('.flac')
    assert result['dispatch'] == 'UNKNOWN'  # this fixture has no execution record; nothing is claimed
    # The original is review material: it cannot be selected as the delivery candidate.
    assert summary(run, role='AUDIO_ORIGINAL')['blocked_reason']['code'] == 'MISSING_ARTIFACT'
    assert len(calls) == 1
    wav = Path(result['artifacts'][0]['path'])
    wav.write_bytes(wav.read_bytes() + b'x')
    assert summary(run)['blocked_reason']['code'] == 'OUTPUT_DAMAGED'


# ---- BGM -------------------------------------------------------------------------------

def test_bgm_candidate_hold_and_tamper(bgm_box):
    execute, calls, _, _ = bgm_box
    run, _, manifest = execute()
    (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    result = summary(run)
    assert (result['execution'], result['review'], result['next_actions']) == (
        'COMPLETED', 'LISTENING_REQUIRED', ['REQUEST_LISTENING'])
    assert roles(result) == [('AUDIO_WAV', 'CANDIDATE'), ('AUDIO_ORIGINAL', 'REVIEW_ONLY')]
    qa = read(run / '020_audio/audio_qa.json')
    assert qa['sample_rate'] and qa['duration_seconds'] == 10 and qa['loop']['status'] == 'PASS'
    assert isinstance(qa['loudness']['integrated_lufs'], float)
    listen(run, bgm_audio, 'HOLD', loop_seam_inaudible=False)
    held = summary(run)
    assert (held['review'], held['next_actions'], held['game_ready']) == ('HOLD', ['INSPECT_FAILURE'], False)
    assert set(roles(held)) == {('AUDIO_WAV', 'REVIEW_ONLY'), ('AUDIO_ORIGINAL', 'REVIEW_ONLY')}
    workflow = load_registry(ROOT)['audio_yue2_bgm']
    assert workflow['status'] == 'EXPERIMENTAL'  # a synthetic tone is not real-generation evidence
    wav = run / '020_audio/forest.wav'
    wav.write_bytes(wav.read_bytes() + b'changed')
    assert summary(run)['execution'] == 'BLOCKED'
    assert [bool(call.get('plan')) for call in calls] == [True, False]  # one score plan, one render


def test_bgm_failures_stay_failed_and_unmeasured_loudness_is_not_zero(bgm_box, tmp_path):
    execute, _, make_source, _ = bgm_box
    make_source(tone(fade=True))  # near-silent loop edge: the seam gate fails
    with pytest.raises(ValueError, match='BGM audio QA failed'):
        execute()
    run = tmp_path / 'fixture_project/forest'
    manifest = read(run / 'run_manifest.json')
    receipt = read(run / '020_audio/bgm_receipt.json')
    assert receipt['status'] == 'FAILED'
    manifest.update(status='FAILED', qa_results=[{'status': 'FAIL'}])
    (run / 'run_manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    result = summary(run)
    assert (result['execution'], result['technical_qa']) == ('FAILED', 'FAIL')
    assert {a['usage'] for a in result['artifacts']} == {'DIAGNOSTIC'}
    silent = bgm_audio.analyze_bgm(save_wav(tmp_path / 'silent.wav', np.zeros(24000 * 10)),
                                   bgm_audio.music_contract({'bgm': {'duration_seconds': 10}}))
    assert silent['status'] == 'FAIL' and 'Silent audio' in silent['reasons']
    assert silent['loudness'] is None  # not measured is recorded as missing, never as 0
    short = bgm_audio.analyze_bgm(save_wav(tmp_path / 'short.wav', tone(4)),
                                  bgm_audio.music_contract({'bgm': {'duration_seconds': 10}}))
    assert 'Duration differs from requested length' in short['reasons']
    clipped = bgm_audio.analyze_bgm(save_wav(tmp_path / 'clip.wav', np.clip(tone(10) * 10, -32768, 32767)),
                                    bgm_audio.music_contract({'bgm': {'duration_seconds': 10}}))
    assert 'Clipped sample fraction exceeds limit' in clipped['reasons']


def test_audio_reader_rejects_other_classes(tmp_path):
    path = tmp_path / 'run_manifest.json'
    path.write_text(json.dumps({'output_class': 'NONPIXEL_IMAGE', 'status': 'FAILED'}), encoding='utf-8')
    with pytest.raises(ValueError):
        read_audio_run(path, resolver=RootResolver([tmp_path], base=tmp_path))
    path.write_text(json.dumps({'output_class': 'SFX', 'status': 'RUNNING'}), encoding='utf-8')
    result = read_audio_run(path, resolver=RootResolver([tmp_path], base=tmp_path))
    assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])
