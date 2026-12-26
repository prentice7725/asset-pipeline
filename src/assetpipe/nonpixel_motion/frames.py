"""Image work of NONPIXEL_ANIMATION: key backdrop, soft matte, frame choice and placement in the cell.

Drawn art has soft edges, so background is removed as a colour mixture and every frame is scaled with its
alpha. One transform is shared by all frames of a clip: movement in the video stays movement in the sprite,
and drift is reported rather than hidden."""
import numpy as np
from PIL import Image, ImageDraw

from ..motion.cycle import find_cycle, thumbnails
from . import ACTIONS

KEYS = {'green': (0, 255, 0), 'magenta': (255, 0, 255), 'blue': (0, 0, 255)}  # tried in this order
CANVAS = 768                # the video workflow's frame
FIGURE_HEIGHT = 0.58        # of the canvas; leaves room for a raised weapon or a fall
FLOOR = 0.84                # the feet, as a share of the canvas height
FLAT_TOLERANCE = 24         # largest channel difference still counted as an opaque image's plain background
FLAT_SHARE = 0.97           # share of the border that must be plain
ENCLOSED_MIN = 24           # smaller specks of background colour inside the figure are not listed
KEY_LIMIT = 110             # a figure with more of the key colour than this cannot be told from the backdrop
SAME_POSE = 0.08            # area for its height may differ this much in the reference pose
SOLID = 0.5
JUMP_LIMIT = 0.3             # one video step holding more of a single action's movement skipped the in-between drawings
HALF_BREATH = (12, 28)       # video frames between breathing in and out
DETACHED_LIMIT = 0.004      # loose shapes above this share of the figure are reported
SHIFT_LIMIT = 2.0           # cell pixels a planted foot may move before it is reported


def excess(rgb, key):
    """How much a pixel leans to the key colour: 255 on the pure backdrop, 0 or less on neutral colours."""
    r, g, b = (rgb[..., i].astype(np.float32) for i in range(3))
    if key == 'green':
        return g - np.maximum(r, b)
    if key == 'blue':
        return b - np.maximum(r, g)
    return np.minimum(r, b) - g


def _bbox(mask):
    ys, xs = np.nonzero(mask)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(ys) else None


def read_reference(path, holes=()):
    """RGBA figure cropped to its box, and what was found. An opaque image needs a plain background; background
    enclosed by the figure is cleared only at the given seed points, since it may be a highlight or eye white."""
    with Image.open(path) as image:
        rgba = np.asarray(image.convert('RGBA')).copy()
    found = {'source_size': [rgba.shape[1], rgba.shape[0]], 'background': 'TRANSPARENT', 'enclosed_background': []}
    if holes and rgba[..., 3].min() < 255:
        raise ValueError('NONPIXEL_MOTION_HOLES: motion.holes only applies to an opaque image')
    if rgba[..., 3].min() == 255:
        from ..pixel.transparent import _label4, _region, edge_connected
        rgb = rgba[..., :3].astype(np.int16)
        border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
        background = np.median(border, axis=0)
        if (np.abs(border - background).max(axis=1) <= FLAT_TOLERANCE).mean() < FLAT_SHARE:
            raise ValueError('NONPIXEL_MOTION_REFERENCE_BACKGROUND: the character image needs a transparent or plain '
                             'single-colour background, with the whole figure inside the picture')
        same = np.abs(rgb - background).max(axis=2) <= FLAT_TOLERANCE
        outside = edge_connected(same)
        labels, count = _label4(same & ~outside)
        for x, y in holes:
            if not (0 <= x < rgb.shape[1] and 0 <= y < rgb.shape[0]) or not labels[y, x]:
                raise ValueError(f'NONPIXEL_MOTION_HOLES: {[x, y]} is not background enclosed by the figure')
        cleared = {int(labels[y, x]) for x, y in holes}
        outside |= np.isin(labels, sorted(cleared))
        # The outermost ring is mixed with the old background and would show as a halo.
        grown = outside.copy()
        for axis in (0, 1):
            for step in (-1, 1):
                grown |= np.roll(outside, step, axis=axis)
        rgba[..., 3] = np.where(grown, 0, 255)
        # Background seen between arm and body, or a real highlight: kept, and reported with a seed point.
        left = [_region(labels, i) for i in range(1, count + 1) if i not in cleared]
        found.update(background='PLAIN', background_rgb=[int(v) for v in background],
                     enclosed_background=sorted((r for r in left if r['pixels'] >= ENCLOSED_MIN),
                                                key=lambda r: -r['pixels'])[:12])
    box = _bbox(rgba[..., 3] >= 128)
    if box is None or box[3] - box[1] < 64:
        raise ValueError('NONPIXEL_MOTION_REFERENCE_EMPTY: no figure at least 64 px tall was found in the image')
    if found['background'] == 'TRANSPARENT' and (rgba[[0, -1], :, 3] >= 128).any(axis=1).any():
        found['touches_edge'] = True
    figure = rgba[box[1]:box[3], box[0]:box[2]]
    solid = figure[..., :3][figure[..., 3] >= 250]
    lean = {key: float(np.percentile(excess(solid, key), 99.5)) for key in KEYS} if len(solid) else {}
    key = next((k for k in KEYS if lean and lean[k] <= 40), min(lean, key=lean.get) if lean else None)
    if key is None or lean[key] > KEY_LIMIT:
        raise ValueError('NONPIXEL_MOTION_KEY_CONFLICT: the figure has strong green, magenta and blue areas, so no '
                         'backdrop colour can be told from it')
    return figure, {**found, 'bbox': list(box), 'key': key, 'key_excess': round(max(0.0, lean[key]), 1)}


def compose_reference(figure, found):
    """The figure on its key colour, standing on the floor line of the video frame. Returns (image, geometry)."""
    scale = min(CANVAS * FIGURE_HEIGHT / figure.shape[0], CANVAS * 0.8 / figure.shape[1])
    size = (max(1, round(figure.shape[1] * scale)), max(1, round(figure.shape[0] * scale)))
    small = resample(figure[..., :3].astype(np.float32), figure[..., 3].astype(np.float32) / 255,
                     (0, 0, figure.shape[1], figure.shape[0]), size)
    alpha = small[..., 3].astype(np.float32) / 255
    shape = pose(alpha)
    left, top = round(CANVAS / 2 - shape['feet_x']), round(CANVAS * FLOOR) - size[1]
    left = min(max(left, 8), CANVAS - 8 - size[0])
    canvas = Image.new('RGBA', (CANVAS, CANVAS), (*KEYS[found['key']], 255))
    canvas.alpha_composite(Image.fromarray(small, 'RGBA'), (left, top))
    return canvas.convert('RGB'), {'height': shape['bottom'] - shape['top'], 'area': shape['area']}


def pose(alpha):
    """Where a figure stands: solid box, area and the middle of its feet (lowest twelfth)."""
    solid = alpha >= SOLID
    box = _bbox(solid)
    if box is None:
        return None
    # Averaged over pixels, so that a hanging sword's tip hardly counts next to the shoes.
    band = np.nonzero(solid[box[3] - max(1, round((box[3] - box[1]) * 0.08)):box[3]])[1]
    return {'left': box[0], 'top': box[1], 'right': box[2], 'bottom': box[3], 'area': float(alpha.sum()),
            'feet_x': float(band.mean()) + 0.5}


def despill(colour, key, key_excess):
    """Take out backdrop tint beyond what the figure's own colours have."""
    colour = colour.astype(np.float32)
    spill = np.maximum(0, excess(colour, key) - key_excess)
    for channel in {'green': (1,), 'blue': (2,), 'magenta': (0, 2)}[key]:
        colour[..., channel] -= spill
    return np.clip(colour, 0, 255)


def detached(alpha):
    """Share of the figure that hangs loose from its largest part: sparks, dust or a slash the video added."""
    from ..pixel.transparent import _label4
    labels, count = _label4(alpha >= 64)
    sizes = np.bincount(labels.ravel())[1:] if count else np.zeros(1)
    return float(1 - sizes.max() / max(1, sizes.sum()))


def matte(rgb, key, key_excess):
    """(colour, alpha) of the figure on a key backdrop. A pixel is treated as a mixture of figure and backdrop."""
    rgb = rgb.astype(np.float32)
    border = np.concatenate([rgb[:4].reshape(-1, 3), rgb[:, :4].reshape(-1, 3), rgb[:, -4:].reshape(-1, 3)])
    background = np.median(border, axis=0)
    full = float(excess(background[None], key)[0])
    low = key_excess + 12
    if full < low + 60:
        raise ValueError(f'NONPIXEL_MOTION_BACKDROP_LOST: the video did not keep the plain {key} backdrop')
    lean = excess(rgb, key)
    alpha = 1 - np.clip((lean - low) / (full * 0.9 - low), 0, 1)
    alpha[alpha < 0.04] = 0
    colour = np.clip((rgb - (1 - alpha[..., None]) * background) / np.maximum(alpha[..., None], 0.04), 0, 255)
    return despill(colour, key, key_excess), alpha


def resample(colour, alpha, box, size):
    """RGBA uint8 of ``box`` at ``size``. Colour is weighted by alpha, so nothing bleeds in from outside."""
    height, width = alpha.shape
    pad = int(np.ceil(max(0, -box[0], -box[1], box[2] - width, box[3] - height)))
    planes = [colour[..., i] * alpha for i in range(3)] + [alpha]
    out = [np.asarray(Image.fromarray(np.pad(plane, pad).astype(np.float32), 'F').resize(
        size, Image.BICUBIC, box=tuple(v + pad for v in box))) for plane in planes]
    a = np.clip(out[3], 0, 1)
    rgb = np.stack([np.where(a > 0.004, plane / np.maximum(a, 0.004), 0) for plane in out[:3]], axis=2)
    return np.dstack([np.clip(np.rint(rgb), 0, 255), np.rint(a * 255)]).astype(np.uint8)


def there_and_back(small, count):
    """Breathing too faint to show a period: go from one end of the breath to the other and back the same way.
    The loop closes by construction, and breathing looks the same in both directions."""
    pairs = [(float(np.abs(small[a] - small[b]).mean()), a, b) for a in range(len(small))
             for b in range(a + HALF_BREATH[0], min(len(small), a + HALF_BREATH[1] + 1))]
    if not pairs:
        raise ValueError('NONPIXEL_MOTION_VIDEO_TOO_SHORT: the video is too short for an idle loop')
    _, first, last = max(pairs)
    return {'method': 'THERE_AND_BACK', 'clear': True, 'start': first, 'span': 2 * (last - first),
            'frames': [first + round((last - first) * (1 - abs(1 - 2 * i / count))) for i in range(count)]}


def choose_frames(paths, action, count):
    """Source frames for the sprite, picked from movement alone. A person can replace them with motion.frames."""
    spec, small = ACTIONS[action], thumbnails(paths)
    if len(small) < count:
        raise ValueError('NONPIXEL_MOTION_VIDEO_TOO_SHORT: the video has fewer frames than the animation needs')
    if spec['loop']:
        found = find_cycle(small, *spec['cycle'])
        clear = found['clear']
        if action == 'idle' and not clear:
            return there_and_back(small, count)
        if 'length' not in found:
            # No repeating length at all: the whole clip is the least arbitrary stretch.
            found = {'length': len(small), 'start': 0}
        length, start = found['length'], found['start']
        return {'method': 'CYCLE', 'clear': clear, 'relative_score': found.get('relative_score'), 'start': start,
                'span': length, 'frames': [start + int(i * length / count) for i in range(count)]}
    step = np.array([0.0] + [float(np.abs(a - b).mean()) for a, b in zip(small, small[1:])])
    if step.max() <= 0:
        raise ValueError('NONPIXEL_MOTION_STILL: nothing moves in the video')
    moving = np.nonzero(step > 0.12 * step.max())[0]
    first, last = max(0, int(moving[0]) - 1), int(moving[-1])
    if last - first + 1 < count:
        first, last = max(0, last + 1 - count), max(last, count - 1)
    # Equal amounts of movement between frames: a fast strike gets as many drawings as the slow wind-up.
    travelled = np.cumsum(step[first:last + 1])
    travelled = travelled + np.arange(len(travelled)) * 1e-6
    picks = [first + int(np.abs(travelled - goal).argmin()) for goal in np.linspace(travelled[0], travelled[-1], count)]
    for i in range(1, count):
        picks[i] = max(picks[i], picks[i - 1] + 1)
    for i in range(count - 1, -1, -1):
        picks[i] = min(picks[i], last - (count - 1 - i))
    inside = step[first + 1:last + 1]
    chosen = {'method': 'MOVEMENT', 'clear': True, 'start': first, 'span': last - first + 1, 'frames': picks,
              'largest_step': {'video_frame': first + 1 + int(inside.argmax()), 'share': round(float(inside.max() / inside.sum()), 3)}}
    if action == 'attack':
        # The strike is where the pose is furthest from the opening one; the fastest step can be the return.
        away = [float(np.abs(small[frame] - small[first]).mean()) for frame in picks]
        chosen['hit_frame_suggestion'] = next(i for i, far in enumerate(away) if far >= 0.9 * max(away))
    return chosen


def video_size(first, geometry, measured):
    """How large the video drew the figure, against the reference. Returns (ratio, basis).

    The video usually opens on the reference pose; its height is then exact. Otherwise the figure's area is
    used, which a raised sword or bent knees change far less than its height."""
    if first is not None:
        height, area = (first['bottom'] - first['top']) / geometry['height'], first['area'] / geometry['area']
        if abs(area / height ** 2 - 1) <= SAME_POSE and 0.5 < height < 1.5:
            return height, 'OPENING_POSE_HEIGHT'
    return float(np.sqrt(np.median([p['area'] for p in measured]) / geometry['area'])), 'FIGURE_AREA'


def place(frames, geometry, chosen, reference, *, opening, planted, loop):
    """Cut every frame to the cell with one shared scale and anchor.

    ``opening`` is the alpha of the video's first frame. A loop is anchored where its feet are over all its
    frames, a one-time action on its first frame, where the figure stands."""
    cell, (pivot_x, pivot_y), poses = chosen['cell_size'], chosen['pivot'], [pose(alpha) for _, alpha in frames]
    if any(p is None for p in poses):
        raise ValueError(f'NONPIXEL_MOTION_FRAME_EMPTY: no figure in chosen frame {poses.index(None)}')
    measured = poses if loop else poses[:1]
    size, basis = video_size(pose(opening), geometry, measured)
    scale = chosen['subject_height'] / (geometry['height'] * size)
    bottoms = [p['bottom'] for p in measured]
    floor = float(np.median(bottoms) if planted or not loop else np.percentile(bottoms, 90))
    anchor = float(np.median([p['feet_x'] for p in measured]))
    left, top = anchor - pivot_x / scale, floor - pivot_y / scale
    window = (left, top, left + cell / scale, top + cell / scale)
    images, rows = [], []
    for (colour, alpha), p in zip(frames, poses):
        rgba = resample(colour, alpha, window, (cell, cell))
        rgba[..., :3] = np.rint(despill(rgba[..., :3], reference['key'], reference['key_excess']))
        images.append(Image.fromarray(rgba, 'RGBA'))
        outside = [side for side, out in (('left', p['left'] < window[0]), ('top', p['top'] < window[1]),
                                          ('right', p['right'] > window[2]), ('bottom', p['bottom'] > window[3])) if out]
        rows.append({'outside_cell': outside, 'detached_share': round(detached(rgba[..., 3]), 4),
                     'floor_shift_px': round((p['bottom'] - floor) * scale, 1),
                     'feet_shift_px': round((p['feet_x'] - anchor) * scale, 1),
                     'height_px': round((p['bottom'] - p['top']) * scale, 1)})
    return images, {'scale': round(scale, 5), 'video_size_ratio': round(size, 3), 'size_basis': basis,
                    'window': [round(v, 2) for v in window],
                    'frames': rows}


def contact_sheet(paths, chosen, output, *, columns=8, thumb=128):
    """Every video frame with its number, the chosen ones starred, for picking other frames by hand."""
    sheet = Image.new('RGB', (columns * thumb, -(-len(paths) // columns) * (thumb + 16)), (40, 40, 40))
    draw = ImageDraw.Draw(sheet)
    for i, path in enumerate(paths):
        x, y, star = (i % columns) * thumb, (i // columns) * (thumb + 16), i in chosen
        with Image.open(path) as image:
            sheet.paste(image.convert('RGB').resize((thumb, thumb), Image.BILINEAR), (x, y + 16))
        draw.text((x + 3, y + 2), f'{i} *' if star else str(i), fill=(0, 255, 120) if star else (255, 255, 0))
    sheet.save(output)


def previews(images, pivot, fps, loop, sheet_path, gif_path):
    """A strip on dark and light with the pivot marked, and a GIF at playing speed. For looking, not for the game."""
    cell = images[0].width
    strip = Image.new('RGB', (cell * len(images), cell * 2 + 16), (40, 40, 40))
    draw = ImageDraw.Draw(strip)
    for row, shade in enumerate(((62, 66, 72), (214, 208, 196))):
        for i, image in enumerate(images):
            tile = Image.new('RGBA', (cell, cell), (*shade, 255))
            tile.alpha_composite(image)
            strip.paste(tile.convert('RGB'), (i * cell, 16 + row * cell))
            x, y = i * cell + pivot[0], 16 + row * cell + pivot[1]
            draw.line([(i * cell, y), ((i + 1) * cell - 1, y)], fill=(255, 90, 90))
            draw.line([(x, y - 4), (x, y + 4)], fill=(255, 90, 90))
    for i in range(len(images)):
        draw.text((i * cell + 3, 2), str(i), fill=(255, 255, 0))
    strip.save(sheet_path)
    shown = []
    for image in images:
        tile = Image.new('RGBA', image.size, (128, 132, 126, 255))
        tile.alpha_composite(image)
        shown.append(tile.convert('RGB').quantize(255))
    # A one-time action rests on its last frame before the preview starts over.
    times = [round(1000 / fps)] * len(shown)
    if not loop:
        times[-1] += 700
    shown[0].save(gif_path, save_all=True, append_images=shown[1:], duration=times, loop=0, disposal=2)
