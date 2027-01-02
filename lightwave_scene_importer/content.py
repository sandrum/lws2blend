"""Finding a scene's files: the content directory, objects and images.

No Blender needed, so the importer and tools/check_scene.py find files the
same way.
"""
import os
import re

# stands for the tile number in the path of a UDIM tile set
UDIM = '<UDIM>'


class ContentResolver:
    """Find files the way LightWave does: content-relative, absolute, and as
    a last resort by file name anywhere under the content directory."""

    def __init__(self, content_dir):
        self.root = content_dir
        self._index = None

    def _build_index(self):
        self._index = {}
        for dp, dn, fn in os.walk(self.root):
            for f in fn:
                self._index.setdefault(f.lower(), []).append(os.path.join(dp, f))

    def resolve_tiles(self, path, hint_dir=None):
        """{tile number: file} of a UDIM tile set (a path with <UDIM>)."""
        first = next((f for f in (self.resolve(path.replace(UDIM, str(n)), hint_dir)
                                  for n in range(1001, 1100)) if f), None)
        if first is None:
            return {}
        folder, name = os.path.split(first)
        head, tail = os.path.basename(path.replace('\\', '/')).split(UDIM, 1)
        pat = re.compile(re.escape(head) + r'(1\d{3})' + re.escape(tail) + '$', re.I)
        hits = ((pat.match(f), f) for f in sorted(os.listdir(folder or '.')))
        return {int(m.group(1)): os.path.join(folder, f) for m, f in hits
                if m and m.group(1) != '1000'}

    def resolve(self, path, hint_dir=None):
        """The file for a path, or None. For a tile set, its first tile."""
        if not path:
            return None
        if UDIM in path:
            tiles = self.resolve_tiles(path, hint_dir)
            return tiles[min(tiles)] if tiles else None
        p = path.replace('\\', '/')
        cands = []
        if is_abs_lw_path(p):
            cands.append(p)
            # a path from another machine (drive letter or Amiga volume):
            # try its tails under the content directory
            for tail in path_tails(p):
                cands.append(os.path.join(self.root, *tail.split('/')))
        else:
            cands.append(os.path.join(self.root, p))
        for c in cands:
            if os.path.isfile(c):
                return c
        # case-insensitive / moved-file fallback: match by file name
        if self._index is None:
            self._build_index()
        hits = self._index.get(os.path.basename(p).lower(), [])
        if not hits:
            return None
        if len(hits) == 1:
            return hits[0]
        # prefer the candidate sharing the longest path tail with the request
        def score(h):
            a = h.replace('\\', '/').lower().split('/')[::-1]
            b = p.lower().split('/')[::-1]
            n = 0
            for x, y in zip(a, b):
                if x != y:
                    break
                n += 1
            near = 1 if hint_dir and h.startswith(hint_dir) else 0
            return (n, near)
        return max(hits, key=score)


def guess_content_dir(lws_path, sc):
    """LightWave stores object paths relative to the content directory,
    which is usually the scene's folder or one of its parents."""
    # Absolute paths (objects loaded from outside the content directory)
    # say nothing about where the content directory is.
    paths = [it.path for it in sc.items if it.kind == 'object' and it.path
             and not is_abs_lw_path(it.path)]
    if not paths:
        # every path is absolute, e.g. Amiga scenes ("3D:Ship/Objects/Hull"):
        # find the folder their tails resolve under
        return _guess_from_absolute(lws_path, sc)
    # The folder (the scene's or a parent) where the most of them resolve
    # wins, the nearest one on a tie, so a few missing files don't hide it.
    paths = paths[:20]
    d = os.path.dirname(os.path.abspath(lws_path))
    best, best_n = d, 0
    while paths:
        n = sum(os.path.isfile(os.path.join(d, p.replace('\\', '/'))) for p in paths)
        if n > best_n:
            best, best_n = d, n
            if n == len(paths):
                break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return best


def _guess_from_absolute(lws_path, sc):
    paths = [it.path for it in sc.items if it.kind == 'object' and it.path][:20]
    d = os.path.dirname(os.path.abspath(lws_path))
    best, best_n = d, 0
    while paths:
        if any(os.path.isfile(p.replace('\\', '/')) for p in paths[:1]):
            break                       # the paths are valid here as they are
        n = sum(any(os.path.isfile(os.path.join(d, t)) for t in path_tails(p)) for p in paths)
        if n > best_n:
            best, best_n = d, n
            if n == len(paths):
                break
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return best


def is_abs_lw_path(p):
    """A path that does not depend on the content directory: Unix, Windows
    drive ("C:..."), or an Amiga volume ("3D:Objects/x", "Work:...")."""
    p = p.replace('\\', '/')
    if p.startswith('/'):
        return True
    colon = p.find(':')
    return colon > 0 and '/' not in p[:colon]


def path_tails(p):
    """The parts of an absolute path that may still be valid under another
    root: everything after the drive or volume, then after each folder."""
    p = p.replace('\\', '/')
    colon = p.find(':')
    if colon > 0 and '/' not in p[:colon]:
        p = p[colon + 1:]
    parts = [x for x in p.split('/') if x]
    return ['/'.join(parts[k:]) for k in range(len(parts))]


def image_world_paths(sc):
    """Images of the scene's enabled Image World environment plugins."""
    disabled = set(sc.settings.get('PluginDisabled', []))
    paths = []
    for pclass, pname, body in sc.settings.get('Plugin', []):
        if pclass != 'EnvironmentHandler' or (pclass, pname) in disabled:
            continue
        if pname == 'LW_ImageWorld':
            path = still_path(body)
            if path:
                paths.append(path)
    return paths


def background_path(sc):
    """The picture LightWave composites behind the scene, or None."""
    return still_path(sc.settings.get('BGImage', []))


def still_path(body):
    """The image path in a plugin block's '{ Still' entry, or None."""
    path = None
    for k, ln in enumerate(body):
        if ln.startswith('{ Still') and k + 1 < len(body):
            path = body[k + 1].strip('"')
    return path
