"""Compare LightWave and Blender renders of the brightness calibration scene.

    python dev/compare_std_test.py imported.blend lightwave.png blender.png

Run with Blender's Python (bpy). The panel and sphere positions come from
the imported scene's camera, so both renders must use the scene's frame
size (any resolution percentage). Prints, per surface, the LightWave and
Blender values and their ratio: flat panels at their centre, spheres at
their centre (head-on) and halfway to the edge.
"""
import math
import sys

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from PIL import Image

sys.path.insert(0, __file__.rsplit('/', 1)[0] if '/' in __file__ else '.')
from make_std_test import ROOM_SAMPLES, ROWS, SPHERES  # noqa: E402


def lw_to_blender(x, y, z):
    return Vector((x, z, y))


def sample(img, scene, cam, p, r=3):
    v = world_to_camera_view(scene, cam, p)
    h, w = img.shape[:2]
    px, py = int(v.x * w), int((1 - v.y) * h)
    return img[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1, :3].reshape(-1, 3).mean(0)


def main():
    blend, lw_png, bl_png = sys.argv[-3:]
    bpy.ops.wm.open_mainfile(filepath=blend)
    scene = bpy.context.scene
    cam = scene.camera
    lw = np.asarray(Image.open(lw_png).convert('RGB'), float) / 255
    bl = np.asarray(Image.open(bl_png).convert('RGB'), float) / 255
    points = [(name, lw_to_blender(x, y, 0.0)) for y, row in ROWS for x, name in row]
    for x, y, name in SPHERES:
        # along the sphere's horizontal equator, by angle from the view axis
        for deg in (0, 5, 10, 15, 20, 30, 45, 60):
            a = math.radians(deg)
            points.append((f'{name} {deg:2d}deg',
                           lw_to_blender(x + 0.55 * math.sin(a), y, -0.55 * math.cos(a))))
    if 'room' in bpy.data.objects.keys() or any('room' in o.name.lower() for o in bpy.data.objects):
        points += [(label, lw_to_blender(x, y, z)) for label, x, y, z in ROOM_SAMPLES]
    print(f"{'surface':22s} {'LightWave':>22s} {'Blender':>22s}  ratio LW/Blender")
    ratios = []
    for name, p in points:
        a = sample(lw, scene, cam, p)
        b = sample(bl, scene, cam, p)
        ratio = a.mean() / b.mean() if b.mean() > 1e-4 else float('nan')
        ratios.append(ratio)
        fmt = lambda c: '(' + ', '.join(f'{v:.3f}' for v in c) + ')'
        print(f'{name:22s} {fmt(a):>22s} {fmt(b):>22s}  {ratio:.3f}')


if __name__ == '__main__':
    main()
