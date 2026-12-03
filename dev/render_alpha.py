"""Render an alpha (silhouette) pass of a .blend with Cycles.

    blender -b --python dev/render_alpha.py -- scene.blend out.png [percent]
    python dev/render_alpha.py scene.blend out.png [percent]     (bpy module)
"""
import sys

import bpy


def main(argv):
    blend, out = argv[0], argv[1]
    pct = int(argv[2]) if len(argv) > 2 else 25
    bpy.ops.wm.open_mainfile(filepath=blend)
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 4
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 0
    sc.render.film_transparent = True
    sc.render.resolution_percentage = pct
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.render.filepath = out
    for cam in bpy.data.cameras:
        cam.dof.use_dof = False
    bpy.ops.render.render(write_still=True)


if __name__ == '__main__':
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    main(args)
