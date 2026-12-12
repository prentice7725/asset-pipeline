"""Native engine resource formatting for a verified, still-unapproved recipe."""
import json
import re
import shutil
from pathlib import Path
from fractions import Fraction

from PIL import Image

from .recipe import inspect_recipe
from ..factory.provenance import fingerprint
from ..manifests import write
from ..paths import RootResolver


def resource_names(action, asset_id):
    """엔진 리소스 이름. 동작별로 파일과 키가 겹치지 않게 하고, 쓸 수 없는 문자는 밑줄로 바꾼다."""
    def slug(value):
        return re.sub(r'[^a-z0-9]+', '_', str(value).lower()).strip('_')
    name = slug(action) or 'motion'
    return {'animation': name, 'godot_resource': f'{name}.tres', 'phaser_key': f'{slug(asset_id) or "asset"}_{name}'}


def export_candidate(candidate, expected_sha256, output, root, *, action, asset_id, allowed_roots=None):
    root = Path(root).resolve(strict=True)
    outputs = RootResolver([root], base=root)
    candidate = outputs(candidate)
    inspect_recipe(candidate, root, expected_sha256=expected_sha256, allowed_roots=allowed_roots)
    output = outputs(output, strict=False)
    workspace = outputs(root / 'workspace', strict=False)
    if (workspace != root / 'workspace' or output == workspace or not output.is_relative_to(workspace)
            or candidate.is_relative_to(output) or output.is_relative_to(candidate)):
        raise ValueError('MOTION_EXPORT_OUTPUT_INVALID')
    atlas = json.loads((candidate / 'atlas.json').read_text(encoding='utf-8'))
    frames = atlas['frames']
    fps = float(Fraction(atlas['fps']))
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(candidate / 'sprites.png', output / 'sprites.png')
    if fingerprint(output / 'sprites.png') != fingerprint(candidate / 'sprites.png'):
        raise ValueError('MOTION_EXPORT_SOURCE_CHANGED')
    write_engine_resources(output, frames, fps, action=action, asset_id=asset_id,
                           placement={'candidate_manifest_sha256': expected_sha256})
    inspect_recipe(candidate, root, expected_sha256=expected_sha256, allowed_roots=allowed_roots)
    return [{'path': str(path), 'sha256': fingerprint(path)} for path in sorted(output.iterdir())]


def write_engine_resources(output, frames, fps, *, action, asset_id, placement, loop=True, durations_ms=None):
    """output/sprites.png 옆에 Godot SpriteFrames, Phaser atlas·animation, placement.json을 쓴다.
    frames: rect [x, y, w, h], pivot [x, y], original_source_frame_index.
    durations_ms(선택): 프레임별 표시 시간. Godot는 기본 간격의 배수, Phaser는 기본 간격에 더할 시간으로 쓴다."""
    output = Path(output)
    base_ms = 1000 / fps
    if durations_ms is not None and len(durations_ms) != len(frames):
        raise ValueError('MOTION_EXPORT_DURATIONS: one duration per frame')
    relative = [1.0] * len(frames) if durations_ms is None else [round(d / base_ms, 4) for d in durations_ms]
    names = resource_names(action, asset_id)
    parts = [f'[gd_resource type="SpriteFrames" load_steps={len(frames)+2} format=3]',
             '[ext_resource type="Texture2D" path="sprites.png" id="1_sheet"]']
    native = {}
    animation = []
    for i, frame in enumerate(frames):
        x, y, w, h = frame['rect']
        parts.append(f'[sub_resource type="AtlasTexture" id="Frame_{i}"]\n'
                     f'atlas = ExtResource("1_sheet")\nregion = Rect2({x}, {y}, {w}, {h})\nfilter_clip = true')
        name = f'frame_{i:04d}'
        native[name] = {'frame': {'x': x, 'y': y, 'w': w, 'h': h}, 'rotated': False,
                        'trimmed': False, 'spriteSourceSize': {'x': 0, 'y': 0, 'w': w, 'h': h},
                        'sourceSize': {'w': w, 'h': h}}
        entry = {'key': names['phaser_key'], 'frame': name}
        if durations_ms is not None and round(durations_ms[i] - base_ms) != 0:
            entry['duration'] = round(durations_ms[i] - base_ms)
        animation.append(entry)
    parts += ['[resource]', 'animations = [{"frames": [' + ','.join(
        '{"duration":'+str(relative[i])+',"texture":SubResource("Frame_'+str(i)+'")}' for i in range(len(frames)))
        + f'],"loop":{"true" if loop else "false"},"name":&"{names["animation"]}","speed":{fps}}}]']
    (output / names['godot_resource']).write_text('\n\n'.join(parts)+'\n', encoding='utf-8')
    with Image.open(output / 'sprites.png') as image:
        width, height = image.size
    write(output / 'phaser-atlas.json', {'frames': native,
          'meta': {'image': 'sprites.png', 'size': {'w': width, 'h': height}, 'scale': '1'}})
    write(output / 'phaser-animation.json', {'key': names['phaser_key'], 'frames': animation,
                                           'frameRate': fps, 'repeat': -1 if loop else 0})
    pivot = frames[0]['pivot']
    size = frames[0]['rect'][2:]
    write(output / 'placement.json', {'source_pivot': pivot, 'frame_size': size, **placement,
        'godot': {'centered': False, 'offset': [-v for v in pivot]},
        'animation': names,
        'phaser': {'texture_key': names['phaser_key'], 'origin': [pivot[0]/size[0], pivot[1]/size[1]]},
        'source_frame_indices': [row['original_source_frame_index'] for row in frames],
        'review_state': 'REVIEW_REQUIRED', 'game_ready': False})


def read_engine_resources(output, *, action, asset_id):
    """Read the engine files back from disk and return what they actually say.

    Godot, Phaser and placement are parsed independently and must agree with each other and
    with the sheet's real pixel size. Nothing is taken from the manifest that wrote them.
    Raises ValueError('MOTION_EXPORT_MISMATCH: ...') on the first disagreement.
    """
    def fail(what):
        raise ValueError(f'MOTION_EXPORT_MISMATCH: {what}')

    output = Path(output)
    names = resource_names(action, asset_id)
    try:
        with Image.open(output / 'sprites.png') as image:
            sheet = list(image.size)
        godot = (output / names['godot_resource']).read_text(encoding='utf-8')
        atlas = json.loads((output / 'phaser-atlas.json').read_text(encoding='utf-8'))
        animation = json.loads((output / 'phaser-animation.json').read_text(encoding='utf-8'))
        placement = json.loads((output / 'placement.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError(f'MOTION_EXPORT_MISMATCH: unreadable engine file ({type(error).__name__})') from None
    try:
        rects = [[int(v) for v in row] for row in
                 re.findall(r'region = Rect2\((\d+), (\d+), (\d+), (\d+)\)', godot)]
        entries = re.findall(r'\{"duration":([0-9.]+),"texture":SubResource\("Frame_(\d+)"\)\}', godot)
        tail = re.search(r'\],"loop":(true|false),"name":&"([^"]*)","speed":([0-9.]+)\}\]', godot)
        if tail is None or [int(i) for _, i in entries] != list(range(len(rects))) or not rects:
            fail('godot frames')
        fps = float(tail.group(3))
        base_ms = 1000 / fps
        godot_ms = [float(d) * base_ms for d, _ in entries]
        frames = animation['frames']
        phaser_rects = [[atlas['frames'][row['frame']]['frame'][k] for k in 'xywh'] for row in frames]
        phaser_ms = [base_ms + row.get('duration', 0) for row in frames]
        if tail.group(2) != names['animation'] or placement['animation'] != names:
            fail('animation name')
        if animation['key'] != names['phaser_key'] or any(row['key'] != names['phaser_key'] for row in frames):
            fail('phaser key')
        if [row['frame'] for row in frames] != [f'frame_{i:04d}' for i in range(len(rects))] or len(atlas['frames']) != len(rects):
            fail('frame order or count')
        if phaser_rects != rects:
            fail('frame rects')
        if float(animation['frameRate']) != fps:
            fail('fps')
        loop = tail.group(1) == 'true'
        if animation['repeat'] != (-1 if loop else 0):
            fail('loop')
        if any(abs(a - b) > 1 for a, b in zip(godot_ms, phaser_ms)):
            fail('frame durations')
        size = atlas['meta']['size']
        if [size['w'], size['h']] != sheet:
            fail('sheet size')
        if any(x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > sheet[0] or y + h > sheet[1] for x, y, w, h in rects):
            fail('sheet bounds')
        if len({tuple(r) for r in rects}) != len(rects):
            fail('overlapping frames')
        indices = placement['source_frame_indices']
        if len(indices) != len(rects) or placement['frame_size'] != rects[0][2:]:
            fail('placement')
        pivot = placement['source_pivot']
        if (placement['godot']['offset'] != [-v for v in pivot]
                or placement['phaser']['origin'] != [pivot[0] / rects[0][2], pivot[1] / rects[0][3]]
                or placement['phaser']['texture_key'] != names['phaser_key']):
            fail('pivot')
        if placement.get('review_state') != 'REVIEW_REQUIRED' or placement.get('game_ready') is not False:
            fail('review state')
    except (KeyError, TypeError, IndexError, ZeroDivisionError):
        raise ValueError('MOTION_EXPORT_MISMATCH: malformed engine file') from None
    return {'rects': rects, 'fps': fps, 'loop': loop, 'durations_ms': [round(v) for v in phaser_ms],
            'total_ms': round(sum(phaser_ms)), 'source_frame_indices': indices, 'pivot': pivot, 'sheet_size': sheet,
            'files': {'SHEET': output / 'sprites.png', 'GODOT': output / names['godot_resource'],
                      'PHASER': output / 'phaser-atlas.json', 'PHASER_ANIMATION': output / 'phaser-animation.json',
                      'TIMING': output / 'placement.json'}}
