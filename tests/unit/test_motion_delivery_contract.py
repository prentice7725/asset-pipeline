"""E5: Factory motion and Pixel64 animation results. Synthetic frames and local codecs only; zero generation."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from assetpipe.factory.motion import reuse_stage, stage_key
from assetpipe.factory.provenance import fingerprint
from assetpipe.manifests import write
from assetpipe.motion.exports import read_engine_resources, write_engine_resources
from assetpipe.paths import RootResolver
from assetpipe.pixel import motion64
from assetpipe.results import classify, load_cases, validate_result
from assetpipe.results.motion import read_motion64, read_motion_job
from tests.unit.test_motion_package import case, factory_job  # noqa: F401  (pytest fixture)
from tests.unit.test_pixel64_motion import _master, _video_frame

ROOT = Path(__file__).resolve().parents[2]
CASES = {row['id']: row for row in load_cases(ROOT / 'docs/factory/asset-engine/cases.json', owner='E5')['engine']}
SHIFTS = [0, 2, 0, -2, 1, -1, 2, 0]


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def snapshot(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).rglob('*')) if p.is_file()}


def expect(case_id, result):
    validate_result(result)
    want = CASES[case_id]['expect']
    assert (result['execution'], result['review'], result['next_actions'][0], result['game_ready']) == (
        want['execution'], want['review'], want['action'], want['game_ready'])
    assert result['engine_status'] == CASES[case_id]['raw_status']


def test_cases_are_classified_as_documented():
    assert sorted(CASES) == ['attack_loops', 'motion_candidate']
    for case_id, output_class in (('attack_loops', 'PIXEL_ANIMATION'), ('motion_candidate', 'NONPIXEL_ANIMATION')):
        row = CASES[case_id]
        expect(case_id, classify(row['raw_status'], output_class, row['evidence']))


@pytest.fixture
def build(tmp_path, monkeypatch):
    import assetpipe.motion.extractor as extractor
    import assetpipe.pipelines.pixel_static.approval as approval
    import assetpipe.providers.aseprite as aseprite

    def decode(_video, output, last):
        output.mkdir(parents=True)
        for i in range(last + 1):
            path = _video_frame(tmp_path, i, SHIFTS[i])
            path.replace(output / path.name)
        return {'decoded_count': last + 1}

    class Provider:
        def __init__(self, config): pass

        def export(self, frames, output, asset_id, action, duration):
            return {'status': 'PASS', 'master': str(output / 'master.aseprite'), 'pixel_integrity': {'exact_rgba_match': True}}
    monkeypatch.setattr(extractor, 'decode_direct_reference', decode)
    monkeypatch.setattr(approval, 'validate_approval', lambda *a, **k: {})
    monkeypatch.setattr(aseprite, 'AsepriteProvider', Provider)

    def make(action='walk', frames=(0, 1, 2, 3), **selection):
        master = _master(tmp_path)
        video = tmp_path / f'{action}.mp4'
        video.write_bytes(b'video')
        chosen = tmp_path / 'selection.json'
        chosen.write_text(json.dumps({'action': action, 'reviewed_by': 'me', 'frames': list(frames), 'fps': 8,
                                      'source_video_sha256': motion64._sha(video), **selection}), encoding='utf-8')
        record = tmp_path / 'approval_record.json'
        record.write_text('{}', encoding='utf-8')
        motion64.build_animation(master=master, approval_record=record, video=video, selection_path=chosen,
                                 output=tmp_path / 'run', config=None, asset_id='knight64')
        return tmp_path / 'run'
    return make


def summary(run, **kwargs):
    root = run.parent
    return read_motion64(run / 'animation_manifest.json', resolver=RootResolver([root], base=root), **kwargs)


def rewrite_engine(run, **changes):
    """Write the engine files again the way a wrong exporter would."""
    manifest = read(run / 'animation_manifest.json')
    engine = run / '050_engine'
    placement = read(engine / 'placement.json')
    width, height = placement['frame_size']
    rects = [{'rect': [i * width, 0, width, height], 'pivot': placement['source_pivot'], 'original_source_frame_index': s}
             for i, s in enumerate(placement['source_frame_indices'])]
    options = {'loop': manifest['loop'], 'durations_ms': manifest['durations_ms'], 'fps': float(manifest['fps']),
               'rects': rects, **changes}
    write_engine_resources(engine, options['rects'], options['fps'], action=manifest['action'], asset_id='knight64',
                           loop=options['loop'], durations_ms=options['durations_ms'],
                           placement={'animation_manifest': str(run / 'animation_manifest.json')})


@pytest.mark.parametrize('action,frames,loop', [('walk', (0, 1, 2, 3), True), ('idle', (0, 2, 4, 6), True),
                                                ('attack', (0, 1, 2, 3, 5), False)])
def test_each_action_is_a_candidate_bundle_read_back_from_the_files(build, action, frames, loop):
    run = build(action, frames)
    before = snapshot(run)
    result = summary(run)
    validate_result(result)
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'HUMAN_REQUIRED', 'PASS')
    assert result['dispatch'] == 'NOT_APPLICABLE' and result['game_ready'] is False
    roles = [row['role'] for row in result['artifacts']]
    assert roles == ['FRAME'] * len(frames) + ['SHEET', 'GODOT', 'PHASER', 'TIMING', 'REPORT']
    assert {row['usage'] for row in result['artifacts']} == {'CANDIDATE'}
    assert {row['bundle_id'] for row in result['artifacts']} == {f'knight64:{action}'}
    seen = motion64.inspect_animation(run)
    assert seen['problems'] == [] and seen['loop'] is loop and seen['total_ms'] == 125 * len(frames)
    assert seen['engine']['source_frame_indices'] == list(frames) and seen['engine']['pivot'] == [32, 64]
    assert snapshot(run) == before


def test_attack_exported_as_a_loop_fails_the_final_gate(build):
    run = build('attack', (0, 1, 2, 3), durations_ms=[100, 100, 300, 100])
    assert summary(run)['review'] == 'HUMAN_REQUIRED'
    assert motion64.inspect_animation(run)['total_ms'] == 600
    rewrite_engine(run, loop=True)
    result = summary(run)
    expect('attack_loops', result)
    assert result['blocked_reason']['code'] == 'FINAL_GATE_FAILED' and result['artifacts'] == []


def test_walk_exported_to_play_once_fails_the_final_gate(build):
    run = build('walk')
    rewrite_engine(run, loop=False)
    result = summary(run)
    assert (result['execution'], result['blocked_reason']['code']) == ('FAILED', 'FINAL_GATE_FAILED')


@pytest.mark.parametrize('damage,code', [
    ('timing', 'BUNDLE_INVALID'), ('indices', 'BUNDLE_INVALID'), ('pivot', 'BUNDLE_INVALID'),
    ('sheet_pixels', 'BUNDLE_INVALID'), ('sheet_size', 'OUTPUT_DAMAGED'), ('phaser_order', 'OUTPUT_DAMAGED'),
    ('frame', 'OUTPUT_DAMAGED'), ('missing', 'OUTPUT_DAMAGED'), ('master', 'SOURCE_TAMPERED')])
def test_files_that_disagree_with_the_manifest_block_the_bundle(build, damage, code):
    run = build('walk')
    engine = run / '050_engine'
    if damage == 'timing':
        rewrite_engine(run, durations_ms=[125, 125, 400, 125])
    elif damage == 'indices':
        placement = read(engine / 'placement.json')
        placement['source_frame_indices'] = [0, 1, 3, 2]
        write(engine / 'placement.json', placement)
    elif damage == 'pivot':
        placement = read(engine / 'placement.json')
        placement['source_pivot'] = [0, 0]
        placement['godot']['offset'] = [0, 0]
        placement['phaser']['origin'] = [0.0, 0.0]
        write(engine / 'placement.json', placement)
    elif damage == 'sheet_pixels':
        with Image.open(engine / 'sprites.png') as image:
            sheet = image.convert('RGBA')
        sheet.putpixel((70, 20), (1, 2, 3, 255))
        sheet.save(engine / 'sprites.png')
    elif damage == 'sheet_size':
        Image.new('RGBA', (128, 64)).save(engine / 'sprites.png')
    elif damage == 'phaser_order':
        animation = read(engine / 'phaser-animation.json')
        animation['frames'].reverse()
        write(engine / 'phaser-animation.json', animation)
    elif damage == 'frame':
        frame = Path(read(run / '020_pixel64/pixelize_report.json')['frames'][1]['path'])
        Image.new('RGBA', (64, 64), (9, 9, 9, 255)).save(frame)
    elif damage == 'missing':
        (engine / 'walk.tres').unlink()
    else:
        Image.new('RGB', (64, 64), 'white').save(run.parent / 'master.png')
    result = summary(run)
    validate_result(result)
    assert (result['execution'], result['review'], result['blocked_reason']['code']) == ('BLOCKED', 'NOT_ELIGIBLE', code)
    assert result['artifacts'] == [] and result['game_ready'] is False


def test_master_lock_bundle_uses_the_locked_frames_not_the_frames_that_went_in(build):
    run = build('walk', master_lock={'boxes': [[28, 6, 36, 12]], 'max_shift': [3, 6]})
    result = summary(run)
    assert result['review'] == 'HUMAN_REQUIRED'
    frames = [row for row in result['artifacts'] if row['role'] == 'FRAME']
    assert len(frames) == 4 and all(Path(row['path']).parent.name == '025_master_lock' for row in frames)
    with Image.open(run / '050_engine/sprites.png') as image:
        sheet = np.asarray(image.convert('RGBA'))
    for i, row in enumerate(frames):
        with Image.open(row['path']) as image:
            assert np.array_equal(sheet[:, i * 64:(i + 1) * 64], np.asarray(image.convert('RGBA')))
    # A locked frame replaced after the build no longer matches its recorded hash.
    Image.new('RGBA', (64, 64), (9, 9, 9, 255)).save(frames[2]['path'])
    assert summary(run)['blocked_reason']['code'] == 'OUTPUT_DAMAGED'


def test_only_a_valid_animation_approval_approves_the_bundle(build):
    run = build('walk')
    motion64.approve_animation(run, reviewed_by='me', reason='walks', aseprite_reviewed=True)
    approved = read(run / 'animation_approval.json')
    result = summary(run)
    assert (result['review'], result['next_actions'], result['game_ready']) == ('APPROVED_FOR_SCOPE', ['CHECK_TARGET_IMPORT'], False)
    assert {row['usage'] for row in result['artifacts']} == {'APPROVED_FOR_SCOPE'}
    assert summary(run, role='SHEET')['artifacts'][0]['role'] == 'SHEET'
    assert summary(run, role='FRAME')['blocked_reason']['code'] == 'AMBIGUOUS_ARTIFACT'
    assert read(run / 'animation_approval.json') == approved
    (run / '040_aseprite').mkdir(exist_ok=True)
    record = read(run / 'animation_approval.json')
    record['status'] = 'APPROVED'
    write(run / 'animation_approval.json', record)
    result = summary(run)
    assert (result['execution'], result['blocked_reason']['code']) == ('BLOCKED', 'INVALID_APPROVAL')


def test_unfinished_and_failed_builds_expose_nothing(build):
    run = build('walk')
    manifest = read(run / 'animation_manifest.json')
    write(run / 'animation_manifest.json', {**manifest, 'status': 'RUNNING'})
    result = summary(run)
    assert (result['execution'], result['next_actions'], result['artifacts']) == ('UNKNOWN', ['RECONCILE_ONLY'], [])
    write(run / 'animation_manifest.json', {**manifest, 'status': 'FAILED', 'error': 'C:/secret/path failed'})
    result = summary(run)
    assert (result['execution'], result['artifacts']) == ('FAILED', []) and 'secret' not in json.dumps(result)
    manifest['steps'][-1]['status'] = 'FAIL'
    write(run / 'animation_manifest.json', manifest)
    assert summary(run)['blocked_reason']['code'] == 'FINAL_GATE_FAILED'


def test_engine_files_round_trip_and_reject_disagreement(tmp_path):
    Image.new('RGBA', (192, 64)).save(tmp_path / 'sprites.png')
    frames = [{'rect': [i * 64, 0, 64, 64], 'pivot': [32, 64], 'original_source_frame_index': s}
              for i, s in enumerate([4, 7, 9])]
    write_engine_resources(tmp_path, frames, 8.0, action='attack', asset_id='knight', loop=False,
                           durations_ms=[125, 300, 125], placement={})
    seen = read_engine_resources(tmp_path, action='attack', asset_id='knight')
    assert (seen['loop'], seen['durations_ms'], seen['total_ms'], seen['source_frame_indices']) == (
        False, [125, 300, 125], 550, [4, 7, 9])
    assert seen['rects'] == [f['rect'] for f in frames] and seen['sheet_size'] == [192, 64]
    with pytest.raises(ValueError, match='MOTION_EXPORT_MISMATCH'):
        read_engine_resources(tmp_path, action='walk', asset_id='knight')
    animation = read(tmp_path / 'phaser-animation.json')
    write(tmp_path / 'phaser-animation.json', {**animation, 'repeat': -1})
    with pytest.raises(ValueError, match='MOTION_EXPORT_MISMATCH: loop'):
        read_engine_resources(tmp_path, action='attack', asset_id='knight')
    write(tmp_path / 'phaser-animation.json', animation)
    godot = (tmp_path / 'attack.tres').read_text(encoding='utf-8')
    (tmp_path / 'attack.tres').write_text(godot.replace('Rect2(64, 0, 64, 64)', 'Rect2(160, 0, 64, 64)'), encoding='utf-8')
    with pytest.raises(ValueError, match='MOTION_EXPORT_MISMATCH'):
        read_engine_resources(tmp_path, action='attack', asset_id='knight')


def job_run(case):
    from assetpipe.factory.motion import plan_job, run_job
    root, _, _, output, _ = case
    job, _ = factory_job(case)
    plan = plan_job(job, root)
    return root, output, run_job(job, plan['plan_sha256'], output, root), plan


def job_summary(root, receipt, **kwargs):
    return read_motion_job(receipt, resolver=RootResolver([root], base=root), **kwargs)


def test_factory_motion_job_is_a_candidate_with_import_not_run(case, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Reading a result must never call a provider')
    monkeypatch.setattr('assetpipe.providers.video.executor.execute_prepared', forbidden)
    root, output, receipt, plan = job_run(case)
    before = snapshot(root)
    result = job_summary(root, receipt, plan_sha256=plan['plan_sha256'])
    expect('motion_candidate', result)
    assert result['dispatch'] == 'NOT_SENT' and result['technical_qa'] in ('NOT_RUN', 'UNKNOWN')
    assert [row['role'] for row in result['artifacts']] == ['SHEET', 'GODOT', 'PHASER', 'TIMING', 'REPORT']
    assert {row['usage'] for row in result['artifacts']} == {'CANDIDATE'}
    assert all(Path(row['path']).parent == output / 'exports' for row in result['artifacts'])
    assert job_summary(root, receipt, role='GODOT')['artifacts'][0]['path'].endswith('test.tres')
    assert snapshot(root) == before
    # The plan hash the caller expects is a different value from the receipt hash.
    other = job_summary(root, receipt, plan_sha256=fingerprint(receipt))
    assert (other['execution'], other['blocked_reason']) == (
        'BLOCKED', {**other['blocked_reason'], 'code': 'HASH_MISMATCH', 'stage': 'PLAN'})
    assert other['artifacts'] == []


@pytest.mark.parametrize('damage,code', [('export', 'OUTPUT_DAMAGED'), ('extra', 'OUTPUT_DAMAGED'),
                                         ('source', 'SOURCE_TAMPERED')])
def test_a_job_the_existing_inspection_rejects_stays_blocked(case, damage, code):
    root, output, receipt, _ = job_run(case)
    if damage == 'export':
        (output / 'exports/test.tres').write_text('changed', encoding='utf-8')
    elif damage == 'extra':
        (output / 'exports/extra.png').write_bytes(b'x')
    else:
        Image.new('RGB', (64, 64), 'red').save(root / 'input/00.png')
    result = job_summary(root, receipt)
    validate_result(result)
    assert (result['execution'], result['blocked_reason']['code'], result['artifacts']) == ('BLOCKED', code, [])


def test_failed_and_started_receipts_are_not_candidates(case):
    root, output, receipt, _ = job_run(case)
    data = read(receipt)
    write(receipt, {**data, 'status': 'FAILED', 'error': 'DECODE_FAILED C:/private'})
    result = job_summary(root, receipt)
    assert (result['execution'], result['review'], result['artifacts']) == ('FAILED', 'NOT_ELIGIBLE', [])
    assert 'private' not in json.dumps(result)
    write(receipt, {**data, 'status': 'STARTED'})
    result = job_summary(root, receipt)
    assert (result['execution'], result['next_actions']) == ('UNKNOWN', ['RECONCILE_ONLY'])


A, B, C = 'a' * 64, 'b' * 64, 'c' * 64


def key(stage='FRAMES', **changes):
    options = {'inputs': [{'role': 'VIDEO', 'sha256': A}, {'role': 'RECIPE', 'sha256': B}],
               'settings': {'fps': 8, 'alpha': 'EDGE'}, 'implementation': C, 'tools': {'ffmpeg': '7.1'}, **changes}
    return stage_key(stage, **options)


def test_stage_key_is_a_sorted_json_sha256_and_depends_on_every_part():
    expected = hashlib.sha256(json.dumps(
        {'stage': 'FRAMES', 'inputs': [{'role': 'VIDEO', 'sha256': A}, {'role': 'RECIPE', 'sha256': B}],
         'settings': {'fps': 8, 'alpha': 'EDGE'}, 'implementation': C, 'tools': {'ffmpeg': '7.1'}, 'target': None},
        sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
    assert key() == expected == key(settings={'alpha': 'EDGE', 'fps': 8})
    different = [key(inputs=[{'role': 'RECIPE', 'sha256': B}, {'role': 'VIDEO', 'sha256': A}]),
                 key(inputs=[{'role': 'VIDEO', 'sha256': B}, {'role': 'RECIPE', 'sha256': A}]),
                 key(settings={'fps': 12, 'alpha': 'EDGE'}), key(implementation=A), key(tools={'ffmpeg': '7.0'}),
                 key('CONVERT'), key('ENGINE', target='GODOT'), key('ENGINE', target='PHASER')]
    assert len({key(), *different}) == len(different) + 1


@pytest.mark.parametrize('changes', [
    {'tools': {'ffmpeg': 'UNKNOWN'}}, {'tools': {'ffmpeg': ''}}, {'tools': {}}, {'tools': {'ffmpeg': None}},
    {'inputs': []}, {'inputs': [{'role': 'VIDEO', 'sha256': 'short'}]}, {'implementation': 'unknown'},
    {'target': 'GODOT'}, {'settings': None}])
def test_stage_key_refuses_unknown_versions_and_malformed_parts(changes):
    with pytest.raises(ValueError, match='FACTORY_MOTION_REUSE'):
        key(**changes)
    with pytest.raises(ValueError, match='FACTORY_MOTION_REUSE_TARGET'):
        key('ENGINE')
    with pytest.raises(ValueError, match='FACTORY_MOTION_REUSE_STAGE'):
        key('VIDEO')


def test_stage_reuse_copies_verified_outputs_into_a_new_folder_only(tmp_path):
    source = tmp_path / 'workspace/old/frames'
    source.mkdir(parents=True)
    for name in ('frame_0000.png', 'frame_0001.png'):
        Image.new('RGBA', (8, 8), (1, 2, 3, 255)).save(source / name)
    (source / 'frame_0001.png').write_bytes(b'second')
    record = {'key': key(), 'outputs': [{'path': str(p), 'sha256': fingerprint(p)} for p in sorted(source.iterdir())]}
    before = snapshot(source)
    rows = reuse_stage(record, key(), tmp_path / 'workspace/new/frames', tmp_path)
    assert [Path(r['path']).name for r in rows] == ['frame_0000.png', 'frame_0001.png']
    assert [r['sha256'] for r in rows] == [r['sha256'] for r in record['outputs']] and snapshot(source) == before
    # A target-only change keeps the common key; another setting or an unknown stage record does not.
    assert reuse_stage(record, key(settings={'fps': 12, 'alpha': 'EDGE'}), tmp_path / 'workspace/n2', tmp_path) is None
    assert not (tmp_path / 'workspace/n2').exists()
    with pytest.raises(FileExistsError):
        reuse_stage(record, key(), tmp_path / 'workspace/new/frames', tmp_path)
    (source / 'frame_0000.png').write_bytes(b'tampered')
    assert reuse_stage(record, key(), tmp_path / 'workspace/n3', tmp_path) is None
    assert not (tmp_path / 'workspace/n3').exists()
    with pytest.raises(ValueError):
        reuse_stage({**record, 'outputs': [{'path': str(tmp_path.parent / 'x.png'), 'sha256': A}]}, key(),
                    tmp_path.parent / 'outside', tmp_path)
