"""Runs inside Blender: render several GLBs from the same five cameras on a transparent background.

blender -b --factory-startup --python-exit-code 1 -P _blender_render.py -- JOB.json

The camera is framed once, on the first model, so that outlines can be compared pixel by pixel.
glTF +Z (the front) becomes Blender -Y; ``left`` looks at the model's own left side.
"""
import json
import math
import sys
import time

import bpy
from mathutils import Vector

job = json.load(open(sys.argv[sys.argv.index('--') + 1], encoding='utf-8'))
started = time.time()
VIEWS = (('front', 0, 0), ('left', 90, 0), ('back', 180, 0), ('right', 270, 0), ('above', 35, 35))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
models = {}
for row in job['models']:
    before = set(scene.objects)
    bpy.ops.import_scene.gltf(filepath=row['path'])
    models[row['key']] = [o for o in scene.objects if o not in before and o.type == 'MESH']
first = models[job['models'][0]['key']]
points = [o.matrix_world @ Vector(c) for o in first for c in o.bound_box]
low = Vector([min(p[i] for p in points) for i in range(3)])
high = Vector([max(p[i] for p in points) for i in range(3)])
middle, size = (low + high) / 2, high - low

world = bpy.data.worlds.new('w')
scene.world = world
world.use_nodes = True
background = next(n for n in world.node_tree.nodes if n.type == 'BACKGROUND')
background.inputs[0].default_value = (0.8, 0.8, 0.85, 1)
background.inputs[1].default_value = 0.9
sun = bpy.data.objects.new('s', bpy.data.lights.new('s', 'SUN'))
sun.data.energy = 2.0
scene.collection.objects.link(sun)
camera = bpy.data.objects.new('c', bpy.data.cameras.new('c'))
camera.data.type = 'ORTHO'
camera.data.clip_end = max(size) * 10
scene.collection.objects.link(camera)
scene.camera = camera
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = job['samples']
scene.cycles.use_denoising = False
scene.render.film_transparent = True
scene.render.image_settings.color_mode = 'RGBA'
scene.view_settings.view_transform = 'Standard'
scene.render.resolution_x = scene.render.resolution_y = job['resolution']
for key, meshes in models.items():
    for other in models.values():
        for item in other:
            item.hide_render = item not in meshes
    for name, azimuth, elevation in VIEWS:
        a, e = math.radians(azimuth), math.radians(elevation)
        view = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
        camera.data.ortho_scale = (size.length if elevation else max(size)) * 1.05
        camera.location = middle + view * max(size) * 3
        camera.rotation_euler = (-view).to_track_quat('-Z', 'Y').to_euler()
        light = Vector((-view.x, -view.y, -0.9)) + Vector((view.y, -view.x, 0)) * 0.5
        sun.rotation_euler = light.to_track_quat('-Z', 'Y').to_euler()
        scene.render.filepath = f"{job['output_dir']}/{key}_{name}.png"
        bpy.ops.render.render(write_still=True)
with open(job['result'], 'w', encoding='utf-8') as stream:
    json.dump({'blender_version': bpy.app.version_string, 'views': [v[0] for v in VIEWS],
               'seconds': round(time.time() - started, 1)}, stream)
