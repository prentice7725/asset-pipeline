"""Runs inside Blender: one high-poly GLB to one light GLB with a baked base color texture.

blender -b --factory-startup --python-exit-code 1 -P _blender_reduce.py -- JOB.json

Order: weld vertices, uniform decimation, new UVs, borrow normals from a smoothed proxy,
bake the source color, export. Decimation is not weighted towards the face and the mesh is not smoothed
first; both made the outline worse in the 2026-12-22 trial (docs/MODEL_3D.md).
"""
import json
import math
import sys
import time

import bmesh
import bpy
import numpy as np

job = json.load(open(sys.argv[sys.argv.index('--') + 1], encoding='utf-8'))
started = time.time()
context = bpy.context


def bake_distance(triangles):
    """Bake ray start and length as shares of the model height.

    Long rays pick up a neighbouring part's color; short ones miss the source where few triangles
    leave the surface far from it.
    """
    start = .005 * min(max(1, 5000 / triangles), 10)
    return start, 2.4 * start


def only(*objects):
    bpy.ops.object.select_all(action='DESELECT')
    for item in objects:
        item.select_set(True)
    context.view_layer.objects.active = objects[-1]


def weld(mesh):
    """Join split vertices and drop dangling faces; returns how many were dropped.

    The generator sometimes leaves a lone triangle hanging on a closed surface: one edge shared with
    two other faces, the others open. It encloses nothing. Real holes are left for the checks to find.
    """
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    dropped = 0
    while True:
        uses = [sorted(len(edge.link_faces) for edge in face.edges) for face in bm.faces]
        dangling = [face for face, n in zip(bm.faces, uses) if n[-1] > 2 and n[-2] == 1]
        if not dangling:
            break
        dropped += len(dangling)
        bmesh.ops.delete(bm, geom=dangling, context='FACES')
    bm.to_mesh(mesh)
    bm.free()
    return dropped


def welded_copy(source, name):
    copy = source.copy()
    copy.data = source.data.copy()
    copy.name = copy.data.name = name
    context.collection.objects.link(copy)
    copy['dangling_faces_removed'] = weld(copy.data)
    if 'custom_normal' in copy.data.attributes:
        copy.data.attributes.remove(copy.data.attributes['custom_normal'])
    return copy


def corner_normals(mesh):
    values = np.empty(len(mesh.loops) * 3, 'f')
    mesh.corner_normals.foreach_get('vector', values)
    return values.reshape(-1, 3)


def restore_flipped_normals(mesh, own):
    """Give corners whose borrowed normal points behind their face the mesh's ``own`` normal; returns how many.

    On thin parts (a flap, a cape) the nearest proxy surface can be the other side. Its normal would light
    the part from behind and send the bake rays into the inside of the source.
    """
    borrowed = corner_normals(mesh)
    faces = np.repeat(np.array([p.normal for p in mesh.polygons]), [p.loop_total for p in mesh.polygons], axis=0)
    flipped = (borrowed * faces).sum(1) <= 0
    if flipped.any():
        own = np.where(((own * faces).sum(1) > 0)[:, None], own, faces)
        mesh.normals_split_custom_set(np.where(flipped[:, None], own, borrowed).tolist())
    return int(flipped.sum())


def modify(item, kind, **settings):
    modifier = item.modifiers.new('m', kind)
    for key, value in settings.items():
        setattr(modifier, key, value)
    only(item)
    bpy.ops.object.modifier_apply(modifier=modifier.name)


bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=job['source'])
meshes = [item for item in context.scene.objects if item.type == 'MESH']
if len(meshes) != 1 or len(meshes[0].data.materials) != 1:
    raise SystemExit(f'MODEL_3D_SOURCE_UNSUPPORTED: expected one mesh with one material, found {len(meshes)} mesh(es)')
high = meshes[0]
high.data.transform(high.matrix_world)
high.parent = None
high.matrix_world.identity()
coords = np.empty(len(high.data.vertices) * 3, 'f')
high.data.vertices.foreach_get('co', coords)
coords = coords.reshape(-1, 3)
low_corner, high_corner = coords.min(0), coords.max(0)
size = high_corner - low_corner
height = float(size[2])
source_triangles = sum(len(p.vertices) - 2 for p in high.data.polygons)

low = welded_copy(high, job['name'])
dangling_faces_removed = low.pop('dangling_faces_removed')
low.data.materials.clear()
target = job['target_triangles']
if len(low.data.polygons) > target:
    modify(low, 'DECIMATE', use_collapse_triangulate=True, ratio=target / len(low.data.polygons))
only(low)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.quads_convert_to_tris()
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.object.shade_smooth()

# UVs. Optionally one front-projected island with more texels (texture_focus), the rest automatic.
mesh = low.data
while mesh.uv_layers:
    mesh.uv_layers.remove(mesh.uv_layers[0])
mesh.uv_layers.new(name='UVMap')
focus = job.get('texture_focus')
island = np.zeros(len(mesh.polygons), bool)
if focus:
    # The box is a fraction of the front view, top-left origin. Blender looks at the front along +Y.
    x0, y0, x1, y1 = focus['box']
    centers = np.array([p.center for p in mesh.polygons])
    normals = np.array([p.normal for p in mesh.polygons])
    u = (centers[:, 0] - low_corner[0]) / size[0]
    v = (high_corner[2] - centers[:, 2]) / size[2]
    ellipse = ((u - (x0 + x1) / 2) / ((x1 - x0) / 2)) ** 2 + ((v - (y0 + y1) / 2) / ((y1 - y0) / 2)) ** 2
    island = (ellipse <= 1) & (normals[:, 1] < -.35) & (centers[:, 1] < np.percentile(coords[:, 1], 45))
only(low)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_mode(type='FACE')
bm = bmesh.from_edit_mesh(mesh)
for face in bm.faces:
    face.select = not island[face.index]
bmesh.update_edit_mesh(mesh)
bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=.004, area_weight=.5)
bm = bmesh.from_edit_mesh(mesh)
layer = bm.loops.layers.uv.active


def uv_area(face):
    a, b, c = [loop[layer].uv for loop in face.loops]
    return abs((b - a).cross(c - a)) / 2


rest = [face for face in bm.faces if not island[face.index]]
if island.any():
    scale = math.sqrt(sum(map(uv_area, rest)) / sum(face.calc_area() for face in rest)) * focus['density']
    for face in bm.faces:
        if island[face.index]:
            for loop in face.loops:
                loop[layer].uv = (loop.vert.co.x * scale + 3, loop.vert.co.z * scale)
for face in bm.faces:
    face.select = True
bmesh.update_edit_mesh(mesh)
bpy.ops.uv.select_all(action='SELECT')
# ADD with .0035 leaves the same 8 px (at 1024) between islands as FRACTION with .004, packs about 10% more
# texels and takes 1-3 s instead of 10-30 s (2026-12-30).
bpy.ops.uv.pack_islands(rotate=True, scale=True, margin_method='ADD', margin=.0035)
bpy.ops.object.mode_set(mode='OBJECT')

# Normals from a rounded proxy keep toon shadow borders clean.
proxy = welded_copy(high, 'proxy')
modify(proxy, 'DECIMATE', ratio=min(1.0, 30000 / len(proxy.data.polygons)))
modify(proxy, 'SMOOTH', factor=.5, iterations=job['normal_smoothing_iterations'])
only(proxy)
bpy.ops.object.shade_smooth()
own_normals = corner_normals(mesh)
modify(low, 'DATA_TRANSFER', object=proxy, use_loop_data=True, data_types_loops={'CUSTOM_NORMAL'},
       loop_mapping='POLYINTERP_NEAREST')
bpy.data.objects.remove(proxy)
mesh = low.data
flipped_normals_restored = restore_flipped_normals(mesh, own_normals)

# Bake the source base color without lighting.
tree = high.data.materials[0].node_tree
shader = next(n for n in tree.nodes if n.type == 'BSDF_PRINCIPLED')
output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
if not shader.inputs['Base Color'].links:
    raise SystemExit('MODEL_3D_SOURCE_UNSUPPORTED: the source material has no base color texture')
emission = tree.nodes.new('ShaderNodeEmission')
tree.links.new(shader.inputs['Base Color'].links[0].from_socket, emission.inputs[0])
tree.links.new(emission.outputs[0], output.inputs[0])
image = bpy.data.images.new(job['name'], job['texture_size'], job['texture_size'])
image.colorspace_settings.name = 'sRGB'
material = bpy.data.materials.new(job['name'])
material.use_nodes = True
nodes = material.node_tree
texture = nodes.nodes.new('ShaderNodeTexImage')
texture.image = image
nodes.nodes.active = texture
mesh.materials.append(material)
scene = context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 4
scene.cycles.use_denoising = False
only(high, low)
ray_start, ray_length = bake_distance(len(mesh.polygons))
bpy.ops.object.bake(type='EMIT', use_selected_to_active=True, cage_extrusion=ray_start * height,
                    max_ray_distance=ray_length * height, margin=8)
surface = next(n for n in nodes.nodes if n.type == 'BSDF_PRINCIPLED')
nodes.links.new(texture.outputs[0], surface.inputs['Base Color'])
surface.inputs['Roughness'].default_value = 1
image.filepath_raw = job['texture_output']
image.file_format = 'PNG'
image.save()
only(low)
bpy.ops.export_scene.gltf(filepath=job['output'], export_format='GLB', use_selection=True, export_image_format='WEBP')
with open(job['result'], 'w', encoding='utf-8') as stream:
    json.dump({'blender_version': bpy.app.version_string, 'source_triangles': source_triangles,
               'triangles': len(mesh.polygons), 'focus_triangles': int(island.sum()),
               'dangling_faces_removed': dangling_faces_removed,
               'flipped_normals_restored': flipped_normals_restored,
               'seconds': round(time.time() - started, 1)}, stream)
