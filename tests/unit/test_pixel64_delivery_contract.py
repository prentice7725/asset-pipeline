"""E5: Factory motion and Pixel64 animation results. Synthetic frames and local codecs only; zero generation."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from assetpipe.manifests import write
from assetpipe.motion.exports import read_engine_resources, write_engine_resources
from assetpipe.paths import RootResolver
from assetpipe.pixel import motion64
from assetpipe.results import classify, load_cases, validate_result
from assetpipe.results.motion import read_motion64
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
    assert sorted(CASES) == ['attack_loops']
    row = CASES['attack_loops']
    expect('attack_loops', classify(row['raw_status'], 'PIXEL_ANIMATION', row['evidence']))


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

    def make(action='walk', frames=(0, 1, 2, 3), adopted=False, **selection):
        master = _master(tmp_path)
        video = tmp_path / f'{action}.mp4'
        video.write_bytes(b'video')
        chosen = tmp_path / 'selection.json'
        chosen.write_text(json.dumps({'action': action, 'reviewed_by': 'me', 'frames': list(frames), 'fps': 8,
                                      'source_video_sha256': motion64._sha(video), **selection}), encoding='utf-8')
        if adopted:
            from assetpipe import adoption
            entry = adoption.decide(tmp_path / 'adoptions.jsonl', master, 'ADOPTED', reason='master reads well')
            basis = {'approval_record': None, 'adoption': entry}
        else:
            record = tmp_path / 'approval_record.json'
            record.write_text('{}', encoding='utf-8')
            basis = {'approval_record': record}
        motion64.build_animation(master=master, video=video, selection_path=chosen,
                                 output=tmp_path / 'run', config=None, asset_id='knight64', **basis)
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
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'PASS')
    assert result['dispatch'] == 'NOT_APPLICABLE' and result['game_ready'] is False
    roles = [row['role'] for row in result['artifacts']]
    assert roles == ['FRAME'] * len(frames) + ['SHEET', 'GODOT', 'PHASER', 'TIMING', 'REPORT']
    assert {row['usage'] for row in result['artifacts']} == {'CANDIDATE'}
    assert {row['bundle_id'] for row in result['artifacts']} == {f'knight64:{action}'}
    seen = motion64.inspect_animation(run)
    assert seen['problems'] == [] and seen['loop'] is loop and seen['total_ms'] == 125 * len(frames)
    assert seen['engine']['source_frame_indices'] == list(frames) and seen['engine']['pivot'] == [32, 64]
    assert snapshot(run) == before


def test_attack_exported_as_a_loop_is_reported_and_left_to_the_user(build):
    run = build('attack', (0, 1, 2, 3), durations_ms=[100, 100, 300, 100])
    assert summary(run)['review'] == 'CANDIDATE'
    assert motion64.inspect_animation(run)['total_ms'] == 600
    rewrite_engine(run, loop=True)
    result = summary(run)
    expect('attack_loops', result)
    assert result['technical_qa'] == 'FAIL' and result['artifacts']


def test_walk_exported_to_play_once_is_reported(build):
    run = build('walk')
    rewrite_engine(run, loop=False)
    result = summary(run)
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'FAIL')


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
    assert result['review'] == 'CANDIDATE'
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


def test_only_a_valid_animation_approval_adopts_the_bundle(build):
    run = build('walk')
    motion64.approve_animation(run, reviewed_by='me', reason='walks', aseprite_reviewed=True)
    approved = read(run / 'animation_approval.json')
    result = summary(run)
    assert (result['review'], result['next_actions'], result['game_ready']) == ('ADOPTED', ['USE'], True)
    assert {row['usage'] for row in result['artifacts']} == {'ADOPTED'}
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
    assert summary(run)['technical_qa'] == 'FAIL'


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


def test_a_ledger_adopted_master_needs_no_static_approval_record(build, tmp_path):
    run = build('walk', adopted=True)
    manifest = read(run / 'animation_manifest.json')
    assert manifest['approval_record'] is None and manifest['adoption']['sha256'] == manifest['master_sha256']
    assert summary(run)['review'] == 'CANDIDATE'
    motion64.approve_animation(run, reviewed_by='me', reason='walks', aseprite_reviewed=True)
    assert motion64.validate_animation_approval(run)['static_approval_record'] is None
    assert summary(run)['review'] == 'ADOPTED'
    Image.new('RGB', (64, 64), 'white').save(run.parent / 'master.png')  # the adopted master changes
    assert summary(run)['blocked_reason']['code'] == 'SOURCE_TAMPERED'


def test_a_master_without_adoption_is_refused(tmp_path):
    master = _master(tmp_path)
    for adoption in (None, {'decision': 'REJECTED', 'sha256': motion64._sha(master)},
                     {'decision': 'ADOPTED', 'sha256': '0' * 64}):
        with pytest.raises(ValueError, match='PIXEL64_MOTION_MASTER_NOT_ADOPTED'):
            motion64.check_master(master, None, adoption)
