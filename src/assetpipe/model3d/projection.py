"""Paint the reference views back onto the delivered model's texture.

The generator's texture is its own reconstruction: colors drift and small drawing (eyes, lettering, laces)
blurs. The reference views were given to it from a fixed camera rig, so each texel can look up its pixel.

For each view: render the current texture from the rig camera, shift the picture locally onto that render,
then take the picture's color where the surface is visible, faces the camera, is not next to an outline and
shows the same part. Texels no view reaches keep the generated texture, recolored to match the pictures.
"""
import io
import json
import math
import struct

import numpy as np
from PIL import Image

from . import glb

# Rig of ComfyUI's Pixal3DMultiViewConditioning: orbit at elevation 0, the unit cube spans 1/1.1 of the frame.
FIELD_OF_VIEW, FRAME_PAD = 20.0, 1.1
AZIMUTHS = {'front': 0, 'left': 90, 'back': 180, 'right': 270}
SIZE = 1024
MIN_OUTLINE_MATCH = .85  # a view whose outline overlaps the model less than this is not painted
BACKGROUND = 2  # crops have exact black around the subject; dark clothes are brighter than this
MAX_SHIFT = 12  # pixels a picture may be moved locally to meet the model
MAX_PART_DIFFERENCE = 35  # 0-255; above it the picture shows another part than the model does there


def rasterize(corners, values, size, depth=None):
    """Fill triangles. ``corners`` (F, 3, 2) pixels, ``values`` (F, 3, C); ``depth`` (F, 3) is 1/distance and
    turns on hidden-surface removal and perspective. Returns (image, covered)."""
    image = np.zeros((size, size, values.shape[2]))
    nearest = np.full((size, size), -np.inf)
    low = np.clip(np.floor(corners.min(1)).astype(int), 0, size - 1)
    high = np.clip(np.ceil(corners.max(1)).astype(int), 0, size - 1)
    for face, (a, b, c) in enumerate(corners):
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-9:
            continue
        window = np.s_[low[face, 1]:high[face, 1] + 1, low[face, 0]:high[face, 0] + 1]
        y, x = np.mgrid[window] + .5
        v = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / area
        w = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / area
        weights = np.stack([1 - v - w, v, w], -1)
        inside = (weights >= -1e-6).all(-1)
        if depth is None:
            near, filled = np.zeros(inside.shape), weights @ values[face]
        else:
            near = weights @ depth[face]
            inside &= near > nearest[window]
            filled = (weights * depth[face]) @ values[face] / np.where(near == 0, 1, near)[..., None]
        nearest[window][inside] = near[inside]
        image[window][inside] = filled[inside]
    return image, np.isfinite(nearest)


def sample(image, xy):
    """Bilinear lookup at pixel positions."""
    x = np.clip(xy[..., 0] - .5, 0, image.shape[1] - 1.001)
    y = np.clip(xy[..., 1] - .5, 0, image.shape[0] - 1.001)
    i, j = x.astype(int), y.astype(int)
    s, t = (x - i)[..., None], (y - j)[..., None]
    return ((image[j, i] * (1 - s) + image[j, i + 1] * s) * (1 - t)
            + (image[j + 1, i] * (1 - s) + image[j + 1, i + 1] * s) * t)


def box(image, radius):
    """Mean over a (2 radius + 1) square, zero outside."""
    for axis in (0, 1):
        pad = [(0, 0)] * image.ndim
        pad[axis] = (radius + 1, radius)
        total = np.cumsum(np.pad(image, pad), axis=axis)
        width = 2 * radius + 1
        image = (np.take(total, range(width, total.shape[axis]), axis) - np.take(total, range(total.shape[axis] - width), axis)) / width
    return image


def camera(points, view):
    """Rig camera: (pixel positions, distance along the view axis)."""
    angle, half = math.radians(AZIMUTHS[view]), math.tan(math.radians(FIELD_OF_VIEW) / 2)
    back = np.array([math.sin(angle), 0, math.cos(angle)])
    right = np.array([math.cos(angle), 0, -math.sin(angle)])
    distance = FRAME_PAD * .5 / half - points @ back
    scale = .5 * SIZE / half / distance
    return np.stack([SIZE / 2 + scale * (points @ right), SIZE / 2 - scale * points[..., 1]], -1), distance


def local_shift(picture, render, both):
    """Per pixel, where in ``picture`` the thing at that pixel of ``render`` is, as a smooth (x, y) offset."""
    step = 4
    small = [box(item, 2)[::step, ::step] for item in (picture, render)]
    mask = both[::step, ::step].astype(float)
    reach = MAX_SHIFT // step
    # Colors differ between the two, so edges are compared, not colors.
    edges = []
    for item in small:
        gray = item.mean(2)
        edges.append(np.stack([np.gradient(gray, axis=0), np.gradient(gray, axis=1)], -1))
    moves, costs = [], []
    for y in range(-reach, reach + 1):
        for x in range(-reach, reach + 1):
            moved = np.roll(edges[0], (-y, -x), (0, 1))
            cost = np.abs(moved - edges[1]).sum(2) * mask
            costs.append(box(cost, 6) / np.maximum(box(mask, 6), .05) + .05 * math.hypot(x, y))
            moves.append((x * step, y * step))
    costs = np.stack(costs, -1)
    share = np.exp(-(costs - costs.min(-1, keepdims=True)) / .3)
    offset = share @ np.array(moves, float) / share.sum(-1, keepdims=True)
    offset = box(offset * mask[..., None], 5) / np.maximum(box(mask, 5), .05)[..., None]
    y, x = np.mgrid[:SIZE, :SIZE] + .5
    return sample(offset, np.stack([x, y], -1) / step)


def _terms(color):
    r, g, b = np.moveaxis(color / 255, -1, 0)
    return np.stack([np.ones_like(r), r, g, b, r * r, g * g, b * b, r * g, g * b, r * b], -1)


def _color_match(source, target):
    """Least-squares color curve from the generated texture to the pictures, held near identity."""
    identity = np.zeros((10, 3))
    identity[1:4] = np.eye(3)
    fit = np.linalg.lstsq(np.concatenate([_terms(source), 3 * np.eye(10)]),
                          np.concatenate([target / 255, 3 * identity]), rcond=None)[0]
    return lambda color: np.clip(_terms(color) @ fit, 0, 1) * 255


def _read(path):
    document, binary = glb._chunks(path)
    if len(document.get('meshes', [])) != 1 or len(document['meshes'][0]['primitives']) != 1 or len(document.get('images', [])) != 1:
        raise ValueError('MODEL_3D_PROJECTION_UNSUPPORTED: expected one mesh, one primitive and one texture')
    primitive = document['meshes'][0]['primitives'][0]
    matrix = next(glb._instances(document))[1]
    get = lambda name: np.array(glb._accessor(document, binary, primitive['attributes'][name]), float)
    points = get('POSITION') @ matrix[:3, :3].T + matrix[:3, 3]
    normals = get('NORMAL') @ np.linalg.inv(matrix[:3, :3])
    faces = np.array(glb._accessor(document, binary, primitive['indices'])).reshape(-1, 3).astype(int)
    view = document['bufferViews'][document['images'][0]['bufferView']]
    start = view.get('byteOffset', 0)
    with Image.open(io.BytesIO(binary[start:start + view['byteLength']])) as image:
        texture = np.asarray(image.convert('RGB'), float)
    return document, binary, faces, points, normals, get('TEXCOORD_0'), texture


def _write(path, document, binary, texture):
    """The same GLB with only the texture's bytes replaced."""
    stream = io.BytesIO()
    kind = document['images'][0]['mimeType'].split('/')[1].upper()
    Image.fromarray(texture).save(stream, kind, **({'quality': 90, 'method': 6} if kind == 'WEBP' else {}))
    target, parts, offset = document['images'][0]['bufferView'], [], 0
    for index, view in enumerate(document['bufferViews']):
        start = view.get('byteOffset', 0)
        body = stream.getvalue() if index == target else binary[start:start + view['byteLength']]
        view.update(byteOffset=offset, byteLength=len(body))
        parts.append(body + b'\0' * (-len(body) % 4))
        offset += len(parts[-1])
    document['buffers'][0]['byteLength'] = offset
    text = json.dumps(document, separators=(',', ':')).encode()
    text += b' ' * (-len(text) % 4)
    path.write_bytes(struct.pack('<4sII', b'glTF', 2, 28 + len(text) + offset) + struct.pack('<I4s', len(text), b'JSON')
                     + text + struct.pack('<I4s', offset, b'BIN\0') + b''.join(parts))


def project(source, pictures, output):
    """Write ``output``: the GLB ``source`` with ``pictures`` ({view: png on black, as sent to the model}) painted on.

    Returns what was done per view. A view that does not line up is reported as SKIPPED, not forced."""
    document, binary, faces, points, normals, uv, texture = _read(source)
    size = len(texture)
    surface, covered = rasterize(uv[faces] * size, np.concatenate([points, normals], 1)[faces], size)
    position, normal = surface[..., :3], surface[..., 3:]
    normal = normal / np.maximum(np.linalg.norm(normal, axis=-1, keepdims=True), 1e-9)
    total, weights = np.zeros_like(texture), np.zeros((size, size))
    rows = {}
    seen = []
    for view, path in pictures.items():
        with Image.open(path) as image:
            picture = np.asarray(image.convert('RGB').resize((SIZE, SIZE)), float)
        xy, distance = camera(points, view)
        drawn, shown = rasterize(xy[faces], np.concatenate([uv, distance[:, None]], 1)[faces], SIZE, 1 / distance[faces])
        subject = picture.max(2) > BACKGROUND
        match = float((subject & shown).sum() / max((subject | shown).sum(), 1))
        rows[view] = {'outline_match': round(match, 4), 'status': 'PAINTED' if match >= MIN_OUTLINE_MATCH else 'SKIPPED'}
        if match < MIN_OUTLINE_MATCH:
            continue
        render = sample(texture, drawn[..., :2] * size) * shown[..., None]
        seen.append((view, picture, subject, shown, render, np.where(shown, drawn[..., 2], np.inf)))
    if not seen:
        return {'status': 'SKIPPED', 'views': rows}
    # One color curve for the whole model, from pixels where picture and model overlap.
    pairs = [(render[both], picture[both]) for _, picture, subject, shown, render, _ in seen
             for both in [box((subject & shown).astype(float), 6) > .999]]
    recolor = _color_match(np.concatenate([a for a, _ in pairs]), np.concatenate([b for _, b in pairs]))
    base = recolor(texture)
    for view, picture, subject, shown, render, depth in seen:
        both = subject & shown
        offset = local_shift(picture * both[..., None], render * both[..., None], both)
        y, x = np.mgrid[:SIZE, :SIZE] + .5
        aligned = sample(picture, np.stack([x, y], -1) + offset)
        inner = sample(subject[..., None].astype(float), np.stack([x, y], -1) + offset)[..., 0] * shown
        mean = np.maximum(box(inner, 4), .05)[..., None]
        apart = np.abs(box((aligned - recolor(render)) * inner[..., None], 4) / mean).max(2)
        same = np.clip(2 - apart / MAX_PART_DIFFERENCE, 0, 1)
        away_from_outline = np.clip((box(inner, 9) - .75) / .25, 0, 1)  # drawings have rim light there
        front = depth.copy()  # the nearest surface around each pixel; texels just behind it sit at an inner outline
        for axis in (0, 1):
            front = np.min([np.roll(front, move, axis) for move in range(-4, 5)], axis=0)
        place, reach = camera(position, view)
        inside = covered & ((place > 1) & (place < SIZE - 1)).all(-1)
        angle = math.radians(AZIMUTHS[view])
        toward = np.array([math.sin(angle), 0, math.cos(angle)]) * camera(np.zeros(3), view)[1] - position
        facing = (normal * toward).sum(-1) / np.linalg.norm(toward, axis=-1)
        column, row = np.clip(place.astype(int), 0, SIZE - 1).transpose(2, 0, 1)
        weight = (inside * (reach - front[row, column] < .02) * np.clip((facing - .45) / .35, 0, 1)
                  * box(same * away_from_outline, 2)[row, column])
        total += sample(aligned, place) * (weight ** 4)[..., None]  # the best view wins; averaging would ghost
        weights = np.maximum(weights, weight)
        rows[view]['texels_percent'] = round(100 * float((weight > .5).sum() / covered.sum()), 1)
        rows[view]['largest_shift_pixels'] = round(float(np.linalg.norm(offset[both], axis=-1).max()), 1)
        rows[view]['_power'] = weight ** 4
    power = sum(row.pop('_power') for row in rows.values() if '_power' in row)
    painted = total / np.maximum(power, 1e-12)[..., None]
    share = np.clip(weights * 2, 0, 1)[..., None]
    result = base * (1 - share) + painted * share
    # Texture filtering reads past UV borders: grow the colors outward one texel at a time.
    known = covered.astype(float)[..., None]
    for _ in range(4):
        near = box(known, 1)
        grown = box(result * known, 1) / np.maximum(near, 1e-9)
        result = np.where(known > 0, result, np.where(near > 1e-9, grown, result))
        known = (near > 1e-9).astype(float)
    _write(output, document, binary, np.clip(np.round(result), 0, 255).astype('u1'))
    return {'status': 'PAINTED', 'views': rows, 'painted_percent': round(100 * float((share[..., 0] * covered).sum() / covered.sum()), 1)}
