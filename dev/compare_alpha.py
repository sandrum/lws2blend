"""Compare a Blender render's alpha with a LightWave alpha pass.

    python dev/compare_alpha.py blender_render.png lightwave_alpha.png diff.png

Prints IoU and writes a diff image: white = both, red = LightWave only,
blue = Blender only.
"""
import sys

import numpy as np
from PIL import Image


def main(render, reference, out):
    a = np.array(Image.open(render).convert('RGBA'))[:, :, 3] > 127
    r = np.array(Image.open(reference).convert('L').resize(
        (a.shape[1], a.shape[0]), Image.BILINEAR)) > 127
    iou = (a & r).sum() / max(1, (a | r).sum())
    print(f'IoU {iou:.4f}  LightWave-only px {int((r & ~a).sum())}  '
          f'Blender-only px {int((a & ~r).sum())}')
    v = np.zeros(a.shape + (3,), np.uint8)
    v[a & r] = 235
    v[r & ~a] = (230, 40, 40)
    v[a & ~r] = (30, 170, 255)
    Image.fromarray(v).save(out)
    return iou


if __name__ == '__main__':
    main(*sys.argv[1:4])
