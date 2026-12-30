"""Check a rigged GLB against the model it was made from: nothing else changed, and the skin is usable."""
import numpy as np

from . import glb

# Without these a humanoid animation has nothing to drive.
BONES = ('Hips', 'Spine', 'Head', *(side + part for side in ('Left', 'Right') for part in ('Arm', 'ForeArm', 'UpLeg', 'Leg', 'Foot')))
# A model without a neck or with guns for hands still moves well.
OPTIONAL_BONES = ('Neck', 'LeftHand', 'RightHand')
# Poppy without a bag, seeds 0-2: at most 1.3%. Poppy with her bag fused to her hand: 4.4% and more.
MAX_STRETCHED_PERCENT = 2.0
MAX_REST_SHIFT = 0.001  # of the model's largest side


def _values(document, binary, index):
    value = glb._accessor(document, binary, index)
    if document['accessors'][index].get('normalized') and value.dtype.kind in 'iu':
        return value / np.iinfo(value.dtype).max
    return value


def _primitives(document):
    return [primitive for mesh in document.get('meshes', []) for primitive in mesh['primitives']]


def _pictures(document, binary):
    views = [document['bufferViews'][item['bufferView']] if 'bufferView' in item else None for item in document.get('images', [])]
    return [view and binary[view.get('byteOffset', 0):view.get('byteOffset', 0) + view['byteLength']] for view in views]


def _same(source, rigged):
    """Which of the source's mesh data and textures differ in the rigged file."""
    (before, before_bin), (after, after_bin) = source, rigged
    old, new = _primitives(before), _primitives(after)
    if len(old) != len(new):
        return ['meshes']
    changed = set()
    for a, b in zip(old, new):
        pairs = {name: (index, b['attributes'].get(name)) for name, index in a['attributes'].items()}
        if 'indices' in a:
            pairs['indices'] = (a['indices'], b.get('indices'))
        for name, (left, right) in pairs.items():
            if right is None or not np.array_equal(_values(before, before_bin, left), _values(after, after_bin, right)):
                changed.add(name)
    if _pictures(before, before_bin) != _pictures(after, after_bin):
        changed.add('textures')
    return sorted(changed)


def _worlds(document):
    nodes, worlds = document['nodes'], {}
    children = {child for node in nodes for child in node.get('children', [])}
    pending = [(index, np.eye(4)) for index in range(len(nodes)) if index not in children]
    while pending:
        index, parent = pending.pop()
        worlds[index] = parent @ glb._node_matrix(nodes[index])
        pending += [(child, worlds[index]) for child in nodes[index].get('children', [])]
    return worlds


def _points(document, binary):
    """World positions as the scene shows them, without skinning."""
    return np.concatenate([glb._accessor(document, binary, primitive['attributes']['POSITION']).astype(float) @ world[:3, :3].T + world[:3, 3]
                           for mesh, world in glb._instances(document) for primitive in document['meshes'][mesh]['primitives']])


def _skin(document, binary):
    """Joint names, joint positions, the skinned rest positions and the weight sum of every vertex."""
    worlds, names, places, rest, sums = _worlds(document), [], {}, [], []
    for node in document['nodes']:
        if 'mesh' not in node:
            continue
        if 'skin' not in node:
            raise ValueError('RIG_INVALID: a mesh has no skin')
        skin = document['skins'][node['skin']]
        joints = np.array([worlds[index] for index in skin['joints']])
        for index in skin['joints']:
            name = document['nodes'][index].get('name', '').split(':')[-1]
            if name not in places:
                names.append(name)
            places[name] = worlds[index][:3, 3]
        inverse = (_values(document, binary, skin['inverseBindMatrices']).astype(float).reshape(-1, 4, 4).transpose(0, 2, 1)
                   if 'inverseBindMatrices' in skin else np.tile(np.eye(4), (len(joints), 1, 1)))
        for primitive in document['meshes'][node['mesh']]['primitives']:
            attributes = primitive['attributes']
            if 'JOINTS_0' not in attributes or 'WEIGHTS_0' not in attributes:
                raise ValueError('RIG_INVALID: a mesh has no skin weights')
            local = glb._accessor(document, binary, attributes['POSITION']).astype(float)
            total, moved = np.zeros(len(local)), np.zeros((len(local), 3))
            for number in range(sum(name.startswith('JOINTS_') for name in attributes)):
                used = glb._accessor(document, binary, attributes[f'JOINTS_{number}']).astype(int)
                weights = _values(document, binary, attributes[f'WEIGHTS_{number}']).astype(float)
                if used.max() >= len(joints):
                    raise ValueError('RIG_INVALID: a vertex uses a bone that does not exist')
                matrices = (joints @ inverse)[used]
                spots = np.einsum('vkij,vj->vki', matrices[:, :, :3, :3], local) + matrices[:, :, :3, 3]
                moved += (spots * weights[:, :, None]).sum(1)
                total += weights.sum(1)
            rest.append(moved)
            sums.append(total)
    if not rest:
        raise ValueError('RIG_INVALID: the file has no skinned mesh')
    return names, places, np.concatenate(rest), np.concatenate(sums)


def _layout(places):
    """Bones on the wrong side or upside down: the model was read as another creature."""
    problems = [f'{part} is not left of the right one' for part in ('Arm', 'ForeArm', 'UpLeg', 'Foot')
                if places['Left' + part][0] <= places['Right' + part][0]]
    for upper, lower in (('Head', 'Hips'), ('Hips', 'LeftFoot'), ('Hips', 'RightFoot')):
        if places[upper][1] <= places[lower][1]:
            problems.append(f'{upper} is not above {lower}')
    return problems


def analyze(source, rigged, stretch):
    """``stretch`` is {pose: {'stretched_percent', 'max_ratio'}} from the posed model."""
    before, after = glb._chunks(source), glb._chunks(rigged)
    changed = _same(before, after)
    names, places, rest, sums = _skin(*after)
    shown = _points(*before)
    size = float(np.ptp(shown, axis=0).max()) or 1.0
    # The two lists can hold several meshes in a different order; sorting each axis makes them comparable.
    shift = float(np.abs(np.sort(rest, axis=0) - np.sort(shown, axis=0)).max()) / size if len(rest) == len(shown) else float('inf')
    missing = [name for name in BONES if name not in places]
    checks = {
        'source_data_unchanged': {'value': changed or True, 'limit': True, 'status': 'FAIL' if changed else 'PASS'},
        'weight_sum': {'value': [round(float(sums.min()), 4), round(float(sums.max()), 4)], 'limit': [0.99, 1.01],
                       'status': 'PASS' if np.isfinite(sums).all() and sums.min() >= .99 and sums.max() <= 1.01 else 'FAIL'},
        'rest_pose_shift': {'value': round(shift, 6), 'limit': MAX_REST_SHIFT, 'status': 'PASS' if shift <= MAX_REST_SHIFT else 'FAIL'},
        'humanoid_bones': {'value': missing or True, 'limit': True, 'status': 'FAIL' if missing else 'PASS'}}
    reasons = [f'{name}: {row["value"]} (limit {row["limit"]})' for name, row in checks.items() if row['status'] == 'FAIL']
    layout = [] if missing else _layout(places)
    checks['bone_layout'] = {'value': None if missing else layout or True, 'limit': True,
                             'status': 'NOT_RUN' if missing else 'WARNING' if layout else 'PASS'}
    absent = [name for name in OPTIONAL_BONES if name not in places]
    checks['optional_bones'] = {'value': absent or True, 'limit': True, 'status': 'WARNING' if absent else 'PASS'}
    worst = max(stretch, key=lambda pose: stretch[pose]['stretched_percent'])
    percent = stretch[worst]['stretched_percent']
    checks['stretched_percent'] = {'value': percent, 'limit': MAX_STRETCHED_PERCENT, 'pose': worst,
                                   'status': 'WARNING' if percent > MAX_STRETCHED_PERCENT else 'PASS'}
    warnings = [f'bone_layout: {line}' for line in layout]
    if absent:
        warnings.append(f"optional_bones: no {', '.join(absent)}; animations that move them will not show there")
    if percent > MAX_STRETCHED_PERCENT:
        warnings.append(f'stretched_percent: {percent} in {worst} (limit {MAX_STRETCHED_PERCENT}); a prop or arm may be fused to the body')
    return {'step': 'model_3d_rig_qa', 'status': 'FAIL' if reasons else 'PASS', 'reasons': reasons, 'warnings': warnings,
            'checks': checks, 'bones': names, 'poses': stretch}
