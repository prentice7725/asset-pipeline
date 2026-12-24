"""Pixel64 walk animation offline: reference, selection, pixelization, measurements and delivery (synthetic only)."""
import json

import numpy as np
import pytest
from PIL import Image

from assetpipe.pixel import motion64

COLORS = [(200, 30, 30), (30, 30, 200), (240, 200, 160)]


def _master(tmp_path):
    image = np.full((64, 64, 3), 252, dtype=np.uint8)
    image[12:30, 24:40] = COLORS[0]      # body
    image[30:52, 24:32] = COLORS[1]      # left leg
    image[30:52, 32:40] = COLORS[1]      # right leg
    image[6:12, 28:36] = COLORS[2]       # head
    path = tmp_path / 'master.png'
    Image.fromarray(image, 'RGB').save(path)
    return path


def _video_frame(tmp_path, index, leg_shift, s=12):
    """The master drawn at s-times on white, with the legs moved as a crude walk."""
    frame = np.full((768, 768, 3), 255, dtype=np.uint8)
    frame[12 * s:30 * s, 24 * s:40 * s] = COLORS[0]
    frame[30 * s:52 * s, (24 + leg_shift) * s:(32 + leg_shift) * s] = COLORS[1]
    frame[30 * s:52 * s, (32 - leg_shift) * s:(40 - leg_shift) * s] = COLORS[1]
    frame[6 * s:12 * s, 28 * s:36 * s] = COLORS[2]
    frame[12 * s, 24 * s:40 * s] = (215, 120, 120)   # anti-aliased edge colour not in the palette
    path = tmp_path / 'frames' / f'frame_{index:04d}.png'
    path.parent.mkdir(exist_ok=True)
    Image.fromarray(frame, 'RGB').save(path)
    return path


def test_reference_is_integer_nearest_upscale(tmp_path):
    record = motion64.build_reference(_master(tmp_path), tmp_path / 'ref')
    assert record['scale'] == 12 and record['size'] == [768, 768]
    with Image.open(record['reference']) as image:
        assert image.getpixel((26 * 12 + 5, 20 * 12 + 5)) == COLORS[0]


def test_reference_records_master_background_and_refuses_transparent_master(tmp_path):
    record = motion64.build_reference(_master(tmp_path), tmp_path / 'ref')
    assert record['background_rgb'] == [252, 252, 252] and record['margin'] == 0
    rgba = np.zeros((64, 64, 4), dtype=np.uint8)
    rgba[20:40, 20:40] = (200, 30, 30, 255)
    Image.fromarray(rgba, 'RGBA').save(tmp_path / 'transparent.png')
    with pytest.raises(ValueError, match='REFERENCE_ALPHA'):
        motion64.build_reference(tmp_path / 'transparent.png', tmp_path / 'ref2')


@pytest.mark.parametrize('action', sorted(motion64.ACTIONS))
def test_motion_prompt_follows_ref2va_sections(action):
    prompt = motion64.motion_prompt(action, [255, 255, 255])
    headers = [line for line in prompt.split('\n') if line.endswith(':') and ' ' not in line]
    assert headers == ['subject_definitions:', 'summary:', 'retention_analysis:', 'detailed_description:',
                       'overall_soundscape:', 'non_diegetic_music:']
    assert '<Picture 1>' in prompt and 'Picture 1 ' not in prompt.replace('<Picture 1>', '')
    assert '[reference generation]' in prompt and 'fully_preserved' in prompt and '[Shot 1]' in prompt
    assert 'pure white backdrop' in prompt and 'No dialogue or narration.' in prompt
    assert prompt.endswith('overall_soundscape:\nN/A\n\nnon_diegetic_music:\nN/A')
    # The official guide asks for what should appear, not a ban list.
    assert not any(phrase in prompt.lower() for phrase in ('no glow', 'no particles', 'no motion trails', 'no zoom'))
    rule = motion64.LOOP_RULE if motion64.ACTIONS[action]['loop'] else motion64.ONCE_RULE
    assert rule in prompt


def test_motion_prompt_describes_a_non_white_backdrop_from_the_reference():
    prompt = motion64.motion_prompt('walk', [200, 220, 240])
    assert 'pure white' not in prompt and 'same single colour as the background of <Picture 1>' in prompt
    with pytest.raises(ValueError, match='ACTION'):
        motion64.motion_prompt('run', [255, 255, 255])


def test_video_submit_reads_background_from_older_reference_records(tmp_path, monkeypatch):
    import assetpipe._ported.comfy_bridge.runner as runner
    from pathlib import Path as P
    motion64.build_reference(_master(tmp_path), tmp_path / 'ref')
    path = tmp_path / 'ref/reference.json'
    record = json.loads(path.read_text(encoding='utf-8'))
    del record['background_rgb']
    path.write_text(json.dumps(record), encoding='utf-8')

    def fake_run(config, **kwargs):
        kwargs['output_dir'].mkdir(parents=True)
        (kwargs['output_dir'] / 'a.mp4').write_bytes(b'v')
        return [kwargs['output_dir'] / 'a.mp4']
    monkeypatch.setattr(runner, 'run_workflow', fake_run)

    class Config:
        root = P(__file__).resolve().parents[2]
    run = motion64.submit_video(tmp_path / 'ref', tmp_path / 'v', seed=1, config=Config(), action='idle')
    assert run['background_rgb'] == [252, 252, 252] and 'pure white backdrop' in run['prompt']


def test_selection_rules(tmp_path):
    path = tmp_path / 'selection.json'
    good = {'action': 'walk', 'reviewed_by': 'me', 'source_video_sha256': 'v', 'frames': [1, 4, 7, 10], 'fps': 8}
    path.write_text(json.dumps(good), encoding='utf-8')
    assert motion64.validate_selection(path, 'v')['fps'] == 8
    for change, code in [({'frames': [1, 2, 3]}, 'COUNT'), ({'frames': [4, 1, 7, 10]}, 'ORDER'),
                         ({'reviewed_by': ''}, 'UNREVIEWED'), ({'action': 'run'}, 'ACTION'),
                         ({'durations_ms': [100, 100, 100]}, 'DURATIONS'), ({'durations_ms': [100, 100, 100, 5]}, 'DURATIONS')]:
        path.write_text(json.dumps({**good, **change}), encoding='utf-8')
        with pytest.raises(ValueError, match=code):
            motion64.validate_selection(path, 'v')
    path.write_text(json.dumps(good), encoding='utf-8')
    with pytest.raises(ValueError, match='VIDEO_MISMATCH'):
        motion64.validate_selection(path, 'other')


def test_pixelize_locks_palette_size_and_baseline(tmp_path):
    master = _master(tmp_path)
    frames = [_video_frame(tmp_path, i, shift) for i, shift in enumerate([0, 2, 0, -2])]
    report = motion64.pixelize(frames, master, tmp_path / 'out')
    palette = set(report['master_geometry']['palette'])
    assert len(report['frames']) == 4 and not any(f['clipped'] for f in report['frames'])
    for row in report['frames']:
        rgba = np.asarray(Image.open(row['path']).convert('RGBA'))
        assert rgba.shape == (64, 64, 4) and set(np.unique(rgba[..., 3])) <= {0, 255}
        opaque = rgba[rgba[..., 3] == 255][:, :3]
        assert {'#%02X%02X%02X' % tuple(c) for c in np.unique(opaque, axis=0)} <= palette
    rows = report['measurements']['frames']
    assert all(r['baseline_shift'] == 0 and r['height'] == 46 for r in rows)
    assert rows[0]['palette_usage_l1'] < 0.05 and rows[1]['changed_fraction_vs_previous'] > 0
    assert report['measurements']['rule'] == 'REPORT_ONLY_THRESHOLDS_NOT_SET'


def test_subject_leaving_the_window_is_reported_as_clipped(tmp_path):
    master = _master(tmp_path)
    # Subject at half the reference scale, so the 64px window covers only the middle of the frame.
    frames = [_video_frame(tmp_path, i, 0, s=6) for i in range(3)]
    wide = np.asarray(Image.open(frames[2]).convert('RGB')).copy()
    wide[200:220, 700:760] = COLORS[0]   # something far to the right of the subject
    Image.fromarray(wide, 'RGB').save(frames[2])
    report = motion64.pixelize(frames, master, tmp_path / 'out')
    assert [f['clipped'] for f in report['frames']] == [False, False, True]


def test_build_animation_stops_at_review_with_engine_files(tmp_path, monkeypatch):
    import assetpipe.motion.extractor as extractor
    import assetpipe.pipelines.pixel_static.approval as approval
    import assetpipe.providers.aseprite as aseprite
    master = _master(tmp_path)
    video = tmp_path / 'walk.mp4'
    video.write_bytes(b'video')
    selection = tmp_path / 'selection.json'
    selection.write_text(json.dumps({'action': 'walk', 'reviewed_by': 'me', 'frames': [0, 1, 2, 3], 'fps': 8,
                                     'source_video_sha256': motion64._sha(video)}), encoding='utf-8')
    record = tmp_path / 'approval_record.json'
    record.write_text('{}', encoding='utf-8')

    def decode(_video, output, last):
        output.mkdir(parents=True)
        for i, shift in enumerate([0, 2, 0, -2][:last + 1]):
            path = _video_frame(tmp_path, i, shift)
            path.replace(output / path.name)
        return {'decoded_count': last + 1}

    class Provider:
        def __init__(self, config): pass
        def export(self, frames, output, asset_id, action, duration):
            assert action == 'walk' and duration == 125 and len(frames) == 4
            return {'status': 'PASS', 'master': str(output / 'master.aseprite'), 'pixel_integrity': {'exact_rgba_match': True}}
    monkeypatch.setattr(extractor, 'decode_direct_reference', decode)
    monkeypatch.setattr(approval, 'validate_approval', lambda *a, **k: {})
    monkeypatch.setattr(aseprite, 'AsepriteProvider', Provider)
    manifest = motion64.build_animation(master=master, approval_record=record, video=video, selection_path=selection,
                                        output=tmp_path / 'run', config=None, asset_id='knight64')
    assert manifest['status'] == 'EXPORT_READY_REVIEW_REQUIRED' and manifest['game_ready'] is False
    engine = tmp_path / 'run/050_engine'
    assert {p.name for p in engine.iterdir()} == {'sprites.png', 'walk.tres', 'phaser-atlas.json', 'phaser-animation.json', 'placement.json'}
    placement = json.loads((engine / 'placement.json').read_text(encoding='utf-8'))
    assert placement['source_frame_indices'] == [0, 1, 2, 3] and placement['review_state'] == 'REVIEW_REQUIRED'
    with Image.open(engine / 'sprites.png') as sheet:
        assert sheet.size == (256, 64)
    # Approval pins every delivered file; a later change is caught and a second approval is refused.
    with pytest.raises(ValueError, match='INCOMPLETE'):
        motion64.approve_animation(tmp_path / 'run', reviewed_by='me', reason='ok', aseprite_reviewed=False)
    approved = motion64.approve_animation(tmp_path / 'run', reviewed_by='me', reason='walks', aseprite_reviewed=True)
    assert approved['status'] == 'APPROVED_PIXEL64_ANIMATION' and approved['game_ready'] is False
    assert motion64.validate_animation_approval(tmp_path / 'run')['asset_id'] == 'knight64'
    with pytest.raises(FileExistsError):
        motion64.approve_animation(tmp_path / 'run', reviewed_by='me', reason='again', aseprite_reviewed=True)
    (engine / 'walk.tres').write_text('changed', encoding='utf-8')
    with pytest.raises(ValueError, match='FILE_CHANGED'):
        motion64.validate_animation_approval(tmp_path / 'run')
    # A second build into the same folder is refused rather than overwritten.
    with pytest.raises(FileExistsError):
        motion64.build_animation(master=master, approval_record=record, video=video, selection_path=selection,
                                 output=tmp_path / 'run', config=None, asset_id='knight64')


def test_video_submit_records_one_attempt_and_refuses_reuse(tmp_path, monkeypatch):
    import assetpipe._ported.comfy_bridge.runner as runner
    from pathlib import Path as P
    reference = motion64.build_reference(_master(tmp_path), tmp_path / 'ref')
    calls = []

    def fake_run(config, **kwargs):
        calls.append(kwargs)
        kwargs['output_dir'].mkdir(parents=True)
        video = kwargs['output_dir'] / 'walk.mp4'
        video.write_bytes(b'mp4')
        return [video]
    monkeypatch.setattr(runner, 'run_workflow', fake_run)

    class Config:
        root = P(__file__).resolve().parents[2]
    record = motion64.submit_video(tmp_path / 'ref', tmp_path / 'v1', seed=7, config=Config())
    assert record['status'] == 'COMPLETED' and record['retry'] == 'NONE' and record['seed'] == 7
    assert calls[0]['input_image'] == P(reference['reference']) and calls[0]['workflow_name'] == motion64.VIDEO_WORKFLOW
    with pytest.raises(FileExistsError):
        motion64.submit_video(tmp_path / 'ref', tmp_path / 'v1', seed=7, config=Config())
    monkeypatch.setattr(runner, 'run_workflow', lambda config, **k: (_ for _ in ()).throw(RuntimeError('comfy down')))
    with pytest.raises(RuntimeError):
        motion64.submit_video(tmp_path / 'ref', tmp_path / 'v2', seed=7, config=Config())
    assert json.loads((tmp_path / 'v2/video_run.json').read_text(encoding='utf-8'))['status'] == 'FAILED'
    assert len(calls) == 1


def test_white_detail_inside_the_figure_stays_opaque(tmp_path):
    """Eye whites match the background colour but are enclosed by the figure, so they are not background."""
    master = _master(tmp_path)
    image = np.asarray(Image.open(master).convert('RGB')).copy()
    image[16:18, 30:32] = (250, 250, 250)
    Image.fromarray(image, 'RGB').save(master)
    frames = []
    for i in range(2):
        path = _video_frame(tmp_path, i, 0)
        frame = np.asarray(Image.open(path).convert('RGB')).copy()
        frame[16 * 12:18 * 12, 30 * 12:32 * 12] = (250, 250, 250)
        Image.fromarray(frame, 'RGB').save(path)
        frames.append(path)
    report = motion64.pixelize(frames, master, tmp_path / 'out')
    assert '#FAFAFA' in report['master_geometry']['palette']
    rgba = np.asarray(Image.open(report['frames'][0]['path']).convert('RGBA'))
    assert (rgba[16:18, 30:32, 3] == 255).all() and (rgba[16:18, 30:32, :3] == 250).all()


def test_idle_and_attack_rules(tmp_path):
    path = tmp_path / 'selection.json'
    base = {'reviewed_by': 'me', 'source_video_sha256': 'v', 'fps': 8}
    path.write_text(json.dumps({**base, 'action': 'idle', 'frames': [0, 3, 6, 9]}), encoding='utf-8')
    assert motion64.validate_selection(path, 'v')['action'] == 'idle'
    path.write_text(json.dumps({**base, 'action': 'idle', 'frames': [0, 3, 6, 9, 12]}), encoding='utf-8')
    with pytest.raises(ValueError, match='COUNT'):
        motion64.validate_selection(path, 'v')
    path.write_text(json.dumps({**base, 'action': 'attack', 'frames': [0, 4, 8, 12, 16],
                                'durations_ms': [125, 125, 250, 125, 125]}), encoding='utf-8')
    assert motion64.validate_selection(path, 'v')['durations_ms'][2] == 250
    assert motion64.ACTIONS['attack']['loop'] is False and motion64.ACTIONS['idle']['loop'] is True


def test_attack_engine_files_play_once_with_held_frame(tmp_path):
    from assetpipe.motion.exports import write_engine_resources
    frames = [_master(tmp_path)] * 3
    rects = motion64.pack_sheet(frames, tmp_path / 'sprites.png', [0, 4, 8])
    write_engine_resources(tmp_path, rects, 8.0, action='attack', asset_id='knight64', placement={},
                           loop=False, durations_ms=[125, 250, 125])
    godot = (tmp_path / 'attack.tres').read_text(encoding='utf-8')
    assert '"loop":false' in godot and '"duration":2.0' in godot
    phaser = json.loads((tmp_path / 'phaser-animation.json').read_text(encoding='utf-8'))
    assert phaser['repeat'] == 0 and phaser['frames'][1]['duration'] == 125 and 'duration' not in phaser['frames'][0]


def test_motion_note_is_appended_and_recorded(tmp_path, monkeypatch):
    import assetpipe._ported.comfy_bridge.runner as runner
    from pathlib import Path as P
    motion64.build_reference(_master(tmp_path), tmp_path / 'ref')
    seen = []

    def fake_run(config, **kwargs):
        seen.append(kwargs['prompt'])
        kwargs['output_dir'].mkdir(parents=True)
        (kwargs['output_dir'] / 'a.mp4').write_bytes(b'v')
        return [kwargs['output_dir'] / 'a.mp4']
    monkeypatch.setattr(runner, 'run_workflow', fake_run)

    class Config:
        root = P(__file__).resolve().parents[2]
    record = motion64.submit_video(tmp_path / 'ref', tmp_path / 'v', seed=1, config=Config(), action='attack',
                                   motion_note='draws the sword from the belt with the right hand')
    detailed = seen[0].split('detailed_description:\n')[1].split('\n')[0]
    assert detailed.endswith('Motion detail: draws the sword from the belt with the right hand')
    assert 'The action happens once' in detailed and record['motion_note'].startswith('draws the sword')
    assert record['prompt'] == seen[0] and record['prompt_format'] == motion64.PROMPT_FORMAT
    with pytest.raises(ValueError, match='NOTE'):
        motion64.submit_video(tmp_path / 'ref', tmp_path / 'v2', seed=1, config=Config(), action='attack', motion_note=' ')


def test_cells_outside_the_video_stay_transparent():
    # Window starting one cell above and left of the frame: those rows/columns must be empty,
    # not a smear of the whole frame (a negative slice end used to span almost the full image).
    rgb = np.full((120, 120, 3), 30, dtype=np.uint8)
    subject = np.zeros((120, 120), dtype=bool)
    subject[20:110, 20:100] = True
    colors = np.array([[30, 30, 30]], dtype=np.uint8)
    rgba = motion64._downsample(rgb, subject, (-1, -1, 11, 11), 0.1, colors)
    assert not rgba[0, :, 3].any() and not rgba[:, 0, 3].any()
    assert rgba[5, 5, 3] == 255


def test_master_lock_pastes_the_master_region_at_the_best_offset(tmp_path):
    master = _master(tmp_path)
    source = motion64._master_rgba(master)
    frame = np.roll(source, 2, axis=0).copy()          # whole figure bobbed down 2px
    frame[3:6, 20:24] = [9, 9, 9, 255]                   # redraw noise inside the head area
    path = tmp_path / 'walk_a.png'
    Image.fromarray(frame, 'RGBA').save(path)
    box = [0, 0, source.shape[1], 30]
    report = motion64.lock_to_master([path], master, tmp_path / 'lock', boxes=[box], max_shift=[2, 3])
    region = report['frames'][0]['regions'][0]
    assert region['offset'] == [0, 2] and region['replaced_pixels'] > 0
    out = np.asarray(Image.open(report['frames'][0]['path']).convert('RGBA'))
    assert np.array_equal(out[2:32], source[0:30])      # the master head, moved with the bob
    assert np.array_equal(out[32:], frame[32:])         # moving parts below the box are untouched


def test_master_lock_keeps_a_moving_part_entering_the_box(tmp_path):
    master = _master(tmp_path)
    source = motion64._master_rgba(master)
    frame = source.copy()
    frame[20:40, 50:52] = [9, 9, 9, 255]                 # a mace shaft rising from below into the box
    frame[2:4, 10:12] = [9, 9, 9, 255]                   # isolated redraw fuzz inside the box
    path = tmp_path / 'walk_a.png'
    Image.fromarray(frame, 'RGBA').save(path)
    report = motion64.lock_to_master([path], master, tmp_path / 'lock', boxes=[[0, 0, 64, 30]], max_shift=[0, 0])
    out = np.asarray(Image.open(report['frames'][0]['path']).convert('RGBA'))
    assert (out[20:30, 50:52, 3] == 255).all()           # shaft kept inside the box
    assert (out[2:4, 10:12, 3] == 0).all()               # fuzz cleared


def test_selection_lock_is_validated(tmp_path):
    def sel(lock):
        p = tmp_path / 'sel.json'
        p.write_text(json.dumps({'action': 'walk', 'frames': [1, 2, 3, 4], 'reviewed_by': 'x',
                                 'source_video_sha256': 'v', 'master_lock': lock}), encoding='utf-8')
        return motion64.validate_selection(p, 'v')
    assert sel({'boxes': [[1, 0, 10, 8]]})['master_lock'] == {'boxes': [[1, 0, 10, 8]], 'max_shift': [3, 6]}
    for bad in ({'boxes': []}, {'boxes': [[5, 0, 5, 8]]}, {'boxes': [[0, 0, 4, 4]], 'max_shift': [9, 1]}, [1]):
        with pytest.raises(ValueError, match='LOCK'):
            sel(bad)


BEIGE = (211, 199, 179)


def _bowed_master(tmp_path, shift=0, background=BEIGE):
    """A figure whose legs and ground shadow enclose a patch of background, 64px."""
    image = np.full((64, 64, 3), background, dtype=np.uint8)
    image[10:30, 20:44] = COLORS[0]
    image[30:52, 20 + shift:26 + shift] = COLORS[1]
    image[30:52, 38 - shift:44 - shift] = COLORS[1]
    image[52:55, 16:48] = (90, 70, 60)
    path = tmp_path / f'bowed{shift}.png'
    Image.fromarray(image, 'RGB').save(path)
    return path


def _big(path, out, size=768):
    with Image.open(path) as image:
        image.convert('RGB').resize((size, size), Image.NEAREST).save(out)
    return out


def test_enclosed_background_is_reported_on_the_master_backdrop(tmp_path):
    master = _bowed_master(tmp_path)
    frames = [_big(master, tmp_path / 'frame_0000.png'), _big(_bowed_master(tmp_path, 2), tmp_path / 'frame_0001.png')]
    report = motion64.pixelize(frames, master, tmp_path / 'out')
    assert report['transform']['key_backdrop'] is None
    first, second = (f['enclosed_background'] for f in report['frames'])
    assert [r['pixels'] for r in first] == [22 * 12] and first[0]['bbox_xyxy'] == [26, 30, 38, 52]
    assert [r['pixels'] for r in second] == [22 * 8]


def test_enclosed_background_is_reported_when_the_master_has_no_such_colour(tmp_path):
    # The gap only opens during the motion, so it snaps to another palette colour and cannot be found in the output.
    master = _master(tmp_path)
    path = _video_frame(tmp_path, 0, 0)
    frame = np.asarray(Image.open(path)).copy()
    frame[16 * 12:20 * 12, 28 * 12:33 * 12] = 255
    Image.fromarray(frame).save(path)
    report = motion64.pixelize([path], master, tmp_path / 'out')
    assert [r['pixels'] for r in report['frames'][0]['enclosed_background']] == [20]


def test_key_backdrop_reference_clears_only_seeded_holes(tmp_path):
    master = _bowed_master(tmp_path)
    kept = motion64.build_reference(master, tmp_path / 'kept', backdrop='auto')
    assert kept['backdrop'] in motion64.KEY_COLORS and [r['pixels'] for r in kept['enclosed_background']] == [264]
    record = motion64.build_reference(master, tmp_path / 'ref', backdrop='magenta', holes=[(30, 40)])
    assert record['background_rgb'] == [255, 0, 255] and record['enclosed_background'] == []
    with Image.open(record['reference']) as image:
        assert image.getpixel((0, 0)) == image.getpixel((30 * 12, 40 * 12)) == (255, 0, 255)
        assert image.getpixel((30 * 12, 20 * 12)) == COLORS[0]
    assert 'pure magenta backdrop' in motion64.motion_prompt('walk', record['background_rgb'])
    with pytest.raises(ValueError, match='HOLE_SEED'):
        motion64.build_reference(master, tmp_path / 'bad', backdrop='magenta', holes=[(30, 20)])
    with pytest.raises(ValueError, match='HOLE_NEEDS_KEY'):
        motion64.build_reference(master, tmp_path / 'bad', holes=[(30, 40)])
    with pytest.raises(ValueError, match='PIXEL64_MOTION_BACKDROP:'):
        motion64.build_reference(master, tmp_path / 'bad', backdrop='pink')
    assert not (tmp_path / 'bad').exists()


def test_key_close_to_a_master_colour_is_refused(tmp_path):
    image = np.full((64, 64, 3), 252, dtype=np.uint8)
    image[20:40, 20:40] = (230, 40, 220)
    Image.fromarray(image, 'RGB').save(tmp_path / 'pink.png')
    with pytest.raises(ValueError, match='BACKDROP_CONFLICT'):
        motion64.build_reference(tmp_path / 'pink.png', tmp_path / 'ref', backdrop='magenta')
    assert motion64.build_reference(tmp_path / 'pink.png', tmp_path / 'ref', backdrop='auto')['backdrop'] == 'green'


def test_key_backdrop_makes_the_gap_between_the_legs_transparent(tmp_path):
    master = _bowed_master(tmp_path)
    keyed = _bowed_master(tmp_path, 1, background=(240, 14, 236))     # the video model's magenta is a little off
    report = motion64.pixelize([_big(keyed, tmp_path / 'frame_0000.png')], master, tmp_path / 'out')
    assert report['transform']['key_backdrop'] == 'magenta' and report['frames'][0]['enclosed_background'] == []
    rgba = np.asarray(Image.open(report['frames'][0]['path']))
    assert not rgba[30:52, 27:37, 3].any() and (rgba[30:52, 21:27, 3] == 255).all()
    assert tuple(rgba[20, 30, :3]) == COLORS[0]


def _clip(tmp_path, period, total=56):
    """A walk: two legs of different colours swing in opposite phase, one full stride every ``period`` frames."""
    folder = tmp_path / f'clip{period}'
    folder.mkdir()
    for t in range(total):
        swing = round(80 * np.sin(2 * np.pi * t / period)) if period else t * 3
        frame = np.full((384, 384, 3), 255, dtype=np.uint8)
        frame[250:350, 170 - swing:200 - swing] = (30, 30, 200)
        frame[250:350, 170 + swing:200 + swing] = (200, 30, 30)
        frame[60:250, 150:220] = (90, 90, 90)
        Image.fromarray(frame).save(folder / f'frame_{t:04d}.png')
    return folder


def test_cycle_suggestion_finds_the_full_stride(tmp_path):
    found = motion64.suggest_cycle(_clip(tmp_path, 24))
    assert found['status'] == 'SUGGESTED' and found['length'] == 24 and found['review'] == 'HUMAN_REQUIRED'
    frames = found['frames']['8']
    assert [b - a for a, b in zip(frames, frames[1:])] == [3] * 7 and frames[-1] < 56
    assert set(found['frames']) == {'4', '6', '8'}


def test_cycle_suggestion_says_when_there_is_no_loop(tmp_path):
    found = motion64.suggest_cycle(_clip(tmp_path, 0, total=30))
    assert found['status'] == 'NO_CLEAR_CYCLE' and 'frames' not in found
    with pytest.raises(ValueError, match='CYCLE_ACTION'):
        motion64.suggest_cycle(tmp_path / 'clip0', 'attack')
