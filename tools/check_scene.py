"""Check that LightWave scenes have every file they need for import.

    python tools/check_scene.py Scenes/robot.lws
    python tools/check_scene.py "D:/LightWave content"           # every .lws under it
    python tools/check_scene.py scene.lws --content-dir "D:/LightWave content" -v

A .lws scene only refers to its objects (.lwo), and the objects refer to
their images, so all of them must be present for a full conversion. For
each scene this lists every object and image it needs and whether it was
found and can be read, using the same rules as the importer to find them
(content directory, then by file name anywhere under it).

Exit status: 0 when every scene is complete, 1 when something is missing
or unreadable, 2 on bad arguments. Needs Python 3.11+ and numpy; Blender
isn't needed.
"""
import argparse
import importlib
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, 'lightwave_scene_importer')


def _load(name):
    # single modules from the add-on, in a bare package so their relative
    # imports work (the package __init__ needs bpy)
    if 'lwsi' not in sys.modules:
        pkg = types.ModuleType('lwsi')
        pkg.__path__ = [PKG]
        sys.modules['lwsi'] = pkg
    return importlib.import_module('lwsi.' + name)


lws = _load('lws')
lwo = _load('lwo3')
content = _load('content')
materials = _load('materials')


class Checker:
    def __init__(self):
        self._objects = {}      # resolved .lwo path -> (error or None, [image paths])

    def object_info(self, full):
        """Read an object once: (error, image paths its surfaces use)."""
        if full not in self._objects:
            try:
                lwo.read_lwo(full)
            except Exception as e:
                self._objects[full] = (f'{type(e).__name__}: {e}', [])
                return self._objects[full]
            try:
                surfs = materials.read_surfaces(full)
            except Exception as e:
                self._objects[full] = (f'surfaces unreadable ({type(e).__name__}: {e})', [])
                return self._objects[full]
            images = []
            for s in surfs.values():
                for node in s.nodes.values():
                    if getattr(node, 'image', None) and node.image.get('path'):
                        images.append(node.image['path'])
                for blk in s.blocks:
                    if blk.get('image'):
                        images.append(blk['image'])
            self._objects[full] = (None, list(dict.fromkeys(images)))
        return self._objects[full]

    def check(self, scene_path, content_dir=None):
        """Return a report dict for one scene."""
        rep = {'scene': scene_path, 'content_dir': None, 'detected': content_dir is None,
               'error': None, 'files': []}
        try:
            sc = lws.read_lws(scene_path)
        except Exception as e:
            rep['error'] = f'{type(e).__name__}: {e}'
            return rep
        root = content_dir or content.guess_content_dir(scene_path, sc)
        rep['content_dir'] = root
        resolver = content.ContentResolver(root)

        def add(kind, path, full, problem=None, used_by=None):
            rep['files'].append({'kind': kind, 'path': path, 'found': full,
                                 'problem': problem, 'used_by': used_by})

        seen_images = set()
        paths = [it.path for it in sc.items if it.kind == 'object' and it.path]
        for path in dict.fromkeys(paths):
            full = resolver.resolve(path)
            if full is None:
                add('object', path, None, 'missing')
                continue
            err, images = self.object_info(full)
            add('object', path, full, err and f'unreadable: {err}')
            for img in images:
                if img in seen_images:
                    continue
                seen_images.add(img)
                ifull = resolver.resolve(img, os.path.dirname(full))
                add('image', img, ifull, _image_problem(ifull), used_by=path)
        scene_images = [(img, 'Image World') for img in content.image_world_paths(sc)]
        scene_images.append((content.background_path(sc), 'background image'))
        for img, used_by in scene_images:
            if img and img not in seen_images:
                seen_images.add(img)
                ifull = resolver.resolve(img)
                add('image', img, ifull, _image_problem(ifull), used_by=used_by)
        return rep


def _image_problem(full):
    if full is None:
        return 'missing'
    try:
        with open(full, 'rb') as f:
            if not f.read(16):
                return 'unreadable: empty file'
    except OSError as e:
        return f'unreadable: {e.strerror}'
    return None


def find_scenes(paths):
    for p in paths:
        if os.path.isdir(p):
            for dp, dn, fn in os.walk(p):
                dn[:] = sorted(d for d in dn if not d.startswith('.'))
                for f in sorted(fn):
                    if f.lower().endswith('.lws'):
                        yield os.path.join(dp, f)
        else:
            yield p


def print_report(rep, verbose):
    print(rep['scene'])
    if rep['error']:
        print(f'  UNREADABLE scene: {rep["error"]}')
        return False
    how = 'detected' if rep['detected'] else 'given'
    print(f'  content directory: {rep["content_dir"]} ({how})')
    ok = True
    for kind in ('object', 'image'):
        files = [f for f in rep['files'] if f['kind'] == kind]
        bad = [f for f in files if f['problem']]
        print(f'  {kind}s: {len(files)} needed, {len(files) - len(bad)} ok'
              + (f', {len(bad)} with problems' if bad else ''))
        for f in files:
            if not f['problem'] and not verbose:
                continue
            ok = ok and not f['problem']
            status = f['problem'] if f['problem'] else 'ok'
            where = ''
            if f['found'] and verbose:
                short = _short(f['found'], rep['content_dir'])
                if short.replace('\\', '/') != f['path'].replace('\\', '/'):
                    where = f' -> {short}'      # found somewhere other than asked
            user = f'  (used by {f["used_by"]})' if f['used_by'] else ''
            print(f'    {status.split(":")[0].upper():<10} {f["path"]}{where}{user}')
            if f['problem'] and ':' in f['problem']:
                print(f'               {f["problem"].split(":", 1)[1].strip()}')
    objects = [f for f in rep['files'] if f['kind'] == 'object']
    unchecked = sum(1 for f in objects if f['problem'])
    if unchecked:
        print(f'  note: images of the {unchecked} object(s) with problems '
              'could not be checked')
    rel = [f for f in objects if not content.is_abs_lw_path(f['path'])]
    if rep['detected'] and rel and all(f['problem'] == 'missing' for f in rel):
        print('  hint: none of the objects were found from this folder; '
              'pass --content-dir with the LightWave content directory')
    return ok


def _short(path, root):
    rel = os.path.relpath(path, root)
    return path if rel.startswith('..') else rel


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Check that LightWave scenes have every object and image they need.")
    ap.add_argument('paths', nargs='+', help='.lws files or folders to search for them')
    ap.add_argument('--content-dir', help='LightWave content directory '
                    '(default: detected per scene, as the importer does)')
    ap.add_argument('-v', '--verbose', action='store_true',
                    help='also list the files that are fine, with where they were found')
    args = ap.parse_args(argv)

    scenes = list(find_scenes(args.paths))
    missing_args = [s for s in scenes if not os.path.isfile(s)]
    if missing_args:
        ap.error('not found: ' + ', '.join(missing_args))
    if not scenes:
        ap.error('no .lws scenes found')

    checker = Checker()
    complete = 0
    for i, scene in enumerate(scenes):
        if i:
            print()
        complete += print_report(checker.check(scene, args.content_dir), args.verbose)
    print(f'\n{complete} of {len(scenes)} scene(s) complete')
    return 0 if complete == len(scenes) else 1


if __name__ == '__main__':
    sys.exit(main())
