"""Build the installable add-on zip.

    python tools/build_addon.py            -> dist/lightwave_scene_importer-<version>.zip
    python tools/build_addon.py --check    -> only check the manifest
    python tools/build_addon.py --set-version 0.4.0
                                           -> write 0.4.0 into the manifest,
                                              bl_info and pyproject.toml first

Before building, the manifest is checked against the rules Blender's
extension installer enforces (so a zip Blender would refuse fails here),
and the version in bl_info and pyproject.toml must match the manifest's.
"""
import ast
import os
import re
import sys
import tomllib
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = 'lightwave_scene_importer'
MANIFEST = os.path.join(ROOT, PKG, 'blender_manifest.toml')


def manifest():
    with open(MANIFEST, 'rb') as f:
        return tomllib.load(f)


def version():
    return manifest()['version']


def check():
    """Return a list of problems; empty when the add-on is fine to ship."""
    m = manifest()
    errors = []
    for key in ('schema_version', 'id', 'version', 'name', 'tagline',
                'maintainer', 'type', 'blender_version_min', 'license'):
        if not m.get(key):
            errors.append(f'manifest: "{key}" is missing')
    # Blender's limits: short texts with no trailing punctuation
    texts = {'tagline': m.get('tagline', '')}
    texts.update({f'permissions.{k}': v for k, v in m.get('permissions', {}).items()})
    for key, text in texts.items():
        if len(text) > 64:
            errors.append(f'manifest: "{key}" is {len(text)} characters, Blender allows 64')
        if text.endswith(('.', '!', '?')):
            errors.append(f'manifest: "{key}" must not end with punctuation')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', m.get('id', '')):
        errors.append('manifest: "id" must be a Python identifier')
    ver = m.get('version', '')
    if not re.fullmatch(r'\d+\.\d+\.\d+', ver):
        errors.append(f'manifest: version "{ver}" must look like 1.2.3')

    # bl_info and pyproject.toml must carry the same version
    src = open(os.path.join(ROOT, PKG, '__init__.py')).read()
    info = next(ast.literal_eval(n.value) for n in ast.parse(src).body
                if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'bl_info')
    bl_ver = '.'.join(map(str, info['version']))
    if bl_ver != ver:
        errors.append(f'bl_info version {bl_ver} != manifest version {ver}')
    with open(os.path.join(ROOT, 'pyproject.toml'), 'rb') as f:
        py_ver = tomllib.load(f)['project']['version']
    if py_ver != ver:
        errors.append(f'pyproject.toml version {py_ver} != manifest version {ver}')
    return errors


def set_version(ver):
    """Write one version into the manifest, bl_info and pyproject.toml."""
    if not re.fullmatch(r'\d+\.\d+\.\d+', ver):
        sys.exit(f'error: version "{ver}" must look like 1.2.3')
    edits = (
        (MANIFEST, r'(?m)^version = "[^"]*"', f'version = "{ver}"'),
        (os.path.join(ROOT, 'pyproject.toml'), r'(?m)^version = "[^"]*"', f'version = "{ver}"'),
        (os.path.join(ROOT, PKG, '__init__.py'), r'"version": \(\d+, \d+, \d+\)',
         '"version": ({}, {}, {})'.format(*ver.split('.'))),
    )
    for path, pattern, repl in edits:
        with open(path, newline='') as f:
            text = f.read()
        new, n = re.subn(pattern, repl, text, count=1)
        if n != 1:
            sys.exit(f'error: no version found in {os.path.relpath(path, ROOT)}')
        with open(path, 'w', newline='') as f:
            f.write(new)


def main():
    if '--set-version' in sys.argv:
        set_version(sys.argv[sys.argv.index('--set-version') + 1])
    errors = check()
    if errors:
        for e in errors:
            print(f'error: {e}', file=sys.stderr)
        sys.exit(1)
    if '--check' in sys.argv:
        print('ok')
        return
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
        z.write(os.path.join(ROOT, 'LICENSE'), f'{PKG}/LICENSE')
    print(out)


if __name__ == '__main__':
    main()
