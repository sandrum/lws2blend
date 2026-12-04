"""Work out the version the next build should carry.

    python tools/next_version.py
        prints:  version=<X.Y.Z>  base=<latest tag or none>  release=<true|false>

* The newest release tag (vX.Y.Z) is the starting point.
* If the add-on code (lightwave_scene_importer/) changed since that tag,
  the next version bumps the minor number: v0.3.0 -> 0.4.0.
* A version written into blender_manifest.toml that is already higher than
  the newest tag wins, so a major release (1.0.0) or a patch can be chosen
  by hand.
* With nothing changed since the tag, the version stays the tag's and
  release=false (CI then builds but does not release).

Needs the git history with tags (CI: actions/checkout with fetch-depth 0).
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import build_addon  # noqa: E402

PKG = 'lightwave_scene_importer'


def _git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True,
                          text=True, check=False)


def parse(v):
    m = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', v.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def latest_tag():
    tags = [t for t in _git('tag', '--list', 'v*').stdout.split() if parse(t)]
    return max(tags, key=parse) if tags else None


def next_version(manifest_ver, tag, changed):
    """The version to build, from the manifest's, the newest tag and whether
    the add-on changed since that tag."""
    mv = parse(manifest_ver)
    if tag is None:
        return '.'.join(map(str, mv))
    tv = parse(tag)
    if mv > tv:
        return '.'.join(map(str, mv))
    if not changed:
        return '.'.join(map(str, tv))
    return f'{tv[0]}.{tv[1] + 1}.0'


def main():
    tag = latest_tag()
    if tag is None:
        changed = True
    else:
        diff = _git('diff', '--quiet', tag, 'HEAD', '--', PKG)
        changed = diff.returncode != 0
    ver = next_version(build_addon.version(), tag, changed)
    print(f'version={ver}')
    print(f'base={tag or "none"}')
    release = tag is None or parse(ver) > parse(tag)
    print(f'release={"true" if release else "false"}')


if __name__ == '__main__':
    main()
