"""Write downscaled copies of every image in a content directory.

    python dev/make_proxies.py CONTENT_DIR PROXY_DIR [max_size]
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

EXTS = ('.png', '.jpg', '.jpeg', '.tga', '.tif', '.tiff', '.bmp')


def main(src, dst, size=512):
    files = [os.path.join(dp, f) for dp, _, fs in os.walk(src) for f in fs
             if f.lower().endswith(EXTS)]

    def one(f):
        out = os.path.join(dst, os.path.relpath(f, src))
        if os.path.exists(out):
            return
        os.makedirs(os.path.dirname(out), exist_ok=True)
        im = Image.open(f)
        im = im.convert('RGBA' if im.mode in ('RGBA', 'LA', 'P') else 'RGB')
        im.thumbnail((size, size))
        im.save(out)

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, files))
    print(f'{len(files)} images')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 512)
