"""Render a beauty pass of an imported scene with Cycles.

    python dev/render_beauty.py scene.blend out.png [percent] [samples]
        [--proxies PROXY_DIR --content CONTENT_DIR]

--proxies swaps every image under CONTENT_DIR for the same relative path
under PROXY_DIR (e.g. downscaled copies made by dev/make_proxies.py), which
keeps memory low on small machines.
"""
import argparse
import os
import sys

import bpy


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument('blend')
    ap.add_argument('out')
    ap.add_argument('percent', nargs='?', type=int, default=25)
    ap.add_argument('samples', nargs='?', type=int, default=32)
    ap.add_argument('--proxies')
    ap.add_argument('--content')
    ap.add_argument('--keep-dof', action='store_true')
    a = ap.parse_args(argv)
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    if a.proxies and a.content:
        content = os.path.normpath(a.content)
        for img in bpy.data.images:
            p = os.path.normpath(bpy.path.abspath(img.filepath))
            if p.startswith(content + os.sep):
                lo = os.path.join(a.proxies, os.path.relpath(p, content))
                if os.path.exists(lo):
                    img.filepath = lo
    sc = bpy.context.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = a.samples
    sc.cycles.use_denoising = True
    sc.render.film_transparent = True
    sc.render.resolution_percentage = a.percent
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.render.filepath = a.out
    if not a.keep_dof:
        for cam in bpy.data.cameras:
            cam.dof.use_dof = False
    bpy.ops.render.render(write_still=True)


if __name__ == '__main__':
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else sys.argv[1:]
    main(args)
