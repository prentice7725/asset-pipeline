"""Checks on a reduced model, measured from the delivered GLB and its renders."""
import numpy as np
from PIL import Image

from . import glb
from .blender import VIEWS

SIDES = VIEWS[:4]
MAX_OPEN_EDGES = 0
TRIANGLE_TOLERANCE = 1.01  # Blender's decimation may stop a few faces above the target
ORIENTATION_MARGIN = 1.1  # another side must match the front image clearly better to fail


def _alpha(path):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGBA').getchannel('A')) > 127


def silhouette_difference(source, reduced):
    """Percent of the source outline's area that differs, per view and on average."""
    rows = {}
    for view in VIEWS:
        a, b = _alpha(source[view]), _alpha(reduced[view])
        if not a.any():
            raise ValueError(f'MODEL_3D_RENDER_EMPTY: the source model is not visible from {view}')
        rows[view] = round(100 * float((a ^ b).sum()) / float(a.sum()), 3)
    return {'views': rows, 'mean_percent': round(sum(rows.values()) / len(rows), 3)}


def _subject(image, mask):
    """The masked subject on black, cropped to its box and scaled to one common size."""
    rows, columns = np.where(mask)
    if not len(rows):
        raise ValueError('MODEL_3D_RENDER_EMPTY: no subject found for the orientation check')
    pixels = np.where(mask[..., None], np.asarray(image.convert('RGB')), 0).astype('u1')
    box = pixels[rows.min():rows.max() + 1, columns.min():columns.max() + 1]
    return np.asarray(Image.fromarray(box).resize((96, 96), Image.Resampling.BOX), float)


def orientation(front_image, renders):
    """Which rendered side looks most like the front reference (a subject on black, as sent to the model).

    glTF faces +Z, so it must be the front render. A model that looks alike from every side passes."""
    with Image.open(front_image) as image:
        image = image.convert('RGB')
        reference = _subject(image, np.asarray(image).max(2) > 12)
    differences = {}
    for side in SIDES:
        with Image.open(renders[side]) as image:
            differences[side] = round(float(np.abs(_subject(image, _alpha(renders[side])) - reference).mean()), 3)
    best = min(differences, key=differences.get)
    return {'expected': '+Z', 'best_match': best, 'mean_color_difference': differences,
            'front_is_plus_z': differences['front'] <= differences[best] * ORIENTATION_MARGIN}


def analyze(model, settings, *, source_renders, model_renders, front_image):
    """All checks with their limits. ``status`` is FAIL when any limit is exceeded."""
    measured = glb.measure(model)
    outline = silhouette_difference(source_renders, model_renders)
    facing = orientation(front_image, model_renders)
    size, textures = settings['texture_size'], measured['textures']
    checks = {
        'triangles': {'value': measured['triangles'], 'limit': int(settings['target_triangles'] * TRIANGLE_TOLERANCE)},
        'texture_count': {'value': len(textures), 'limit': 1},
        'texture_size': {'value': [[t['width'], t['height']] for t in textures], 'limit': [size, size]},
        'textures_embedded': {'value': bool(textures) and all(t['embedded'] for t in textures), 'limit': True},
        'front_is_plus_z': {'value': facing['front_is_plus_z'], 'limit': True},
        'open_edges': {'value': measured['open_edges'], 'limit': MAX_OPEN_EDGES},
        'silhouette_difference_percent': {'value': outline['mean_percent'],
                                          'limit': settings['max_silhouette_difference_percent']},
    }
    passed = {
        'triangles': 0 < checks['triangles']['value'] <= checks['triangles']['limit'],
        'texture_count': len(textures) == 1,
        'texture_size': bool(textures) and all([t['width'], t['height']] == [size, size] for t in textures),
        'textures_embedded': checks['textures_embedded']['value'],
        'front_is_plus_z': facing['front_is_plus_z'],
        'open_edges': measured['open_edges'] <= MAX_OPEN_EDGES,
        'silhouette_difference_percent': outline['mean_percent'] <= settings['max_silhouette_difference_percent'],
    }
    for name, ok in passed.items():
        checks[name]['status'] = 'PASS' if ok else 'FAIL'
    reasons = [f"{name}: {checks[name]['value']} (limit {checks[name]['limit']})" for name, ok in passed.items() if not ok]
    return {'step': 'model_3d_qa', 'status': 'FAIL' if reasons else 'PASS', 'reasons': reasons, 'checks': checks,
            'measured': measured, 'silhouette': outline, 'orientation': facing}
