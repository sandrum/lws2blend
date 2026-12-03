"""Build the installable add-on zip.

    python tools/build_addon.py            -> dist/lightwave_scene_importer-<version>.zip
"""
import os
import re
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = 'lightwave_scene_importer'


def version():
    toml = open(os.path.join(ROOT, PKG, 'blender_manifest.toml')).read()
    return re.search(r'^version\s*=\s*"([^"]+)"', toml, re.M).group(1)


def main():
    dist = os.path.join(ROOT, 'dist')
    os.makedirs(dist, exist_ok=True)
    out = os.path.join(dist, f'{PKG}-{version()}.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for dp, dn, fn in os.walk(os.path.join(ROOT, PKG)):
            dn[:] = [d for d in dn if d != '__pycache__']
            for f in sorted(fn):
                if f.endswith(('.pyc', '.pyo')):
                    continue
                full = os.path.join(dp, f)
                z.write(full, os.path.relpath(full, ROOT))
        z.write(os.path.join(ROOT, 'README.md'), f'{PKG}/README.md')
    print(out)


if __name__ == '__main__':
    main()
