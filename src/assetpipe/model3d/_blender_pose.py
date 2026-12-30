"""Runs inside Blender: bend a rigged GLB into fixed poses, measure stretched edges and render each pose.

blender -b --factory-startup --python-exit-code 1 -P _blender_pose.py -- JOB.json

A bone the skeleton lacks is reported in ``missing_bones``; its move is left out.
"""
import json
import math
import sys
import time

import bpy
from mathutils import Matrix, Vector

job = json.load(open(sys.argv[sys.argv.index('--') + 1], encoding='utf-8'))
started = time.time()
# (bone, world axis, degrees). The model faces -Y with its left side on +X.
POSES = {
    'rest': [],
    'arms_up': [('LeftArm', 'Y', -85), ('RightArm', 'Y', 85)],
    'walk': [('LeftUpLeg', 'X', -45), ('LeftLeg', 'X', 50), ('RightUpLeg', 'X', 35), ('RightLeg', 'X', 25),
             ('LeftArm', 'X', 35), ('RightArm', 'X', -45), ('RightForeArm', 'X', -40)],
    'crouch': [('LeftUpLeg', 'X', -85), ('RightUpLeg', 'X', -85), ('LeftLeg', 'X', 100), ('RightLeg', 'X', 100), ('Spine', 'X', 20)],
    'twist': [('Spine1', 'Z', 35), ('Head', 'Z', 45)],
    'nod': [('Head', 'X', -30), ('LeftForeArm', 'Z', 70)]}
VIEWS = (('front', 25), ('back', 155))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.ops.import_scene.gltf(filepath=job['model'])
rig = next(o for o in scene.objects if o.type == 'ARMATURE')
rig.animation_data_clear()
skinned = [o for o in scene.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)]
for item in scene.objects:
    item.hide_render = item.type == 'MESH' and item not in skinned  # the importer adds bone shapes
bones = {bone.name.split(':')[-1]: bone for bone in rig.pose.bones}


def corners():
    graph = bpy.context.evaluated_depsgraph_get()
    found = []
    for item in skinned:
        shown = item.evaluated_get(graph)
        mesh = shown.to_mesh()
        places = [shown.matrix_world @ v.co for v in mesh.vertices]
        found.append((places, [tuple(e.vertices) for e in mesh.edges]))
        shown.to_mesh_clear()
    return found


def lengths(found):
    return [(places[a] - places[b]).length for places, edges in found for a, b in edges]


rest = corners()
points = [p for places, _ in rest for p in places]
low, high = (Vector([pick(p[i] for p in points) for i in range(3)]) for pick in (min, max))
middle, size = (low + high) / 2, max(high - low)
floor = size * 0.004  # very short edges double in length without anyone seeing it
base = [max(length, floor) for length in lengths(rest)]

scene.world = bpy.data.worlds.new('w')
scene.world.use_nodes = True
background = next(n for n in scene.world.node_tree.nodes if n.type == 'BACKGROUND')
background.inputs[0].default_value = (0.8, 0.8, 0.85, 1)
background.inputs[1].default_value = 0.9
sun = bpy.data.objects.new('s', bpy.data.lights.new('s', 'SUN'))
sun.data.energy = 2.0
camera = bpy.data.objects.new('c', bpy.data.cameras.new('c'))
camera.data.type = 'ORTHO'
camera.data.ortho_scale = size * 1.45
camera.data.clip_end = size * 10
for item in (sun, camera):
    scene.collection.objects.link(item)
scene.camera = camera
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = job['samples']
scene.cycles.use_denoising = False
scene.render.film_transparent = True
scene.render.image_settings.color_mode = 'RGBA'
scene.view_settings.view_transform = 'Standard'
scene.render.resolution_x = scene.render.resolution_y = job['resolution']
report, missing = {}, set()
for pose, moves in POSES.items():
    for bone in rig.pose.bones:
        bone.matrix_basis = Matrix()
    bpy.context.view_layer.update()
    for name, axis, degrees in moves:
        if name not in bones:
            missing.add(name)
            continue
        world, bone = rig.matrix_world, bones[name]
        start = world @ bone.matrix
        pivot = Matrix.Translation(start.translation)
        bone.matrix = world.inverted() @ pivot @ Matrix.Rotation(math.radians(degrees), 4, axis) @ pivot.inverted() @ start
        bpy.context.view_layer.update()
    ratios = [length / was for length, was in zip(lengths(corners()), base)]
    report[pose] = {'stretched_percent': round(100 * sum(r > 2 for r in ratios) / len(ratios), 2), 'max_ratio': round(max(ratios), 1)}
    for view, azimuth in VIEWS:
        a = math.radians(azimuth)
        toward = Vector((math.sin(a), -math.cos(a), 0.12)).normalized()
        camera.location = middle + toward * size * 3
        camera.rotation_euler = (-toward).to_track_quat('-Z', 'Y').to_euler()
        sun.rotation_euler = (Vector((-toward.x, -toward.y, -0.9)) + Vector((toward.y, -toward.x, 0)) * 0.5).to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = f"{job['output_dir']}/{view}_{pose}.png"
        bpy.ops.render.render(write_still=True)
with open(job['result'], 'w', encoding='utf-8') as stream:
    json.dump({'blender_version': bpy.app.version_string, 'poses': report, 'missing_bones': sorted(missing),
               'seconds': round(time.time() - started, 1)}, stream)
