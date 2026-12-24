"""Pixel64 walk/idle/attack animation from one motion video: reference, contact sheet, reviewed selection,
64px pixelization locked to the approved master palette, measurements and delivery.

Machine steps only report; phase choice and art judgement stay with the human reviewer."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from ...manifests import now, write

# Frame counts per action, whether the engine loops it, and the action wording of the reference-to-video prompt.
ACTIONS = {
    'walk': {'counts': (4, 6, 8), 'loop': True,
             'summary': 'walking steadily in place',
             'motion': '<Subject 1> walks steadily in place with full alternating strides, opposite counter-swinging arms '
                       'and smooth weight transfer, the feet meeting one fixed horizontal floor baseline, without travelling '
                       'across the frame.'},
    'idle': {'counts': (4, 6, 8), 'loop': True,
             'summary': 'breathing calmly in a relaxed idle pose',
             'motion': '<Subject 1> stands in a relaxed idle pose with both feet planted on one fixed horizontal floor '
                       'baseline and breathes calmly; the chest and shoulders rise and fall slightly and loose hair or '
                       'clothing sways gently while the feet stay still.'},
    'attack': {'counts': (4, 5, 6, 7, 8), 'loop': False,
               'summary': 'performing one attack with the weapon already in hand',
               'motion': '<Subject 1> performs one attack with the weapon already in hand: a short wind-up, a fast strike, '
                         'then a return to the starting pose, the feet staying on one fixed horizontal floor baseline.'},
}
LOOP_RULE = 'The cycle repeats evenly, so the last frame returns to the same limb placement as the first frame.'
ONCE_RULE = 'The action happens once, and the last frames hold the starting pose.'
# MiniMax H3 Ref2VA six-section format (docs/VIDEO_PROMPT_WRITING_GUIDE_ref_en.md in MiniMaxAI/MiniMax-H3).
PROMPT_FORMAT = 'H3_REF2VA_SECTIONS_V1'
REFERENCE_SIZE = 768
DEFAULT_TOLERANCE = 24
WHITE_MIN = 245
# Chroma backdrops: a colour the figure does not have, so background seen between the legs or under an arm
# can be told from the figure. Distances are Euclidean RGB.
KEY_COLORS = {'magenta': (255, 0, 255), 'green': (0, 255, 0), 'blue': (0, 0, 255)}
KEY_NEAR = 90          # a video backdrop this close to a key colour counts as that key (models drift a little)
KEY_CLEARANCE = 120    # every master colour must be at least this far from the key
BACKDROPS = ('master', 'auto', *KEY_COLORS)
# Loop lengths tried by suggest_cycle, in frames of the 24 fps motion video.
CYCLE_FRAMES = {'walk': (12, 40), 'idle': (16, 44)}
CYCLE_MIN_PAIRS = 8    # frame pairs a loop length needs before its score counts
CYCLE_CLEAR = 0.7      # the best length must score below this share of the typical (median) score


def _key_name(background_rgb):
    """The key colour a backdrop is close to, or None."""
    name = min(KEY_COLORS, key=lambda k: np.linalg.norm(np.subtract(KEY_COLORS[k], background_rgb)))
    return name if np.linalg.norm(np.subtract(KEY_COLORS[name], background_rgb)) <= KEY_NEAR else None


def _clearance(key, colors):
    return float(np.sqrt(((np.asarray(colors, dtype=np.float64) - KEY_COLORS[key]) ** 2).sum(axis=1).min()))


def _backdrop(background_rgb):
    key = _key_name(background_rgb)
    if key:
        return f'a solid, flat, pure {key} backdrop, the same single colour as the background of <Picture 1>'
    if min(background_rgb) >= WHITE_MIN:
        return 'a solid, flat, pure white backdrop'
    return 'a solid, flat backdrop of the same single colour as the background of <Picture 1>'


def motion_prompt(action, background_rgb, motion_note=None):
    """Ref2VA prompt in MiniMax H3's six sections: what should appear is stated, with no ban list,
    no dialogue and no sound fields to fill (the pipeline discards the audio track)."""
    if action not in ACTIONS:
        raise ValueError(f'PIXEL64_MOTION_ACTION: action must be one of {sorted(ACTIONS)}')
    spec, backdrop = ACTIONS[action], _backdrop(background_rgb)
    note = f' Motion detail: {motion_note}' if motion_note else ''
    return '\n'.join([
        'subject_definitions:',
        '<Subject 1> is the pixel-art game character in <Picture 1>, with its face, hair or headgear, outfit, '
        'equipment, colours and body proportions.',
        '',
        'summary:',
        f'[reference generation] A static full-body sprite animation of <Subject 1> {spec["summary"]}, facing the '
        f'same direction as in <Picture 1>, on {backdrop}.',
        '',
        'retention_analysis:',
        '<Subject 1> (appears in [Shot 1]): fully_preserved - face, hair or headgear, outfit, equipment, colours, '
        'proportions and pixel-art style from <Picture 1> stay the same.',
        '',
        'detailed_description:',
        f'The target video keeps the flat pixel-art look of <Picture 1>, with hard-edged pixels, a limited palette and '
        f'soft, even, shadowless lighting on {backdrop}. [Shot 1] The camera holds a static, locked full-body shot that '
        'frames <Subject 1> centered with generous headroom and floor margin, at the same size and facing the same '
        f'direction as in <Picture 1>. {spec["motion"]} {LOOP_RULE if spec["loop"] else ONCE_RULE} <Subject 1> is the '
        f'only thing in the frame and the backdrop stays empty and unchanged. No dialogue or narration.{note}',
        '',
        'overall_soundscape:',
        'N/A',
        '',
        'non_diegetic_music:',
        'N/A',
    ])


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _rgb(path):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGB'), dtype=np.int16)


def _border_color(rgb):
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    colors, counts = np.unique(border, axis=0, return_counts=True)
    return tuple(int(v) for v in colors[counts.argmax()])


def _mask(rgb, background, tolerance):
    return np.abs(rgb - np.asarray(background, dtype=np.int16)).max(axis=2) > tolerance


def _subject(rgb, background, tolerance):
    """Subject = everything except background-coloured pixels connected to the image border, so white
    details inside the figure (eye whites, highlights) stay opaque."""
    from ..transparent import edge_connected
    return ~edge_connected(~_mask(rgb, background, tolerance))


def _bbox(mask):
    ys, xs = np.nonzero(mask)
    if not len(ys):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def master_geometry(master, tolerance=DEFAULT_TOLERANCE):
    """Subject box, baseline, palette and background of the approved opaque 64px master."""
    rgb = _rgb(master)
    background = _border_color(rgb)
    mask = _subject(rgb, background, tolerance)
    box = _bbox(mask)
    if box is None:
        raise ValueError('PIXEL64_MOTION_MASTER_EMPTY: master has no subject pixels')
    colors = np.unique(rgb[mask], axis=0)
    return {'size': [rgb.shape[1], rgb.shape[0]], 'background_rgb': list(background), 'bbox': list(box),
            'subject_height': box[3] - box[1], 'baseline': box[3], 'center_x': (box[0] + box[2]) / 2,
            'palette': ['#%02X%02X%02X' % tuple(int(v) for v in c) for c in colors]}


def _enclosed_regions(enclosed, rgb):
    from ..transparent import _label4, _region
    labels, count = _label4(enclosed)
    return [_region(labels, i, rgb) for i in range(1, count + 1)]


def _on_key_backdrop(rgb, backdrop, holes, tolerance=DEFAULT_TOLERANCE):
    """The master's figure on a key colour. Background enclosed by the figure is cleared only at explicit
    seeds, as in pixel-transparent: it may be a gap between the legs or a highlight."""
    from ..transparent import _label4
    background = _border_color(rgb)
    subject = _subject(rgb, background, tolerance)
    labels, _ = _label4(subject & ~_mask(rgb, background, tolerance))
    for x, y in holes:
        if not (0 <= x < rgb.shape[1] and 0 <= y < rgb.shape[0]) or not labels[y, x]:
            raise ValueError(f'PIXEL64_MOTION_HOLE_SEED_NOT_ENCLOSED_BACKGROUND: {[x, y]}')
    cleared = np.isin(labels, sorted({int(labels[y, x]) for x, y in holes}))
    colors = np.unique(rgb[subject & ~cleared], axis=0)
    if not len(colors):
        raise ValueError('PIXEL64_MOTION_MASTER_EMPTY: master has no subject pixels')
    key = max(KEY_COLORS, key=lambda k: _clearance(k, colors)) if backdrop == 'auto' else backdrop
    if _clearance(key, colors) < KEY_CLEARANCE:
        raise ValueError(f'PIXEL64_MOTION_BACKDROP_CONFLICT: the master has colours close to {key}; '
                         'choose another --backdrop or keep the master background')
    out = rgb.astype(np.uint8).copy()
    out[~subject | cleared] = KEY_COLORS[key]
    left = (labels > 0) & ~cleared
    return out, {'backdrop': key, 'cleared_holes': [[int(x), int(y)] for x, y in holes],
                 'enclosed_background': _enclosed_regions(left, rgb)}


def build_reference(master, output, *, size=REFERENCE_SIZE, backdrop='master', holes=()):
    """Nearest-neighbour integer upscale of the approved opaque master for the video model's reference image.
    ``backdrop`` 'master' keeps the master's own background; a key colour ('auto' picks the one furthest from
    the master's colours) replaces it. The colour used is recorded so the prompt can describe it."""
    if backdrop not in BACKDROPS:
        raise ValueError(f'PIXEL64_MOTION_BACKDROP: backdrop must be one of {list(BACKDROPS)}')
    holes = [tuple(int(v) for v in seed) for seed in holes]
    if holes and backdrop == 'master':
        raise ValueError('PIXEL64_MOTION_HOLE_NEEDS_KEY: --hole only applies to a key --backdrop')
    with Image.open(master) as image:
        if image.convert('RGBA').getchannel('A').getextrema()[0] < 255:
            # convert('RGB') would expose whatever colour hides under transparent pixels.
            raise ValueError('PIXEL64_MOTION_REFERENCE_ALPHA: use the approved opaque master, not a transparent delivery')
        source = image.convert('RGB')
    if size % source.width or size % source.height or source.width != source.height:
        raise ValueError('PIXEL64_MOTION_REFERENCE_SCALE: reference size must be an integer multiple of a square master')
    scale = size // source.width
    placed = {'backdrop': 'master'}
    if backdrop != 'master':
        pixels, placed = _on_key_backdrop(np.asarray(source, dtype=np.int16), backdrop, holes)
        source = Image.fromarray(pixels, 'RGB')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    path = output / 'reference.png'
    source.resize((size, size), Image.NEAREST).save(path)
    record = {'kind': 'PIXEL64_MOTION_REFERENCE', 'master': str(Path(master).resolve()), 'master_sha256': _sha(master),
              'scale': scale, 'size': [size, size], 'resample': 'NEAREST', 'margin': 0,
              'background_rgb': list(_border_color(np.asarray(source, dtype=np.int16))), **placed,
              'reference': str(path), 'reference_sha256': _sha(path), 'created_at': now()}
    write(output / 'reference.json', record)
    return record


def suggest_cycle(frames_dir, action='walk'):
    """One loop of a walk or idle clip, as a suggestion for the person who selects the frames.

    Every loop length is scored by how much frames that far apart differ. The best length must stand clearly
    below the usual score, otherwise nothing is suggested. The start is where the loop closes best over two
    neighbouring frames, so position and direction of movement both match. A half step of a walk differs in
    which leg is in front, so it scores worse than the full stride."""
    if action not in CYCLE_FRAMES:
        raise ValueError(f'PIXEL64_MOTION_CYCLE_ACTION: only {sorted(CYCLE_FRAMES)} loop')
    small = []
    for path in sorted(Path(frames_dir).glob('frame_*.png')):
        with Image.open(path) as image:
            small.append(np.asarray(image.convert('RGB').resize((96, 96), Image.BOX), dtype=np.float32))
    total = len(small)
    result = {'kind': 'PIXEL64_MOTION_CYCLE_SUGGESTION', 'action': action, 'frames_read': total,
              'status': 'NO_CLEAR_CYCLE', 'review': 'HUMAN_REQUIRED'}
    shortest, longest = CYCLE_FRAMES[action]
    lags = range(shortest, min(longest, total - CYCLE_MIN_PAIRS) + 1)
    if len(lags) < 3:
        return result
    difference = {lag: [float(np.abs(small[t] - small[t + lag]).mean()) for t in range(total - lag)] for lag in lags}
    score = {lag: float(np.mean(values)) for lag, values in difference.items()}
    typical = float(np.median(list(score.values())))
    minima = [lag for lag in list(lags)[1:-1] if score[lag] <= score[lag - 1] and score[lag] <= score[lag + 1]]
    if not minima or typical <= 0:
        return result
    best = min(score[lag] for lag in minima)
    result['relative_score'] = round(best / typical, 3)
    if best > CYCLE_CLEAR * typical:
        return result
    # Two strides score almost like one: take the shortest length that is about as good as the best.
    length = min(lag for lag in minima if score[lag] <= best + 0.1 * (typical - best))
    pairs = difference[length]
    start = min(range(len(pairs) - 1), key=lambda t: pairs[t] + pairs[t + 1])
    result.update(status='SUGGESTED', length=length, start=start,
                  frames={str(count): [start + round(i * length / count) for i in range(count)]
                          for count in ACTIONS[action]['counts']})
    return result


def contact_sheet(frames_dir, output, *, columns=8, thumb=128, marked=()):
    """Numbered thumbnails of every decoded frame so a person can choose walk phases. ``marked`` frames
    (a suggestion) get a green label with a star."""
    frames = sorted(Path(frames_dir).glob('frame_*.png'))
    if not frames:
        raise ValueError('PIXEL64_MOTION_NO_FRAMES')
    rows = (len(frames) + columns - 1) // columns
    sheet = Image.new('RGB', (columns * thumb, rows * (thumb + 16)), (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(frames):
        with Image.open(path) as image:
            tile = image.convert('RGB').resize((thumb, thumb), Image.BILINEAR)
        x, y = (i % columns) * thumb, (i // columns) * (thumb + 16)
        sheet.paste(tile, (x, y + 16))
        number = int(path.stem.split('_')[1])
        star = number in marked
        draw.text((x + 3, y + 2), f'{number} *' if star else str(number), fill=(0, 255, 120) if star else (255, 255, 0))
    sheet.save(output)
    return {'contact_sheet': str(output), 'frames': len(frames)}


def validate_selection(selection_path, video_sha256):
    """Reviewed selection: frame count allowed for its action, unique chronological source frames from this exact video,
    and optional per-frame display times."""
    selection = json.loads(Path(selection_path).read_text(encoding='utf-8'))
    frames = selection.get('frames')
    action = selection.get('action')
    if action not in ACTIONS:
        raise ValueError(f'PIXEL64_MOTION_SELECTION_ACTION: action must be one of {sorted(ACTIONS)}')
    if not str(selection.get('reviewed_by', '')).strip():
        raise ValueError('PIXEL64_MOTION_SELECTION_UNREVIEWED: reviewed_by is required')
    if selection.get('source_video_sha256') != video_sha256:
        raise ValueError('PIXEL64_MOTION_SELECTION_VIDEO_MISMATCH')
    counts = ACTIONS[action]['counts']
    if not isinstance(frames, list) or len(frames) not in counts:
        raise ValueError(f'PIXEL64_MOTION_SELECTION_COUNT: {action} needs {counts} frames')
    if any(type(i) is not int or i < 0 for i in frames) or frames != sorted(set(frames)):
        raise ValueError('PIXEL64_MOTION_SELECTION_ORDER: frames must be unique chronological nonnegative integers')
    fps = selection.get('fps', 8)
    if type(fps) not in (int, float) or not 1 <= fps <= 30:
        raise ValueError('PIXEL64_MOTION_SELECTION_FPS: fps must be between 1 and 30')
    durations = selection.get('durations_ms')
    if durations is not None and (not isinstance(durations, list) or len(durations) != len(frames)
                                  or any(type(d) is not int or not 40 <= d <= 1000 for d in durations)):
        raise ValueError('PIXEL64_MOTION_SELECTION_DURATIONS: one integer 40-1000 ms per frame')
    lock = selection.get('master_lock')
    if lock is not None:
        boxes = lock.get('boxes') if isinstance(lock, dict) else None
        shift = lock.get('max_shift', [3, 6]) if isinstance(lock, dict) else None
        if (not isinstance(boxes, list) or not boxes
                or any(not isinstance(b, list) or len(b) != 4 or any(type(v) is not int or v < 0 for v in b)
                       or b[0] >= b[2] or b[1] >= b[3] for b in boxes)
                or not isinstance(shift, list) or len(shift) != 2 or any(type(v) is not int or not 0 <= v <= 8 for v in shift)):
            raise ValueError('PIXEL64_MOTION_SELECTION_LOCK: master_lock needs boxes [[x0,y0,x1,y1],...] and max_shift [dx,dy] 0-8')
        lock = {'boxes': boxes, 'max_shift': shift}
    return {**selection, 'fps': fps, 'durations_ms': durations, 'master_lock': lock, 'sha256': _sha(selection_path)}


def _palette_rgb(palette):
    return np.asarray([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in palette], dtype=np.int32)


def _nearest(pixels, colors):
    flat = pixels.reshape(-1, 3).astype(np.int32)
    return ((flat[:, None, :] - colors[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)


CELL_CORE = 0.5   # central fraction of each source cell that votes; edges straddle neighbouring source pixels


def _cells(shape, window, scale):
    """(row, column, source rows, source columns) of the central area of every output pixel inside the frame."""
    left, top, right, bottom = window
    cell = 1.0 / scale
    margin = cell * (1 - CELL_CORE) / 2
    for v in range(bottom - top):
        y0, y1 = (top + v) * cell + margin, (top + v + 1) * cell - margin
        if y1 <= 0 or y0 >= shape[0]:
            continue  # cell lies outside the video frame: transparent (a negative slice end would span the frame)
        ys = slice(max(0, int(np.floor(y0))), min(shape[0], max(int(np.floor(y0)) + 1, int(np.ceil(y1)))))
        for u in range(right - left):
            x0, x1 = (left + u) * cell + margin, (left + u + 1) * cell - margin
            if x1 <= 0 or x0 >= shape[1]:
                continue
            yield v, u, ys, slice(max(0, int(np.floor(x0))), min(shape[1], max(int(np.floor(x0)) + 1, int(np.ceil(x1)))))


def _downsample(rgb, subject, window, scale, colors):
    """Per output pixel: opaque if most of the cell's central area is subject; colour is the most common
    master-palette colour there. Averaging whole cells mixes the video's own pixel grid into new shades."""
    left, top, right, bottom = window
    rgba = np.zeros((bottom - top, right - left, 4), dtype=np.uint8)
    for v, u, ys, xs in _cells(rgb.shape, window, scale):
        core = subject[ys, xs]
        if core.size == 0 or core.mean() < 0.5:
            continue
        votes = np.bincount(_nearest(rgb[ys, xs][core], colors), minlength=len(colors))
        rgba[v, u, :3] = colors[votes.argmax()]
        rgba[v, u, 3] = 255
    return rgba


def _covered(mask, window, scale):
    """Output pixels whose central area is mostly ``mask``."""
    left, top, right, bottom = window
    out = np.zeros((bottom - top, right - left), dtype=bool)
    for v, u, ys, xs in _cells(mask.shape, window, scale):
        out[v, u] = mask[ys, xs].size > 0 and mask[ys, xs].mean() >= 0.5
    return out


def _key_subject(rgb, key, colors):
    """Subject on a key backdrop: every pixel nearer to a master colour than to the key, wherever it lies."""
    pixels = rgb.astype(np.int32)
    to_key = ((pixels - np.asarray(key, dtype=np.int32)) ** 2).sum(axis=2)
    nearest = np.full(to_key.shape, np.iinfo(np.int32).max, dtype=np.int32)
    for color in colors:
        np.minimum(nearest, ((pixels - color) ** 2).sum(axis=2), out=nearest)
    return nearest < to_key


def pixelize(frame_paths, master, output, *, tolerance=DEFAULT_TOLERANCE, action='walk'):
    """One shared transform for every frame: scale from the median subject height to the master's,
    anchor the median baseline and centre to the master's, then snap colours to the master palette.
    Per-frame drift is measured, not corrected, so walking-in-place stays honest.
    On a key backdrop all background is transparent, also between the legs. On any other backdrop only
    background connected to the border is; what the figure encloses stays opaque and is reported."""
    geometry = master_geometry(master, tolerance)
    width, height = geometry['size']
    sources = [_rgb(p) for p in frame_paths]
    background = _border_color(sources[0])
    colors = _palette_rgb(geometry['palette'])
    key = _key_name(background)
    if key and _clearance(key, colors) < KEY_CLEARANCE:
        key = None
    subjects = [_key_subject(rgb, background, colors) if key else _subject(rgb, background, tolerance) for rgb in sources]
    boxes = []
    for path, subject in zip(frame_paths, subjects):
        box = _bbox(subject)
        if box is None:
            raise ValueError(f'PIXEL64_MOTION_FRAME_EMPTY: {Path(path).name}')
        boxes.append(box)
    median_height = float(np.median([b[3] - b[1] for b in boxes]))
    scale = geometry['subject_height'] / median_height
    anchor_y = float(np.median([b[3] for b in boxes]))
    anchor_x = float(np.median([(b[0] + b[2]) / 2 for b in boxes]))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    frames = []
    left = round(anchor_x * scale - geometry['center_x'])
    top = round(anchor_y * scale - geometry['baseline'])
    window = (left, top, left + width, top + height)
    for index, (path, rgb, subject) in enumerate(zip(frame_paths, sources, subjects)):
        rgba = _downsample(rgb, subject, window, scale, colors)
        clipped = _touches_window(subject, tuple(v / scale for v in window))
        enclosed = [] if key else _enclosed_regions(
            _covered(subject & ~_mask(rgb, background, tolerance), window, scale) & (rgba[..., 3] > 0), rgba[..., :3])
        # Letter names: Aseprite opens a numbered file name as a whole image sequence.
        destination = output / f'{action}_{chr(ord("a") + index)}.png'
        Image.fromarray(rgba, 'RGBA').save(destination)
        frames.append({'index': index, 'source': str(path), 'source_sha256': _sha(path), 'path': str(destination),
                       'sha256': _sha(destination), 'source_bbox': list(boxes[index]), 'clipped': clipped,
                       'enclosed_background': enclosed})
    report = {'kind': 'PIXEL64_MOTION_PIXELIZE', 'master': str(Path(master).resolve()), 'master_sha256': _sha(master),
              'master_geometry': geometry, 'source_background_rgb': list(background), 'tolerance': tolerance,
              'transform': {'scale': scale, 'median_source_height': median_height, 'anchor_source': [anchor_x, anchor_y],
                            'window_scaled': list(window), 'resample': 'CELL_CORE_MODE', 'cell_core': CELL_CORE,
                            'key_backdrop': key, 'alpha': 'NEAREST_KEY_OR_MASTER_COLOUR' if key else 'BORDER_CONNECTED_BACKGROUND_ONLY',
                            'alpha_threshold': 0.5, 'color': 'NEAREST_MASTER_PALETTE_MODE'},
              'frames': frames, 'measurements': measure([f['path'] for f in frames], master, tolerance),
              'review': 'HUMAN_REQUIRED', 'created_at': now()}
    write(output / 'pixelize_report.json', report)
    return report


def _master_rgba(master, tolerance=DEFAULT_TOLERANCE):
    rgb = _rgb(master)
    mask = _subject(rgb, _border_color(rgb), tolerance)
    rgba = np.zeros(rgb.shape[:2] + (4,), dtype=np.uint8)
    rgba[mask, :3] = rgb[mask].astype(np.uint8)
    rgba[mask, 3] = 255
    return rgba


def _components_leaving_box(opaque, box, master_opaque):
    """Mask of frame pixels inside box, where the master patch is empty, whose 4-connected opaque component
    (searched through pixels outside the box and those master-empty pixels) reaches outside the box."""
    x0, y0, x1, y1 = box
    height, width = opaque.shape
    inside = np.zeros_like(opaque)
    inside[y0:y1, x0:x1] = True
    free = opaque.copy()
    free[y0:y1, x0:x1] &= ~master_opaque
    seen = free & ~inside
    stack = list(zip(*np.nonzero(seen)))
    while stack:
        y, x = stack.pop()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < height and 0 <= nx < width and free[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                stack.append((ny, nx))
    return seen & inside


def lock_to_master(frame_paths, master, output, *, boxes, max_shift=(3, 6)):
    """Paste rigid master regions (e.g. the head) over each pixelized frame at the integer offset that matches
    that frame best. Re-pixelizing every video frame redraws parts that barely move with slightly different
    outlines and eyes; locking them to the approved master removes that flicker and keeps only the motion offset."""
    source = _master_rgba(master)
    master_rgb = _rgb(master)
    enclosed = (source[..., 3] > 0) & ~_mask(master_rgb, _border_color(master_rgb), DEFAULT_TOLERANCE)
    height, width = source.shape[:2]
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    frames = []
    for index, path in enumerate(frame_paths):
        with Image.open(path) as image:
            frame = np.asarray(image.convert('RGBA'), dtype=np.uint8).copy()
        if frame.shape != source.shape:
            raise ValueError('PIXEL64_MOTION_LOCK_SIZE: frame and master sizes differ')
        regions = []
        for box in boxes:
            x0, y0, x1, y1 = (min(v, lim) for v, lim in zip(box, (width, height, width, height)))
            patch = source[y0:y1, x0:x1]
            # Master background enclosed by the figure comes along with the patch; counted for the reviewer.
            patch_background = enclosed[y0:y1, x0:x1]
            best = None
            for dy in range(-max_shift[1], max_shift[1] + 1):
                for dx in range(-max_shift[0], max_shift[0] + 1):
                    if x0 + dx < 0 or y0 + dy < 0 or x1 + dx > width or y1 + dy > height:
                        continue
                    target = frame[y0 + dy:y1 + dy, x0 + dx:x1 + dx]
                    key = (int(np.all(target == patch, axis=2).sum()), -(abs(dx) + abs(dy)))
                    if best is None or key > best[0]:
                        best = (key, dx, dy)
            if best is None:
                raise ValueError(f'PIXEL64_MOTION_LOCK_BOX: box {box} cannot be placed inside the frame')
            _, dx, dy = best
            ty0, tx0 = y0 + dy, x0 + dx
            before = frame.copy()
            target = frame[ty0:ty0 + patch.shape[0], tx0:tx0 + patch.shape[1]]
            target[...] = patch
            # Moving parts that enter the box from outside (a mace, a raised hand) stay: frame pixels the master
            # leaves empty are kept when their opaque component reaches outside the box; isolated redraw fuzz goes.
            keep = _components_leaving_box(before[..., 3] > 0, (tx0, ty0, tx0 + patch.shape[1], ty0 + patch.shape[0]),
                                           patch[..., 3] > 0)
            frame[keep] = before[keep]
            changed = int(np.any(frame != before, axis=2).sum())
            regions.append({'box': box, 'offset': [dx, dy], 'matched_pixels_before': best[0][0],
                            'master_background_pixels': int((patch_background & (frame[ty0:ty0 + patch.shape[0], tx0:tx0 + patch.shape[1], 3] > 0)).sum()),
                            'replaced_pixels': changed, 'box_pixels': int(patch.shape[0] * patch.shape[1])})
        destination = output / Path(path).name
        Image.fromarray(frame, 'RGBA').save(destination)
        frames.append({'index': index, 'source': str(Path(path).resolve()), 'path': str(destination),
                       'sha256': _sha(destination), 'regions': regions})
    report = {'kind': 'PIXEL64_MOTION_MASTER_LOCK', 'master': str(Path(master).resolve()), 'master_sha256': _sha(master),
              'boxes': boxes, 'max_shift': list(max_shift), 'method': 'best integer offset by exact RGBA match, rigid paste',
              'frames': frames, 'created_at': now()}
    write(output / 'master_lock_report.json', report)
    return report


def _touches_window(mask, window):
    left, top, right, bottom = window
    ys, xs = np.nonzero(mask)
    return bool(len(ys) and (xs.min() < left or ys.min() < top or xs.max() >= right or ys.max() >= bottom))


def measure(frame_paths, master, tolerance=DEFAULT_TOLERANCE):
    """Identity and stability numbers only; thresholds are set after the first real run."""
    geometry = master_geometry(master, tolerance)
    master_rgb = _rgb(master)
    master_mask = _subject(master_rgb, geometry['background_rgb'], tolerance)
    usage_master = _usage(master_rgb[master_mask], geometry['palette'])
    rows, previous = [], None
    for path in frame_paths:
        with Image.open(path) as image:
            rgba = np.asarray(image.convert('RGBA'))
        opaque = rgba[..., 3] == 255
        box = _bbox(opaque)
        row = {'path': str(path), 'opaque_pixels': int(opaque.sum()),
               'opaque_ratio_to_master': round(float(opaque.sum()) / float(master_mask.sum()), 3)}
        if box:
            row.update(bbox=list(box), height=box[3] - box[1], width=box[2] - box[0],
                       baseline_shift=box[3] - geometry['baseline'],
                       center_shift=round((box[0] + box[2]) / 2 - geometry['center_x'], 1),
                       palette_usage_l1=round(float(np.abs(_usage(rgba[opaque][:, :3], geometry['palette']) - usage_master).sum()), 3))
        if previous is not None:
            changed = (previous != rgba).any(axis=2) & (opaque | (previous[..., 3] == 255))
            union = opaque | (previous[..., 3] == 255)
            row['changed_fraction_vs_previous'] = round(float(changed.sum()) / max(1, int(union.sum())), 3)
        rows.append(row)
        previous = rgba
    return {'rule': 'REPORT_ONLY_THRESHOLDS_NOT_SET', 'frames': rows}


def _usage(pixels, palette):
    index = {tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)): n for n, h in enumerate(palette)}
    counts = np.zeros(len(palette))
    for color, count in zip(*np.unique(pixels.reshape(-1, 3), axis=0, return_counts=True)):
        n = index.get(tuple(int(v) for v in color))
        if n is not None:
            counts[n] += count
    return counts / max(1.0, counts.sum())


def pack_sheet(frame_paths, output, source_indices):
    """Horizontal strip of equal 64px frames for engine export; pivot is the bottom centre."""
    images = [Image.open(p).convert('RGBA') for p in frame_paths]
    width, height = images[0].size
    if any(image.size != (width, height) for image in images):
        raise ValueError('PIXEL64_MOTION_FRAME_SIZE_MISMATCH')
    sheet = Image.new('RGBA', (width * len(images), height), (0, 0, 0, 0))
    for i, image in enumerate(images):
        sheet.paste(image, (i * width, 0))
    sheet.save(output)
    return [{'rect': [i * width, 0, width, height], 'pivot': [width // 2, height], 'original_source_frame_index': source}
            for i, source in enumerate(source_indices)]


def check_master(master, approval_record=None, adoption=None, resolver=None):
    """The master must be adopted: by an older static approval record, or by an adoption-ledger entry
    (``adoption``) on exactly these bytes. Returns the basis to record in the manifest."""
    from ...pipelines.pixel_static.approval import validate_static_master_approval
    master = Path(master)
    if approval_record is not None:
        validate_static_master_approval(master, approval_record, resolver)
        return {'approval_record': str(Path(approval_record).resolve()), 'approval_record_sha256': _sha(approval_record),
                'adoption': None}
    if (not isinstance(adoption, dict) or adoption.get('decision') != 'ADOPTED'
            or adoption.get('sha256') != _sha(master)):
        raise ValueError('PIXEL64_MOTION_MASTER_NOT_ADOPTED: adopt the 64px master first (assetpipe adopt FILE)')
    return {'approval_record': None, 'approval_record_sha256': None,
            'adoption': {key: adoption[key] for key in ('sha256', 'by', 'reason', 'at')}}


def recheck_master(manifest, resolver=None):
    """The master and its basis still match what the build recorded."""
    if _sha(manifest['master']) != manifest['master_sha256']:
        raise ValueError('PIXEL64_MOTION_APPROVAL_MASTER_CHANGED')
    if manifest.get('approval_record'):
        from ...pipelines.pixel_static.approval import validate_static_master_approval
        if _sha(manifest['approval_record']) != manifest['approval_record_sha256']:
            raise ValueError('PIXEL64_MOTION_APPROVAL_MASTER_CHANGED')
        validate_static_master_approval(manifest['master'], manifest['approval_record'], resolver)
    elif (manifest.get('adoption') or {}).get('sha256') != manifest['master_sha256']:
        raise ValueError('PIXEL64_MOTION_MASTER_NOT_ADOPTED')


def build_animation(*, master, approval_record=None, video, selection_path, output, config, asset_id, adoption=None):
    """Adopted master + one motion video + reviewed selection -> 64px animation candidate."""
    from ..._ported.pixel_gate.analyzer import analyze_image
    from ..._ported.pixel_gate.report import write_report
    from ...motion.exports import write_engine_resources
    from ...motion.extractor import decode_direct_reference
    from ...providers.aseprite import AsepriteProvider
    master, video, output = Path(master).resolve(), Path(video).resolve(), Path(output).resolve()
    basis = check_master(master, approval_record, adoption)
    video_sha = _sha(video)
    selection = validate_selection(selection_path, video_sha)
    output.mkdir(parents=True, exist_ok=False)
    action = selection['action']
    manifest = {'kind': 'PIXEL64_MOTION_ANIMATION', 'asset_id': asset_id, 'action': action, 'loop': ACTIONS[action]['loop'],
                'durations_ms': selection['durations_ms'], 'status': 'RUNNING',
                'master': str(master), 'master_sha256': _sha(master), **basis, 'video': str(video), 'video_sha256': video_sha,
                'selection': str(Path(selection_path).resolve()), 'selection_sha256': selection['sha256'],
                'frames_selected': selection['frames'], 'fps': selection['fps'], 'steps': [], 'created_at': now()}
    write(output / 'animation_manifest.json', manifest)
    try:
        decoded = output / '010_frames'
        decode = decode_direct_reference(video, decoded, max(selection['frames']))
        paths = [decoded / f'frame_{i:04d}.png' for i in selection['frames']]
        if any(not p.is_file() for p in paths):
            raise ValueError('PIXEL64_MOTION_VIDEO_TOO_SHORT: selected frame beyond the decoded video')
        manifest['steps'].append({'step': 'decode', 'status': 'PASS', 'decoder': decode})
        report = pixelize(paths, master, output / '020_pixel64', action=action)
        manifest['steps'].append({'step': 'pixelize', 'status': 'PASS', 'report': str(output / '020_pixel64/pixelize_report.json'),
                                  'clipped_frames': [f['index'] for f in report['frames'] if f['clipped']],
                                  # Opaque background colour left inside the figure, for the reviewer (e.g. between the legs).
                                  'enclosed_background_pixels': [sum(r['pixels'] for r in f['enclosed_background'])
                                                                 for f in report['frames']]})
        frames = [Path(f['path']) for f in report['frames']]
        if selection['master_lock']:
            lock = lock_to_master(frames, master, output / '025_master_lock', **selection['master_lock'])
            frames = [Path(f['path']) for f in lock['frames']]
            manifest['steps'].append({'step': 'master_lock', 'status': 'PASS',
                                      'report': str(output / '025_master_lock/master_lock_report.json'),
                                      'offsets': [[r['offset'] for r in f['regions']] for f in lock['frames']],
                                      'master_background_pixels': [sum(r['master_background_pixels'] for r in f['regions'])
                                                                   for f in lock['frames']]})
        palette = report['master_geometry']['palette']
        width, height = report['master_geometry']['size']
        gates = []
        for frame in frames:
            gate = analyze_image(frame, max_colors=len(palette), allowed_palette=palette, target_width=width, target_height=height)
            write_report(gate, output / '030_pixel_gate' / frame.stem)
            gates.append(gate['status'])
        manifest['steps'].append({'step': 'pixel_gate', 'status': 'PASS' if all(g == 'PASS' for g in gates) else 'FAIL', 'frames': gates})
        if any(g != 'PASS' for g in gates):
            raise ValueError('PIXEL64_MOTION_PIXEL_GATE_FAILED: not every frame passed')
        duration = round(1000 / selection['fps'])
        # The Aseprite master uses the base frame time; per-frame times go to the engine files.
        export = AsepriteProvider(config).export(frames, output / '040_aseprite', asset_id, action, duration=duration)
        manifest['steps'].append({'step': 'aseprite', 'status': export['status'], 'master': export['master'],
                                  'exact_rgba_match': export['pixel_integrity']['exact_rgba_match']})
        engine = output / '050_engine'
        engine.mkdir()
        rects = pack_sheet(frames, engine / 'sprites.png', selection['frames'])
        write_engine_resources(engine, rects, float(selection['fps']), action=action, asset_id=asset_id,
                               loop=ACTIONS[action]['loop'], durations_ms=selection['durations_ms'],
                               placement={'animation_manifest': str(output / 'animation_manifest.json')})
        manifest['steps'].append({'step': 'engine_export', 'status': 'PASS', 'output': str(engine)})
        manifest.update(status='EXPORT_READY_REVIEW_REQUIRED', review='HUMAN_REQUIRED', game_ready=False)
    except Exception as exc:
        manifest.update(status='FAILED', error=str(exc))
        write(output / 'animation_manifest.json', manifest)
        raise
    write(output / 'animation_manifest.json', manifest)
    return manifest


VIDEO_WORKFLOW = 'deno_minimax_h3_r2v_8step'


def submit_video(reference_dir, output, *, seed, config, action='walk', motion_note=None):
    """One local MiniMax H3 R2V submission from a recorded reference. No retry: the run folder is reserved
    first and a failure is recorded there; a new attempt needs a new folder and is a separate run."""
    from ..._ported.comfy_bridge.runner import run_workflow
    from ..._ported.comfy_bridge.workflow_loader import load_workflow
    reference_dir, output = Path(reference_dir).resolve(), Path(output).resolve()
    reference = json.loads((reference_dir / 'reference.json').read_text(encoding='utf-8'))
    if _sha(reference['reference']) != reference['reference_sha256'] or _sha(reference['master']) != reference['master_sha256']:
        raise ValueError('PIXEL64_MOTION_REFERENCE_CHANGED: reference or master differs from reference.json')
    if type(seed) is not int or seed < 0:
        raise ValueError('PIXEL64_MOTION_SEED: an explicit nonnegative integer seed is required')
    if action not in ACTIONS:
        raise ValueError(f'PIXEL64_MOTION_ACTION: action must be one of {sorted(ACTIONS)}')
    note = None
    if motion_note is not None:
        # A per-character instruction, e.g. which hand holds the weapon. Recorded verbatim with the run.
        note = str(motion_note).strip()
        if not note or len(note) > 300:
            raise ValueError('PIXEL64_MOTION_NOTE: 1-300 characters')
    # References built before the background was recorded: read it from the opaque reference image itself.
    background = reference.get('background_rgb') or list(_border_color(_rgb(reference['reference'])))
    prompt = motion_prompt(action, background, note)
    workflow = load_workflow(VIDEO_WORKFLOW, Path(config.root) / 'config/workflows')
    output.mkdir(parents=True, exist_ok=False)
    record = {'kind': 'PIXEL64_MOTION_VIDEO_RUN', 'status': 'RESERVED', 'attempt': 1, 'retry': 'NONE',
              'workflow': VIDEO_WORKFLOW, 'workflow_sha256': workflow.sha256, 'workflow_version': workflow.version,
              'action': action, 'motion_note': motion_note, 'prompt_format': PROMPT_FORMAT, 'background_rgb': background,
              'prompt': prompt, 'seed': seed, 'reference': reference['reference'], 'reference_sha256': reference['reference_sha256'],
              'master_sha256': reference['master_sha256'], 'reserved_at': now()}
    write(output / 'video_run.json', record)
    started = __import__('time').monotonic()
    try:
        paths = run_workflow(config, workflow_name=VIDEO_WORKFLOW, prompt=prompt, seed=seed,
                             input_image=Path(reference['reference']), output_dir=output / 'video',
                             filename_prefix=f'assetpipe/pixel64_{action}')
    except Exception as exc:
        record.update(status='FAILED', error=str(exc), seconds=round(__import__('time').monotonic() - started, 1))
        write(output / 'video_run.json', record)
        raise
    videos = [Path(p) for p in paths if Path(p).suffix.lower() in ('.mp4', '.webm', '.mov')]
    record.update(status='COMPLETED' if len(videos) == 1 else 'FAILED', seconds=round(__import__('time').monotonic() - started, 1),
                  outputs=[{'path': str(p), 'sha256': _sha(p)} for p in paths], completed_at=now())
    if len(videos) != 1:
        record['error'] = f'PIXEL64_MOTION_VIDEO_OUTPUT: expected one video, got {len(videos)}'
    else:
        record['video'] = str(videos[0])
        record['video_sha256'] = _sha(videos[0])
    write(output / 'video_run.json', record)
    if record['status'] != 'COMPLETED':
        raise ValueError(record['error'])
    return record


def _delivery_files(run):
    files = [run / 'animation_manifest.json', run / '020_pixel64/pixelize_report.json']
    files += sorted((run / '040_aseprite').glob('*')) + sorted((run / '050_engine').glob('*'))
    return files


def approve_animation(run, *, reviewed_by, reason, aseprite_reviewed):
    """Human approval of a 64px walk candidate. Re-checks the static approval, the frame hashes in the
    pixelize report and that every gate passed, then pins every delivered file by hash."""
    from ...manifests import write_new
    if not aseprite_reviewed or not str(reviewed_by).strip() or not str(reason).strip():
        raise ValueError('PIXEL64_MOTION_APPROVAL_INCOMPLETE: Aseprite review, reviewer and reason are required')
    run = Path(run).resolve()
    manifest = json.loads((run / 'animation_manifest.json').read_text(encoding='utf-8'))
    if manifest.get('kind') != 'PIXEL64_MOTION_ANIMATION' or manifest.get('status') != 'EXPORT_READY_REVIEW_REQUIRED':
        raise ValueError('PIXEL64_MOTION_APPROVAL_STATUS: only an export-ready animation candidate can be approved')
    if any(step.get('status') != 'PASS' for step in manifest['steps']):
        raise ValueError('PIXEL64_MOTION_APPROVAL_GATE: a recorded step did not pass')
    recheck_master(manifest)
    report = json.loads((run / '020_pixel64/pixelize_report.json').read_text(encoding='utf-8'))
    if any(_sha(frame['path']) != frame['sha256'] for frame in report['frames']):
        raise ValueError('PIXEL64_MOTION_APPROVAL_FRAMES_CHANGED')
    record = {'schema_version': 1, 'status': 'APPROVED_PIXEL64_ANIMATION', 'asset_id': manifest['asset_id'], 'action': manifest['action'],
              'fps': manifest['fps'], 'frames_selected': manifest['frames_selected'],
              'static_approval_record': manifest['approval_record'], 'static_approval_record_sha256': manifest['approval_record_sha256'],
              'frames': [{'path': f['path'], 'sha256': f['sha256']} for f in report['frames']],
              'files': [{'path': str(p), 'sha256': _sha(p)} for p in _delivery_files(run)],
              'aseprite_reviewed': True, 'reviewed_by': str(reviewed_by).strip(), 'reason': str(reason).strip(),
              'approved_at': now(), 'game_ready': False}
    destination = run / 'animation_approval.json'
    write_new(destination, record)
    return record


def validate_animation_approval(run):
    """Every pinned file must still match; the master's adoption underneath must still hold."""
    run = Path(run).resolve()
    record = json.loads((run / 'animation_approval.json').read_text(encoding='utf-8'))
    if record.get('status') != 'APPROVED_PIXEL64_ANIMATION' or not record.get('aseprite_reviewed'):
        raise ValueError('PIXEL64_MOTION_APPROVAL_INVALID')
    for item in record['frames'] + record['files']:
        if not Path(item['path']).is_file() or _sha(item['path']) != item['sha256']:
            raise ValueError(f"PIXEL64_MOTION_APPROVAL_FILE_CHANGED: {item['path']}")
    manifest = json.loads((run / 'animation_manifest.json').read_text(encoding='utf-8'))
    if (record['static_approval_record'] != manifest.get('approval_record')
            or record['static_approval_record_sha256'] != manifest.get('approval_record_sha256')):
        raise ValueError('PIXEL64_MOTION_APPROVAL_MASTER_CHANGED')
    recheck_master(manifest)
    return record


def inspect_animation(run):
    """Re-read one animation run from disk and report what the delivered files actually contain.

    Read-only. Frame order and count, selected source indices, pivot, tag, per-frame and total
    time, loop, sheet bounds and every recorded frame hash are compared with the files. With a
    master lock the sheet is compared with the locked frames, never with the frames that went in.
    Returns {'problems': [codes], ...}; an empty list means the bundle matches its manifest.
    'LOOP_RULE' means the files loop an action that plays once (or the reverse).
    """
    from ...motion.exports import read_engine_resources
    run = Path(run).resolve()
    manifest = json.loads((run / 'animation_manifest.json').read_text(encoding='utf-8'))
    if manifest.get('kind') != 'PIXEL64_MOTION_ANIMATION' or manifest.get('action') not in ACTIONS:
        raise ValueError('PIXEL64_MOTION_INSPECT: not a Pixel64 animation manifest')
    action, selected = manifest['action'], manifest['frames_selected']
    problems = []
    report = json.loads((run / '020_pixel64/pixelize_report.json').read_text(encoding='utf-8'))
    rows = report['frames']
    locked = any(step.get('step') == 'master_lock' for step in manifest.get('steps', []))
    if locked:
        lock = json.loads((run / '025_master_lock/master_lock_report.json').read_text(encoding='utf-8'))
        inputs = [str(Path(row['path']).resolve()) for row in rows]
        if [row['source'] for row in lock['frames']] != inputs or lock.get('master_sha256') != manifest['master_sha256']:
            problems.append('MASTER_LOCK_INPUT')
        if any(not Path(row['path']).is_file() or _sha(row['path']) != row['sha256'] for row in rows):
            problems.append('FRAME_HASH')
        rows = lock['frames']
    frames = [Path(row['path']) for row in rows]
    if any(not path.is_file() or _sha(path) != row['sha256'] for path, row in zip(frames, rows)):
        problems.append('FRAME_HASH')
    if len(frames) != len(selected) or len(frames) not in ACTIONS[action]['counts']:
        problems.append('FRAME_COUNT')
    if any(not path.resolve().is_relative_to(run) for path in frames):
        problems.append('FRAME_OUTSIDE_RUN')
    engine = None
    try:
        engine = read_engine_resources(run / '050_engine', action=action, asset_id=manifest['asset_id'])
    except ValueError:
        problems.append('ENGINE_FILES')
    if engine and not problems:
        base = 1000 / float(manifest['fps'])
        expected = manifest.get('durations_ms') or [base] * len(frames)
        with Image.open(frames[0]) as image:
            width, height = image.size
        if engine['rects'] != [[i * width, 0, width, height] for i in range(len(frames))]:
            problems.append('SHEET_BOUNDS')
        if engine['sheet_size'] != [width * len(frames), height]:
            problems.append('SHEET_BOUNDS')
        if engine['source_frame_indices'] != selected:
            problems.append('SOURCE_INDICES')
        if engine['pivot'] != [width // 2, height]:
            problems.append('PIVOT')
        if engine['fps'] != float(manifest['fps']) or any(abs(a - b) > 1 for a, b in zip(engine['durations_ms'], expected)):
            problems.append('TIMING')
        if abs(engine['total_ms'] - sum(expected)) > len(frames):
            problems.append('TIMING')
        if 'SHEET_BOUNDS' not in problems:
            with Image.open(engine['files']['SHEET']) as image:
                sheet = np.asarray(image.convert('RGBA'))
            for i, path in enumerate(frames):
                with Image.open(path) as image:
                    if not np.array_equal(sheet[:, i * width:(i + 1) * width], np.asarray(image.convert('RGBA'))):
                        problems.append('SHEET_PIXELS')
                        break
        if engine['loop'] != ACTIONS[action]['loop'] or manifest.get('loop') != ACTIONS[action]['loop']:
            problems.append('LOOP_RULE')
    elif manifest.get('loop') != ACTIONS[action]['loop']:
        problems.append('LOOP_RULE')
    return {'action': action, 'loop': engine['loop'] if engine else manifest.get('loop'), 'frames': frames,
            'engine': engine, 'total_ms': engine['total_ms'] if engine else None,
            'problems': list(dict.fromkeys(problems))}
