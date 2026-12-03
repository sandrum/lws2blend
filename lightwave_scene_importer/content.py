"""Finding a scene's files: the content directory, objects and images.

No Blender needed, so the importer and tools/check_scene.py find files the
same way.
"""
import os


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

    def resolve(self, path, hint_dir=None):
        if not path:
            return None
        p = path.replace('\\', '/')
        cands = []
        if is_abs_lw_path(p):
            cands.append(p)
            # drive-letter path from another machine: try its tail under root
            parts = p.split('/')
            for k in range(1, len(parts)):
                cands.append(os.path.join(self.root, *parts[k:]))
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


def is_abs_lw_path(p):
    p = p.replace('\\', '/')
    return p.startswith('/') or (len(p) > 1 and p[1] == ':')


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


def still_path(body):
    """The image path in a plugin block's '{ Still' entry, or None."""
    path = None
    for k, ln in enumerate(body):
        if ln.startswith('{ Still') and k + 1 < len(body):
            path = body[k + 1].strip('"')
    return path
