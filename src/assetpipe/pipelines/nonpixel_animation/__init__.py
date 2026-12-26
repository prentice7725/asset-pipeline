"""One character image to a sprite animation: reference, one video, matte, frames, engine files. A person decides."""
from pathlib import Path

import numpy as np
from PIL import Image

from ... import nonpixel_motion as motion
from ..._ported.comfy_bridge.runner import run_workflow
from ...factory.provenance import fingerprint as sha
from ...manifests import write
from ...motion.exports import read_engine_resources, write_engine_resources
from ...motion.extractor import decode_direct_reference
from ...nonpixel_motion import frames as work
from ..nonpixel_image import reference_inputs

VIDEO_FPS = 24
MAX_VIDEO_FRAMES = 240
VIDEO_TYPES = ('.mp4', '.webm', '.mov')


def findings(settings, choice, placed, reference, edges):
    """Everything a person should look at, as codes with numbers. An empty list is a passed check."""
    rows, found = placed['frames'], []

    def add(code, **facts):
        found.append({'code': code, **facts})
    if not choice['clear']:
        add('NO_CLEAR_CYCLE', relative_score=choice.get('relative_score'))
    if choice.get('largest_step', {}).get('share', 0) > work.JUMP_LIMIT:
        add('MOTION_JUMPS', limit=work.JUMP_LIMIT, **choice['largest_step'])
    if not settings['loop'] and placed['size_basis'] != 'OPENING_POSE_HEIGHT':
        add('STARTS_MID_ACTION')
    outside = {i: row['outside_cell'] for i, row in enumerate(rows) if row['outside_cell']}
    if outside:
        add('CUT_BY_CELL', frames=outside)
    if any(edges):
        add('CUT_BY_VIDEO_FRAME', frames=[i for i, cut in enumerate(edges) if cut])
    loose = {i: row['detached_share'] for i, row in enumerate(rows) if row['detached_share'] > work.DETACHED_LIMIT}
    if loose:
        add('DETACHED_SHAPES', frames=loose)
    if motion.ACTIONS[settings['action']]['planted']:
        shift = [row['floor_shift_px'] for row in rows]
        if max(map(abs, shift)) > work.SHIFT_LIMIT:
            add('FEET_LEAVE_FLOOR', limit_px=work.SHIFT_LIMIT, shift_px=shift)
    if reference['enclosed_background']:
        add('REFERENCE_ENCLOSED_BACKGROUND', regions=reference['enclosed_background'])
    if reference.get('touches_edge'):
        add('REFERENCE_TOUCHES_EDGE')
    return found


def _speed(settings, choice):
    """The video's own speed, kept inside the action's usual range unless the brief sets fps."""
    natural = settings['frame_count'] * VIDEO_FPS / choice['span']
    low, high = motion.ACTIONS[settings['action']]['fps_range']
    return settings.get('fps') or min(max(round(natural), low), high), round(natural, 2)


def run(brief, workflow, config, directory, manifest, seed):
    chosen = motion.settings(brief)
    rows = reference_inputs(brief, workflow)
    figure, reference = motion.check_inputs(brief)
    video = Path(chosen['source_video']).resolve() if 'source_video' in chosen else None
    manifest['generation'].update(reference_inputs=rows)
    folder = directory / '020_motion'
    folder.mkdir()
    receipt_path = folder / 'motion_receipt.json'
    receipt = {'schema_version': 1, 'type': 'NONPIXEL_MOTION_RECEIPT', 'project_id': brief.get('project_id', 'default'),
               'asset_id': brief['asset_id'], 'run_id': directory.name, 'settings': chosen, 'inputs': rows,
               'workflow': manifest.get('workflow', {}), 'reference': reference, 'status': 'GENERATION_PENDING',
               'artifacts': [], 'attempts': 0 if video else 1, 'fallback': 'NONE', 'game_ready': False}
    manifest['motion_receipt_path'] = str(receipt_path)

    def keep(role, path):
        receipt['artifacts'].append({'role': role, 'path': str(path), 'sha256': sha(path)})
        write(receipt_path, receipt)

    write(receipt_path, receipt)
    try:
        image, geometry = work.compose_reference(figure, reference)
        picture = folder / 'video_reference.png'
        image.save(picture)
        receipt['reference_geometry'] = geometry
        keep('VIDEO_REFERENCE', picture)
        if video:
            # Cut an earlier video again: nothing is generated and no seed was used.
            manifest['generation'].update(seed=None, mode='EXISTING_VIDEO', new_requests=0)
            receipt['source_video'] = {'path': str(video), 'sha256': sha(video)}
        else:
            prompt = motion.motion_prompt(chosen['action'], reference['key'], chosen.get('note'))
            paths = run_workflow(config, workflow_name=workflow['workflow_name'], prompt=prompt, seed=seed,
                                 input_image=picture, output_dir=directory / '010_generation',
                                 filename_prefix=f"assetpipe/{receipt['project_id']}/{brief['asset_id']}/{directory.name}")
            videos = [Path(path) for path in paths if Path(path).suffix.lower() in VIDEO_TYPES]
            if len(videos) != 1:
                raise ValueError(f'NONPIXEL_ANIMATION expects one video from ComfyUI, got {len(videos)}')
            video = videos[0]
        keep('MOTION_VIDEO', video)
        cut(video, brief, chosen, figure_key=reference, geometry=geometry, directory=directory, receipt=receipt,
            manifest=manifest, keep=keep)
        receipt['status'] = manifest['status'] = 'CANDIDATE_READY_REVIEW_REQUIRED'
        write(receipt_path, receipt)
    except Exception as exc:
        receipt.update(status='FAILED', error=str(exc))
        write(receipt_path, receipt)
        raise


def cut(video, brief, chosen, *, figure_key, geometry, directory, receipt, manifest, keep):
    """Video to placed frames, engine files and review pictures."""
    folder, action = directory / '020_motion', chosen['action']
    decoded = directory / '030_video_frames'
    receipt['decode'] = decode_direct_reference(video, decoded, MAX_VIDEO_FRAMES - 1)
    paths = sorted(decoded.glob('frame_*.png'))
    if 'frames' in chosen:
        if chosen['frames'][-1] >= len(paths):
            raise ValueError(f'NONPIXEL_MOTION_FRAMES: the video has frames 0 to {len(paths) - 1}')
        choice = {'method': 'REQUESTED', 'clear': True, 'start': chosen['frames'][0], 'frames': chosen['frames'],
                  'span': max(1, chosen['frames'][-1] - chosen['frames'][0] + 1)}
    else:
        choice = work.choose_frames(paths, action, chosen['frame_count'])
    picks = choice['frames']
    work.contact_sheet(paths, set(picks), folder / 'contact_sheet.png')
    keep('CONTACT_SHEET', folder / 'contact_sheet.png')

    def cutout(index):
        with Image.open(paths[index]) as image:
            return work.matte(np.asarray(image.convert('RGB')), figure_key['key'], figure_key['key_excess'])
    cutouts = [cutout(index) for index in picks]
    images, placed = work.place(cutouts, geometry, chosen, figure_key, opening=cutout(0)[1], planted=motion.ACTIONS[action]['planted'], loop=chosen['loop'])
    edges = [bool((alpha[[0, -1]] >= work.SOLID).any() or (alpha[:, [0, -1]] >= work.SOLID).any()) for _, alpha in cutouts]
    fps, natural = _speed(chosen, choice)

    engine = directory / '040_sprite'
    (engine / 'frames').mkdir(parents=True)
    cell = chosen['cell_size']
    strip = Image.new('RGBA', (cell * len(images), cell), (0, 0, 0, 0))
    for i, image in enumerate(images):
        # Letter names: Aseprite opens a numbered file name as a whole image sequence.
        image.save(engine / 'frames' / f'{action}_{chr(ord("a") + i)}.png')
        strip.paste(image, (i * cell, 0))
    strip.save(engine / 'sprites.png')
    rects = [{'rect': [i * cell, 0, cell, cell], 'pivot': chosen['pivot'], 'original_source_frame_index': source}
             for i, source in enumerate(picks)]
    extra = {'hit_frame_suggestion': choice['hit_frame_suggestion']} if 'hit_frame_suggestion' in choice else {}
    write_engine_resources(engine, rects, fps, action=action, asset_id=brief['asset_id'], loop=chosen['loop'],
                           placement={'cell_size': [cell, cell], 'pivot_px': chosen['pivot'], 'frames': len(images), 'fps': fps,
                                      'loop': chosen['loop'], **extra})
    written = read_engine_resources(engine, action=action, asset_id=brief['asset_id'])
    notes = findings(chosen, choice, placed, figure_key, edges)
    receipt.update(selection=choice, placement=placed, fps=fps, natural_fps=natural)
    # NEEDS_REVIEW is not a pass: the numbers are shown and the person decides.
    report = {'check': 'nonpixel_motion', 'status': 'NEEDS_REVIEW' if notes else 'PASS', 'findings': notes, 'action': action,
              'method': choice['method'], 'frames': picks, 'fps': fps, 'natural_fps': natural, **extra, 'sha256': sha(engine / 'sprites.png')}
    keep('SHEET', written['files']['SHEET'])
    for i in range(len(images)):
        keep('FRAME', engine / 'frames' / f'{action}_{chr(ord("a") + i)}.png')
    for role in ('GODOT', 'PHASER', 'PHASER_ANIMATION', 'TIMING'):
        keep(role, written['files'][role])
    work.previews(images, chosen['pivot'], fps, chosen['loop'], folder / 'review_sheet.png', folder / 'preview.gif')
    keep('REVIEW_SHEET', folder / 'review_sheet.png')
    keep('PREVIEW_GIF', folder / 'preview.gif')
    write(folder / 'motion_qa.json', report)
    keep('MOTION_QA', folder / 'motion_qa.json')
    manifest['outputs'] = [str(engine / 'sprites.png'), str(folder / 'review_sheet.png'), str(folder / 'preview.gif')]
    manifest['qa_results'].append(report)
    manifest['pipeline_steps'].append({'step': 'nonpixel_motion', 'status': report['status']})
