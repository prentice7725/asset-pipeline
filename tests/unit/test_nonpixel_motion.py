"""Offline NONPIXEL_ANIMATION contract: drawn figures and small FFmpeg clips; ComfyUI is never started."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from assetpipe import adoption, api
from assetpipe.brief import make, validate
from assetpipe.manifests import write
from assetpipe.nonpixel_motion import ACTIONS, frames, motion_prompt, settings
from assetpipe.paths import RootResolver
from assetpipe.pipelines import create, nonpixel_animation
from assetpipe.results.readers import summarize

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = 'nonpixel_motion_h3'
needs_ffmpeg = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='FFmpeg is not installed')


def draw_figure(draw, x, floor, *, leg=0, lift=0, sword=0):
    """A figure 300 px tall standing at x: head, torso, legs, and a sword that can point further out."""
    draw.rectangle([x - 45 - leg, floor - 100, x - 15 - leg, floor - 1 - lift], fill=(40, 50, 60))
    draw.rectangle([x + 15 + leg, floor - 100, x + 45 + leg, floor - 1], fill=(40, 50, 60))
    draw.rectangle([x - 50, floor - 190, x + 50, floor - 95], fill=(120, 30, 20))
    draw.ellipse([x - 60, floor - 300, x + 60, floor - 180], fill=(230, 190, 140))
    draw.rectangle([x + 50, floor - 150, x + 70 + sword, floor - 138], fill=(150, 160, 170))


def character(path, *, mode='alpha', background=(255, 255, 255)):
    image = Image.new('RGBA', (400, 400), (0, 0, 0, 0) if mode == 'alpha' else (*background, 255))
    draw_figure(ImageDraw.Draw(image), 200, 380)
    image.save(path)
    return path


def brief(reference, **motion):
    value = make(asset_id='swordsman', output_class='NONPIXEL_ANIMATION', prompt='a swordsman', reference=reference,
                 motion={'action': 'run', **motion})
    value['workflow_preferences'] = {'id': WORKFLOW, 'allow_experimental': True}
    return validate(value)


def clip(path, poses):
    """Encode one frame per pose, on the same green backdrop and in the same place as the video reference."""
    work = path.parent / f'{path.stem}_frames'
    work.mkdir()
    for i, pose in enumerate(poses):
        image = Image.new('RGB', (768, 768), (0, 255, 0))
        draw_figure(ImageDraw.Draw(image), 384 + pose.pop('x', 0), 645 + pose.pop('y', 0), **pose)
        image.save(work / f'{i:04d}.png')
    subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-framerate', '24', '-i', str(work / '%04d.png'), '-c:v', 'libx264',
                    '-crf', '15', '-pix_fmt', 'yuv420p', str(path)], check=True, timeout=60)
    return path


def running(total=48, period=16):
    turn = [2 * np.pi * i / period for i in range(total)]
    return [{'leg': round(25 * np.sin(t)), 'lift': round(30 * max(0, np.sin(t))), 'sword': round(20 + 20 * np.cos(t))} for t in turn]


# --- what a brief may ask for

def test_defaults_fit_a_192_cell_and_scale_with_it(tmp_path):
    value = settings(brief(character(tmp_path / 'a.png')))
    assert (value['cell_size'], value['pivot'], value['subject_height'], value['frame_count'], value['loop']) == (
        192, [96, 164], 131, 8, True)
    giant = settings(brief(tmp_path / 'a.png', action='downed', cell_size=384))
    assert (giant['pivot'], giant['frame_count'], giant['loop']) == ([192, 328], 6, False)


@pytest.mark.parametrize('motion, message', [
    ({'action': 'dance'}, 'motion.action'), ({'frame_count': 3}, 'takes 4 to 12'), ({'pivot': [200, 100]}, 'inside the cell'),
    ({'subject_height': 170}, 'does not fit'), ({'frames': [1, 2, 3, 4]}, 'give motion.source_video'),
    ({'frames': [4, 3, 2, 1], 'source_video': 'v.mp4'}, 'time order'), ({'note': 'x', 'source_video': 'v.mp4'}, 'only applies when'),
    ({'unknown': 1}, 'unknown')])
def test_settings_that_cannot_work_are_refused(tmp_path, motion, message):
    with pytest.raises(ValueError, match=message):
        brief(character(tmp_path / 'a.png'), **motion)


def test_brief_needs_one_image_and_only_its_own_settings(tmp_path):
    reference = character(tmp_path / 'a.png')
    with pytest.raises(ValueError, match='needs motion.action'):
        make(asset_id='a', output_class='NONPIXEL_ANIMATION', reference=reference)
    with pytest.raises(ValueError, match='exactly one full-body'):
        make(asset_id='a', output_class='NONPIXEL_ANIMATION', prompt='x', motion={'action': 'run'})
    with pytest.raises(ValueError, match='only supported for NONPIXEL_ANIMATION'):
        make(asset_id='a', output_class='NONPIXEL_IMAGE', prompt='x', motion={'action': 'run'})
    with pytest.raises(ValueError, match='motion.cell_size'):
        validate({**brief(reference), 'negative_prompt': 'blur'})


def test_prompt_names_the_backdrop_and_how_the_action_ends():
    for action, spec in ACTIONS.items():
        text = motion_prompt(action, 'magenta', 'the sword stays in the right hand')
        assert 'pure magenta backdrop' in text and spec['motion'] in text and 'sword stays in the right hand' in text
        assert 'pixel' not in text
    assert 'repeats evenly' in motion_prompt('run', 'green')
    assert 'lying pose' in motion_prompt('downed', 'green')


# --- the character image

def test_reference_reads_transparent_and_plain_images_alike(tmp_path):
    clear, seen = frames.read_reference(character(tmp_path / 'a.png'))
    plain, found = frames.read_reference(character(tmp_path / 'b.png', mode='plain', background=(250, 250, 250)))
    assert (seen['background'], found['background'], seen['key']) == ('TRANSPARENT', 'PLAIN', 'green')
    assert abs(clear.shape[0] - plain.shape[0]) <= 2 and abs(clear.shape[1] - plain.shape[1]) <= 2


def test_reference_reports_enclosed_background_and_clears_it_only_where_told(tmp_path):
    path = character(tmp_path / 'a.png', mode='plain')
    with Image.open(path) as image:
        image = image.copy()
    ImageDraw.Draw(image).rectangle([180, 220, 200, 240], fill=(255, 255, 255, 255))
    image.save(path)
    _, found = frames.read_reference(path)
    region, = found['enclosed_background']
    figure, cleared = frames.read_reference(path, [region['seed_xy']])
    assert not cleared['enclosed_background']
    x, y = 190 - cleared['bbox'][0], 230 - cleared['bbox'][1]
    assert figure[y, x, 3] == 0
    with pytest.raises(ValueError, match='not background enclosed'):
        frames.read_reference(path, [[5, 5]])


def test_reference_without_a_plain_background_or_a_free_key_colour_is_refused(tmp_path):
    noise = np.random.default_rng(1).integers(0, 255, (200, 200, 3), dtype=np.uint8)
    Image.fromarray(noise).save(tmp_path / 'photo.png')
    with pytest.raises(ValueError, match='REFERENCE_BACKGROUND'):
        frames.read_reference(tmp_path / 'photo.png')
    image = Image.new('RGBA', (300, 300), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for i, colour in enumerate(((0, 250, 0), (250, 0, 250), (0, 0, 250))):
        draw.rectangle([50, 50 + 60 * i, 250, 109 + 60 * i], fill=(*colour, 255))
    image.save(tmp_path / 'flag.png')
    with pytest.raises(ValueError, match='KEY_CONFLICT'):
        frames.read_reference(tmp_path / 'flag.png')


def test_green_clothes_choose_another_backdrop(tmp_path):
    image = Image.new('RGBA', (200, 300), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle([50, 20, 150, 290], fill=(30, 170, 40, 255))
    image.save(tmp_path / 'ranger.png')
    assert frames.read_reference(tmp_path / 'ranger.png')[1]['key'] == 'magenta'


# --- matte and placement

@pytest.mark.parametrize('key', ['green', 'magenta', 'blue'])
def test_matte_keeps_soft_edges_without_backdrop_tint(key):
    figure = np.array([150, 110, 60], dtype=np.float32)
    rgb = np.empty((40, 40, 3), dtype=np.float32)
    rgb[:] = frames.KEYS[key]
    rgb[10:30, 10:30] = figure
    rgb[10:30, 9] = figure * 0.5 + np.array(frames.KEYS[key]) * 0.5
    colour, alpha = frames.matte(rgb, key, 0.0)
    assert alpha[20, 20] == 1 and alpha[0, 0] == 0 and 0.35 < alpha[20, 9] < 0.7
    assert frames.excess(colour[20:21, 9:10], key)[0, 0] <= 1
    assert np.abs(colour[20, 20] - figure).max() <= 1
    with pytest.raises(ValueError, match='BACKDROP_LOST'):
        frames.matte(np.full((40, 40, 3), 90, dtype=np.float32), key, 0.0)


def test_resample_does_not_darken_or_tint_edges():
    colour, alpha = np.zeros((90, 90, 3), dtype=np.float32), np.zeros((90, 90), dtype=np.float32)
    colour[30:60, 30:60], alpha[30:60, 30:60] = (200, 100, 50), 1
    out = frames.resample(colour, alpha, (-10, -10, 90, 90), (37, 37))
    assert np.abs(out[out[..., 3] > 40][:, :3].astype(int) - (200, 100, 50)).max() <= 10


def test_loose_shapes_are_measured():
    alpha = np.zeros((60, 60), dtype=np.uint8)
    alpha[10:40, 10:40] = 255
    assert frames.detached(alpha) == 0
    alpha[50:55, 50:55] = 255
    assert abs(frames.detached(alpha) - 25 / 925) < 1e-6


def test_frames_follow_the_movement(tmp_path):
    def paths(poses, name):
        folder = tmp_path / name
        folder.mkdir()
        for i, pose in enumerate(poses):
            image = Image.new('RGB', (768, 768), (0, 255, 0))
            draw_figure(ImageDraw.Draw(image), 384, 645, **pose)
            image.save(folder / f'frame_{i:04d}.png')
        return sorted(folder.glob('*.png'))
    loop = frames.choose_frames(paths(running(), 'run'), 'run', 8)
    assert loop['clear'] and loop['span'] == 16 and len(set(loop['frames'])) == 8
    strike = [{'sword': 0}] * 10 + [{'sword': s} for s in (5, 10, 15, 60, 130, 200, 200, 150, 90, 40, 0)] + [{'sword': 0}] * 10
    once = frames.choose_frames(paths(strike, 'attack'), 'attack', 6)
    assert 9 <= once['frames'][0] and once['frames'][-1] <= 21 and once['frames'] == sorted(set(once['frames']))
    assert 13 <= once['frames'][once['hit_frame_suggestion']] <= 16
    # A return faster than the strike is not the hit.
    snap = [{'sword': 0}] * 5 + [{'sword': v} for v in (20, 40, 70, 110, 150, 190, 200, 200)] + [{'sword': 0}] * 10
    quick = frames.choose_frames(paths(snap, 'snap'), 'attack', 6)
    assert 10 <= quick['frames'][quick['hit_frame_suggestion']] <= 12
    with pytest.raises(ValueError, match='STILL'):
        frames.choose_frames(paths([{}] * 12, 'still'), 'hit', 4)


def test_faint_breathing_goes_there_and_back():
    # One slow breath, longer than the clip: no period can be found in it.
    small = [np.full((8, 8, 3), 100 + 2 * np.sin(np.pi * i / 40), dtype=np.float32) for i in range(40)]
    found = frames.there_and_back(small, 6)
    a, b = found['frames'][0], found['frames'][3]
    assert found['frames'][1:3] == found['frames'][:3:-1] and 12 <= b - a <= 28
    assert found['span'] == 2 * (b - a)


def test_a_low_sword_tip_does_not_move_the_feet():
    alpha = np.zeros((200, 200), dtype=np.float32)
    alpha[20:200, 90:110] = 1
    alpha[185:195, 20:24] = 1
    assert abs(frames.pose(alpha)['feet_x'] - 100) < 10


# --- the whole run, with a prepared video in place of ComfyUI

@pytest.fixture
def studio(tmp_path, monkeypatch):
    def start(poses, **motion):
        reference = character(tmp_path / 'hero.png')
        calls = []

        def generated(config, *, output_dir, **request):
            calls.append(request)
            Path(output_dir).mkdir(parents=True)
            return [clip(Path(output_dir) / 'clip.mp4', poses)]
        monkeypatch.setattr(nonpixel_animation, 'run_workflow', generated)
        return create(brief(reference, **motion), ROOT, output=tmp_path / f'out{len(list(tmp_path.glob("out*")))}', seed=7), calls
    return start


def read(manifest):
    folder = Path(manifest).parent
    return (json.loads(Path(manifest).read_text(encoding='utf-8')),
            json.loads((folder / '020_motion/motion_receipt.json').read_text(encoding='utf-8')), folder)


@needs_ffmpeg
def test_run_makes_a_sheet_that_stands_on_the_pivot(studio, tmp_path):
    path, calls = studio(running(), frame_count=8)
    manifest, receipt, folder = read(path)
    assert manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and manifest['qa_results'][-1]['status'] == 'PASS'
    assert len(calls) == 1 and calls[0]['seed'] == 7 and 'running in place' in calls[0]['prompt']
    with Image.open(folder / '040_sprite/sprites.png') as image:
        sheet = np.asarray(image)
    assert sheet.shape == (192, 192 * 8, 4)
    assert receipt['placement']['size_basis'] == 'OPENING_POSE_HEIGHT'
    for i in range(8):
        ys, xs = np.nonzero(sheet[:, i * 192:(i + 1) * 192, 3] > 127)
        assert abs(ys.max() + 1 - 164) <= 1 and abs(ys.max() + 1 - ys.min() - 131) <= 2
    opaque = sheet[sheet[..., 3] > 30][:, :3].astype(int)
    assert (opaque[:, 1] - np.maximum(opaque[:, 0], opaque[:, 2])).max() <= 12  # no green left
    placement = json.loads((folder / '040_sprite/placement.json').read_text(encoding='utf-8'))
    assert (placement['pivot_px'], placement['cell_size'], placement['fps']) == ([96, 164], [192, 192], 12)
    assert '"loop":true' in (folder / '040_sprite/run.tres').read_text(encoding='utf-8')


@needs_ffmpeg
def test_result_reader_offers_the_sheet_and_notices_damage(studio, tmp_path):
    path, _ = studio(running())
    resolver = RootResolver([tmp_path])
    result = summarize(path, kind='MOTION_RUN', resolver=resolver)
    assert (result['execution'], result['review'], result['technical_qa']) == ('COMPLETED', 'CANDIDATE', 'PASS')
    roles = [row['role'] for row in result['artifacts'] if row['usage'] == 'CANDIDATE']
    assert roles.count('FRAME') == 8 and {'SHEET', 'GODOT', 'PHASER', 'TIMING'} <= set(roles)
    sheet = path.parent / '040_sprite/sprites.png'
    adoption.decide(tmp_path / 'ledger.jsonl', sheet, 'ADOPTED', reason='test')
    decided = summarize(path, kind='MOTION_RUN', resolver=resolver, decisions=adoption.decisions(tmp_path / 'ledger.jsonl'))
    assert decided['review'] == 'ADOPTED'
    sheet.write_bytes(sheet.read_bytes() + b'x')
    assert summarize(path, kind='MOTION_RUN', resolver=resolver)['execution'] == 'BLOCKED'


@needs_ffmpeg
def test_problems_are_reported_and_do_not_hide_the_candidate(studio):
    # The sword leaves the cell and the feet hop, in an action whose feet should stay put.
    strike = [{'sword': 0}] * 6 + [{'sword': s, 'y': -y} for s, y in ((20, 0), (80, 10), (230, 30), (230, 30), (120, 10))] + [{'sword': 0}] * 6
    path, _ = studio(strike, action='attack', frame_count=6)
    manifest, _, folder = read(path)
    report = manifest['qa_results'][-1]
    assert manifest['status'] == 'CANDIDATE_READY_REVIEW_REQUIRED' and report['status'] == 'NEEDS_REVIEW'
    assert {'CUT_BY_CELL', 'FEET_LEAVE_FLOOR'} <= {row['code'] for row in report['findings']}
    assert '"loop":false' in (folder / '040_sprite/attack.tres').read_text(encoding='utf-8')


@needs_ffmpeg
def test_a_video_that_skips_the_drawings_in_between_is_reported(studio):
    # It opens already thrown back and snaps upright within one frame.
    path, _ = studio([{'sword': 150, 'leg': i // 4} for i in range(12)] + [{}] * 12, action='hit')
    codes = {row['code'] for row in read(path)[0]['qa_results'][-1]['findings']}
    assert 'MOTION_JUMPS' in codes
    smooth, _ = studio([{}] * 4 + [{'sword': 12 * min(i, 16 - i)} for i in range(17)] + [{}] * 4, action='hit')
    assert not {'MOTION_JUMPS', 'STARTS_MID_ACTION'} & {row['code'] for row in read(smooth)[0]['qa_results'][-1]['findings']}


@needs_ffmpeg
def test_an_earlier_video_is_cut_again_without_generating(studio, tmp_path):
    first, _ = studio(running())
    video = next(first.parent.glob('010_generation/*.mp4'))
    again, calls = studio([], source_video=str(video), frames=[2, 6, 10, 14])
    manifest, receipt, folder = read(again)
    assert calls == [] and manifest['generation']['new_requests'] == 0 and manifest['generation']['seed'] is None
    assert receipt['selection']['frames'] == [2, 6, 10, 14] and receipt['attempts'] == 0
    assert receipt['source_video']['sha256'] == read(first)[1]['artifacts'][1]['sha256']
    assert summarize(again, kind='MOTION_RUN', resolver=RootResolver([tmp_path]))['execution'] == 'COMPLETED'
    with pytest.raises(ValueError, match='has frames 0 to 47'):
        studio([], source_video=str(video), frames=[2, 6, 10, 99])


@needs_ffmpeg
def test_failed_generation_is_one_recorded_attempt(tmp_path, monkeypatch):
    calls = []

    def broken(*args, **kwargs):
        calls.append(1)
        raise RuntimeError('out of memory')
    monkeypatch.setattr(nonpixel_animation, 'run_workflow', broken)
    with pytest.raises(RuntimeError):
        create(brief(character(tmp_path / 'hero.png')), ROOT, output=tmp_path / 'out', seed=1)
    manifest, receipt, _ = read(tmp_path / 'out/run_manifest.json')
    assert (len(calls), manifest['status'], receipt['status'], receipt['fallback']) == (1, 'FAILED', 'FAILED', 'NONE')


@needs_ffmpeg
def test_route_shows_what_the_image_check_found_before_generating(tmp_path):
    ready = api.route_brief(brief(character(tmp_path / 'a.png')), ROOT)
    assert ready['status'] == 'ROUTED' and ready['motion_reference']['key'] == 'green'
    noise = np.random.default_rng(1).integers(0, 255, (200, 200, 3), dtype=np.uint8)
    Image.fromarray(noise).save(tmp_path / 'photo.png')
    blocked = api.route_brief(brief(tmp_path / 'photo.png'), ROOT)
    assert blocked['status'] == 'BLOCKED' and 'REFERENCE_BACKGROUND' in blocked['missing_requirements'][0]
    unnamed = brief(tmp_path / 'a.png')
    unnamed['workflow_preferences'] = {}
    assert 'explicit_only' in api.route_brief(unnamed, ROOT)['reason']


def test_brief_file_paths_are_relative_to_the_file(tmp_path):
    from assetpipe.brief import load
    character(tmp_path / 'a.png')
    value = brief(tmp_path / 'a.png', source_video='v.mp4')
    value['source']['paths'] = ['a.png']
    write(tmp_path / 'brief.json', value)
    assert load(tmp_path / 'brief.json')['motion']['source_video'] == str((tmp_path / 'v.mp4').resolve())
