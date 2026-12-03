"""Survey which LightWave features a library of scenes and objects uses.

    python dev/survey_library.py "D:\\path\\to\\LightWave content" [-o survey.json]

Read-only: it opens .lws and .lwo files, never writes next to them. Only
chunk headers and small chunks are read from objects, so large libraries
scan quickly. Uses the Python standard library only.

The report counts, for every feature, how many files use it and lists a few
examples, so importer work can be prioritised by what is actually used.
"""
import argparse
import collections
import json
import os
import re
import struct
import sys
import time

EXAMPLES = 5
SKIP_DIRS = {'.git', '__pycache__', 'GridCache'}


class Tally:
    def __init__(self):
        self.files = collections.Counter()       # feature -> number of files
        self.total = collections.Counter()       # feature -> occurrences
        self.examples = collections.defaultdict(list)

    def add(self, feature, path, n=1):
        self.total[feature] += n

    def file_has(self, features, path):
        for f in features:
            self.files[f] += 1
            ex = self.examples[f]
            if len(ex) < EXAMPLES:
                ex.append(path)

    def report(self, root):
        out = {}
        for f, n in self.files.most_common():
            out[f] = {'files': n, 'occurrences': self.total[f],
                      'examples': [os.path.relpath(p, root) for p in self.examples[f]]}
        return out


# ------------------------------------------------------------------ scenes

ITEM_STARTS = ('LoadObjectLayer', 'LoadObject', 'AddNullObject', 'AddBone',
               'AddLight', 'AddCamera', 'AddPartigon')


def scan_lws(path, tally):
    feats = set()
    counts = collections.Counter()
    try:
        with open(path, 'r', encoding='latin-1', errors='replace') as f:
            first = f.readline().strip()
            if first != 'LWSC':
                return False
            version = f.readline().strip()
            feats.add(f'scene version {version}')
            cur = None
            plugin = None
            for line in f:
                s = line.strip()
                if not s:
                    continue
                parts = s.split()
                kw = parts[0]
                if kw == 'Plugin' and len(parts) >= 4:
                    plugin = (parts[1], parts[3])
                    feats.add(f'plugin {parts[1]}: {parts[3]}')
                    counts[f'plugin {parts[1]}: {parts[3]}'] += 1
                    continue
                if kw == 'EndPlugin':
                    plugin = None
                    continue
                if plugin is not None:
                    continue
                if kw in ITEM_STARTS:
                    cur = kw
                    counts[f'item {kw}'] += 1
                    feats.add(f'item {kw}')
                    if kw == 'LoadObjectLayer' and len(parts) > 2 and not re.fullmatch(r'[0-9A-Fa-f]{8}', parts[2]):
                        feats.add('scene without item IDs (LW 6-9 style)')
                    continue
                if kw.startswith('{') or kw[0].isdigit() or kw[0] == '-':
                    continue
                if '(envelope)' in parts:
                    feats.add(f'animated setting {kw}')
                    counts[f'animated setting {kw}'] += 1
                if kw in ('HController', 'PController', 'BController') and len(parts) > 1 and parts[1] == '3':
                    feats.add(f'IK on {"bones" if cur == "AddBone" else "objects/other items"}')
                if kw == 'PivotRotation' and any(float(x) != 0 for x in parts[1:4] if _num(x)):
                    feats.add('pivot rotation')
                if kw == 'ItemActive' and parts[1:2] == ['0']:
                    feats.add('inactive items')
                if kw == 'ObjectDissolve':
                    feats.add('object dissolve')
                if kw == 'LightType' and len(parts) > 1:
                    feats.add(f'light type {parts[1]}')
                if kw == 'LightFalloffType' and len(parts) > 1:
                    feats.add(f'light falloff type {parts[1]}')
                if kw in ('EnableRadiosity', 'DepthOfField', 'MotionBlur', 'EnableVolumetricLights',
                          'FogType', 'Stereoscopic', 'EnableCaustics', 'UseGlobalIllumination') \
                        and len(parts) > 1 and parts[1] not in ('0',):
                    feats.add(f'{kw} on')
                feats.add(f'keyword {kw}')
    except OSError as e:
        tally.file_has([f'unreadable scene ({e.__class__.__name__})'], path)
        return False
    for k, n in counts.items():
        tally.add(k, path, n)
    tally.file_has(sorted(feats), path)
    return True


def _num(x):
    try:
        float(x)
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ objects

def _read_s0(data, i=0):
    j = data.find(b'\0', i)
    if j < 0:
        j = len(data)
    return data[i:j].decode('latin-1', 'replace')


def scan_lwo(path, tally):
    feats = set()
    counts = collections.Counter()
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] != b'FORM':
                return False
            kind = head[8:12].decode('latin-1')
            if kind not in ('LWO2', 'LWO3', 'LWOB', 'LWLO'):
                return False
            feats.add(f'object format {kind}')
            if kind in ('LWOB', 'LWLO'):
                tally.file_has(sorted(feats), path)       # LightWave 5 objects
                return True
            end = min(size, 8 + struct.unpack('>I', head[4:8])[0])
            pos = 12
            layers = 0
            while pos + 8 <= end:
                f.seek(pos)
                h = f.read(8)
                cid = h[:4]
                sz = struct.unpack('>I', h[4:8])[0]
                data_pos = pos + 8
                if cid == b'LAYR':
                    layers += 1
                elif cid == b'POLS':
                    t = f.read(4).decode('latin-1', 'replace')
                    feats.add(f'polygon type {t}')
                    counts[f'polygon type {t}'] += 1
                elif cid in (b'VMAP', b'VMAD'):
                    d = f.read(min(sz, 300))
                    t = d[:4].decode('latin-1', 'replace')
                    feats.add(f'{cid.decode()} {t}')
                    counts[f'{cid.decode()} {t}'] += 1
                elif cid == b'PTAG':
                    t = f.read(4).decode('latin-1', 'replace')
                    feats.add(f'polygon tags {t}')
                elif cid == b'FORM':
                    t = f.read(4)
                    if t == b'SURF' and sz < 4_000_000:
                        _scan_surf3(f.read(sz - 4), feats, counts)
                    elif t == b'CLIP' and sz < 1_000_000:
                        _scan_clip3(f.read(sz - 4), feats)
                    else:
                        feats.add(f'top-level FORM {t.decode("latin-1", "replace")}')
                elif cid == b'SURF' and kind == 'LWO2' and sz < 4_000_000:
                    _scan_surf2(f.read(sz), feats, counts)
                elif cid == b'CLIP' and kind == 'LWO2':
                    d = f.read(min(sz, 1000))
                    for sub in (b'STIL', b'ISEQ', b'ANIM', b'XREF', b'STCC'):
                        if sub in d:
                            feats.add(f'clip {sub.decode()}')
                    _image_ext(d, feats)
                else:
                    feats.add(f'chunk {cid.decode("latin-1", "replace")}')
                pos = data_pos + sz + (sz & 1)
            if layers > 1:
                feats.add('multiple layers')
    except (OSError, struct.error) as e:
        tally.file_has([f'unreadable object ({e.__class__.__name__})'], path)
        return False
    for k, n in counts.items():
        tally.add(k, path, n)
    tally.file_has(sorted(feats), path)
    return True


def _image_ext(d, feats):
    for m in re.finditer(rb'\.(png|jpe?g|tga|tiff?|exr|hdr|psd|bmp|iff|gif|dds|tx|webp)\0', d, re.I):
        feats.add(f'image format .{m.group(1).decode().lower()}')


def _scan_clip3(d, feats):
    for sub in (b'STIL', b'ISEQ', b'ANIM', b'XREF', b'STCC'):
        if b'FORM' in d and sub in d:
            feats.add(f'clip {sub.decode()}')
    _image_ext(d, feats)


def _scan_surf3(d, feats, counts):
    if b'NODS' in d:
        feats.add('surface node graph')
        for m in re.finditer(rb'NSRV.{4}([^\0]+)\0', d, re.S):
            n = m.group(1).decode('latin-1', 'replace')
            feats.add(f'node {n}')
            counts[f'node {n}'] += 1
    else:
        feats.add('surface classic (LWO3)')
    # classic texture layers in LWO3 are FORM BLOK { FORM IMAP|PROC|GRAD|SHDR ... }
    nods = d.find(b'NODS')
    for m in re.finditer(rb'FORM.{4}BLOK.{0,16}?FORM.{4}(PROC|GRAD|SHDR|IMAP)', d, re.S):
        where = 'inside a node' if 0 <= nods < m.start() else 'classic surface'
        feats.add(f'texture layer {m.group(1).decode()} ({where}, LWO3)')


def _scan_surf2(d, feats, counts):
    feats.add('surface classic (LWO2)')
    i = 0
    # skip name + source
    for _ in range(2):
        j = d.find(b'\0', i)
        if j < 0:
            return
        n = j - i + 1
        i += n + (n & 1)
    while i + 6 <= len(d):
        cid = d[i:i + 4]
        sz = struct.unpack('>H', d[i + 4:i + 6])[0]
        body = d[i + 6:i + 6 + sz]
        name = cid.decode('latin-1', 'replace')
        if name == 'BLOK' and len(body) >= 6:
            btype = body[:4].decode('latin-1', 'replace')
            feats.add(f'texture layer {btype}')
            hsz = struct.unpack('>H', body[4:6])[0]
            hdr = body[6:6 + hsz]
            k = hdr.find(b'CHAN')
            if k >= 0:
                feats.add(f'texture channel {hdr[k + 6:k + 10].decode("latin-1", "replace")}')
            if btype == 'PROC':
                k = body.find(b'FUNC')
                if k >= 0:
                    feats.add(f'procedural {_read_s0(body, k + 6)}')
            if btype == 'SHDR':
                k = body.find(b'FUNC')
                if k >= 0:
                    feats.add(f'shader plugin {_read_s0(body, k + 6)}')
        elif name in ('COLR', 'DIFF', 'LUMI', 'SPEC', 'REFL', 'TRAN', 'TRNL', 'GLOS',
                      'BUMP', 'SIDE', 'SMAN', 'RIND', 'RFOP', 'TROP', 'ALPH', 'LINE', 'CLRH', 'CLRF',
                      'ADTR', 'SHRP', 'GVAL', 'RBLR', 'TBLR', 'VCOL'):
            if name in ('TRAN', 'LUMI', 'REFL', 'TRNL', 'VCOL', 'LINE', 'ALPH', 'RBLR', 'TBLR'):
                feats.add(f'classic channel {name}')
        elif name == 'NODS':
            feats.add('surface node graph (LWO2)')
        i += 6 + sz + (sz & 1)


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('root')
    ap.add_argument('-o', '--output', default='survey.json')
    ap.add_argument('--include-conflict-copies', action='store_true',
                    help='also scan files named "... - Conflict N" (sync duplicates)')
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    scenes, objects = Tally(), Tally()
    n_lws = n_lwo = skipped = 0
    t0 = time.time()
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in SKIP_DIRS]
        for name in fn:
            low = name.lower()
            if not low.endswith(('.lws', '.lwo')):
                continue
            if not a.include_conflict_copies and ' - conflict ' in low:
                skipped += 1
                continue
            p = os.path.join(dp, name)
            if low.endswith('.lws'):
                n_lws += scan_lws(p, scenes)
            else:
                n_lwo += scan_lwo(p, objects)
            if (n_lws + n_lwo) % 200 == 0:
                print(f'  {n_lws} scenes, {n_lwo} objects...', file=sys.stderr)
    report = {
        'root': root,
        'scanned': {'scenes': n_lws, 'objects': n_lwo, 'conflict_copies_skipped': skipped,
                    'seconds': round(time.time() - t0, 1)},
        'scenes': scenes.report(root),
        'objects': objects.report(root),
    }
    with open(a.output, 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=1)
    print(f'{n_lws} scenes and {n_lwo} objects scanned in {report["scanned"]["seconds"]}s '
          f'-> {os.path.abspath(a.output)}')


if __name__ == '__main__':
    main()
