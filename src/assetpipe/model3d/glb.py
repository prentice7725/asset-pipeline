"""Measure a GLB without a 3D library: triangles, open edges, bounds and embedded textures."""
import io
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image

_COMPONENTS = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
_WIDTHS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def _chunks(path):
    data = Path(path).read_bytes()
    if len(data) < 20 or data[:4] != b'glTF' or struct.unpack_from('<I', data, 4)[0] != 2:
        raise ValueError('GLB_INVALID: not a glTF 2.0 binary file')
    if struct.unpack_from('<I', data, 8)[0] != len(data):
        raise ValueError('GLB_INVALID: the file is truncated')
    document, binary, offset = None, b'', 12
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from('<I4s', data, offset)
        body = data[offset + 8:offset + 8 + length]
        if kind == b'JSON':
            document = json.loads(body)
        elif kind == b'BIN\0':
            binary = body
        offset += 8 + length
    if not isinstance(document, dict):
        raise ValueError('GLB_INVALID: no JSON chunk')
    return document, binary


def _accessor(document, binary, index):
    accessor = document['accessors'][index]
    view = document['bufferViews'][accessor['bufferView']]
    kind, width = np.dtype(_COMPONENTS[accessor['componentType']]), _WIDTHS[accessor['type']]
    start = view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
    stride = view.get('byteStride', kind.itemsize * width)
    return np.ndarray((accessor['count'], width), kind, binary, start, (stride, kind.itemsize))


def _node_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix'], float).reshape(4, 4).T
    x, y, z, w = node.get('rotation', (0, 0, 0, 1))
    rotation = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation * np.array(node.get('scale', (1, 1, 1)), float)
    matrix[:3, 3] = node.get('translation', (0, 0, 0))
    return matrix


def _instances(document):
    """(mesh index, world matrix) for every mesh the default scene shows."""
    nodes = document.get('nodes', [])
    scenes = document.get('scenes') or [{'nodes': list(range(len(nodes)))}]
    pending = [(index, np.eye(4)) for index in scenes[document.get('scene', 0)].get('nodes', [])]
    while pending:
        index, parent = pending.pop()
        world = parent @ _node_matrix(nodes[index])
        if 'mesh' in nodes[index]:
            yield nodes[index]['mesh'], world
        pending += [(child, world) for child in nodes[index].get('children', [])]


def _open_edges(points, triangles):
    """Edges used by one face and by more than two, after joining vertices split at UV seams."""
    scale = float(np.ptp(points, axis=0).max()) or 1.0
    _, joined = np.unique(np.round(points / (scale * 1e-5)).astype(np.int64), axis=0, return_inverse=True)
    faces = joined.reshape(-1)[triangles]
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 2] != faces[:, 0])]
    edges = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    _, uses = np.unique(edges, axis=0, return_counts=True)
    return int((uses == 1).sum()), int((uses > 2).sum()), len(uses)


def _textures(document, binary):
    rows = []
    for item in document.get('images', []):
        row = {'embedded': 'bufferView' in item and 'uri' not in item, 'mime_type': item.get('mimeType'),
               'width': None, 'height': None}
        if row['embedded']:
            view = document['bufferViews'][item['bufferView']]
            start = view.get('byteOffset', 0)
            with Image.open(io.BytesIO(binary[start:start + view['byteLength']])) as image:
                image.load()
                row['width'], row['height'] = image.size
        rows.append(row)
    return rows


def measure(path):
    document, binary = _chunks(path)
    points, triangles, count = [], [], 0
    for mesh, world in _instances(document):
        for primitive in document['meshes'][mesh]['primitives']:
            if primitive.get('mode', 4) != 4:
                raise ValueError('GLB_UNSUPPORTED: only triangle primitives can be measured')
            local = _accessor(document, binary, primitive['attributes']['POSITION']).astype(float)
            points.append(local @ world[:3, :3].T + world[:3, 3])
            index = (_accessor(document, binary, primitive['indices']).reshape(-1).astype(np.int64)
                     if 'indices' in primitive else np.arange(len(local)))
            triangles.append(index.reshape(-1, 3) + count)
            count += len(local)
    if not triangles:
        raise ValueError('GLB_INVALID: the file has no mesh')
    points, triangles = np.concatenate(points), np.concatenate(triangles)
    boundary, shared, edges = _open_edges(points, triangles)
    return {'bytes': Path(path).stat().st_size, 'triangles': len(triangles), 'vertices': len(points),
            'materials': len(document.get('materials', [])), 'textures': _textures(document, binary),
            'edges': edges, 'open_edges': boundary, 'edges_shared_by_more_than_two_faces': shared,
            'bounds_min': [round(float(v), 5) for v in points.min(0)],
            'bounds_max': [round(float(v), 5) for v in points.max(0)],
            'extensions_required': document.get('extensionsRequired', [])}
