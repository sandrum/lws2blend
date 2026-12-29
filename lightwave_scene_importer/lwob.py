"""Reader for LWOB object files (LightWave 5 and earlier, including the
Amiga versions).

LWOB is the format LightWave used before version 6: a single layer, one
surface list (SRFS), polygons that name their surface by number, and
surfaces whose settings are percentages and whose textures (one per
channel) are described inline. This module turns it into the same data
the LWO2/LWO3 reader and the surface reader produce, so the rest of the
importer treats it like any other object.

Format reference: "LightWave 3D Object File Format", Allen Hastings and
Stuart Ferguson, revised 11/28/94.
"""
import math
import struct

import numpy as np

from .lwo3 import Layer, LWObject
from . import layers as L

# texture chunk -> channel name used by layers.py
_TEX_CHANNEL = {'CTEX': 'Color', 'DTEX': 'Diffuse', 'STEX': 'Specular',
                'RTEX': 'Reflection', 'TTEX': 'Transparency',
                'LTEX': 'Luminosity', 'BTEX': 'Bump'}
# value chunk -> legacy key
_PCT = {'LUMI': 'LUMI', 'DIFF': 'DIFF', 'SPEC': 'SPEC', 'REFL': 'REFL', 'TRAN': 'TRAN'}
_FLOAT = {'VLUM': 'LUMI', 'VDIF': 'DIFF', 'VSPC': 'SPEC', 'VRFL': 'REFL', 'VTRN': 'TRAN'}

# FLAG bits
_LUMINOUS, _SMOOTHING, _DOUBLE_SIDED = 1, 4, 256


def is_lwob(data):
    return data[:4] == b'FORM' and data[8:12] in (b'LWOB', b'LWLO')


def _s0(b, i):
    j = b.index(b'\0', i)
    n = j - i + 1
    return b[i:j].decode('latin-1'), i + n + (n & 1)


def _chunks(b, s, e, size_bytes=4):
    fmt = '>I' if size_bytes == 4 else '>H'
    i = s
    while i + 4 + size_bytes <= e:
        cid = b[i:i + 4].decode('latin-1')
        sz = struct.unpack(fmt, b[i + 4:i + 4 + size_bytes])[0]
        ds = i + 4 + size_bytes
        yield cid, b[ds:ds + sz]
        i = ds + sz + (sz & 1)


def _read_polys(d, layer, ptype, n_srfs):
    """POLS / PCHS: count, indices, surface number (1-based; negative means
    detail polygons follow, which LightWave renders like ordinary ones)."""
    i = 0
    end = len(d)
    tags = []

    def one():
        nonlocal i
        n = struct.unpack('>H', d[i:i + 2])[0]
        i += 2
        idx = struct.unpack('>' + 'H' * n, d[i:i + 2 * n])
        i += 2 * n
        srf = struct.unpack('>h', d[i:i + 2])[0]
        i += 2
        return idx, srf

    while i + 4 <= end:
        idx, srf = one()
        layer.polys.append(tuple(idx))
        layer.poly_type.append(ptype)
        tags.append(abs(srf) - 1 if srf else 0)
        if srf < 0:
            ndet = struct.unpack('>h', d[i:i + 2])[0]
            i += 2
            for _ in range(max(ndet, 0)):
                didx, dsrf = one()
                layer.polys.append(tuple(didx))
                layer.poly_type.append(ptype)
                tags.append(abs(dsrf) - 1 if dsrf else 0)
    tags = [t if 0 <= t < max(n_srfs, 1) else 0 for t in tags]
    old = layer.surf_tag if layer.surf_tag is not None else np.zeros(0, np.int32)
    layer.surf_tag = np.concatenate([old, np.array(tags, dtype=np.int32)])


def read_lwob(path):
    """Geometry of an LWOB file as an LWObject with one layer."""
    with open(path, 'rb') as f:
        b = f.read()
    if not is_lwob(b):
        raise ValueError(f'{path}: not an LWOB file')
    obj = LWObject(path)
    obj.version = 'LWOB'
    layer = Layer(0, 0, (0.0, 0.0, 0.0), '', None)
    obj.layers.append(layer)
    total = min(len(b), 8 + struct.unpack('>I', b[4:8])[0])
    for cid, d in _chunks(b, 12, total):
        if cid == 'PNTS':
            layer.points = np.frombuffer(d, dtype='>f4', count=len(d) // 12 * 3) \
                .reshape(-1, 3).astype(np.float32)
        elif cid == 'SRFS':
            i = 0
            while i < len(d) and d[i:i + 1] != b'':
                name, i = _s0(d, i)
                obj.tags.append(name)
        elif cid == 'POLS':
            _read_polys(d, layer, 'FACE', len(obj.tags))
        elif cid == 'PCHS':                 # LightWave 5 patches: subdivided
            _read_polys(d, layer, 'SUBD', len(obj.tags))
        elif cid == 'SURF':
            name, _ = _s0(d, 0)
            obj.surfaces[name] = {}
    return obj


def _gloss(n):
    """LWOB glossiness (16 low .. 1024 max, as 2^(10g+2)) -> 0..1."""
    if n <= 0:
        return 0.4
    return max(0.0, min(1.0, (math.log2(n) - 2.0) / 10.0))


def _texture(cid, kind):
    """A new texture layer for an LWOB texture chunk."""
    channel = _TEX_CHANNEL[cid]
    kind = kind.strip()
    low = kind.lower()
    if low.endswith('image map'):
        layer = L.new_layer('IMAP', channel)
        layer['projection'] = (L.PLANAR if low.startswith('planar') else
                               L.CYLINDRICAL if low.startswith('cylindrical') else
                               L.SPHERICAL if low.startswith('spherical') else
                               L.CUBIC if low.startswith('cubic') else
                               L.FRONT if low.startswith('front') else L.PLANAR)
        return layer
    layer = L.new_layer('PROC', channel)
    layer['func'] = kind
    return layer


def read_lwob_surfaces(path):
    """{surface name: LWSurface} for an LWOB file."""
    from .materials import LWSurface         # bpy-free, but avoid a cycle
    with open(path, 'rb') as f:
        b = f.read()
    total = min(len(b), 8 + struct.unpack('>I', b[4:8])[0])
    surfs = {}
    for cid, d in _chunks(b, 12, total):
        if cid != 'SURF':
            continue
        name, i = _s0(d, 0)
        s = LWSurface(name)
        legacy = s.legacy
        flags = 0
        sman = None
        tex = None                              # the texture being described
        for sid, v in _chunks(d, i, len(d), 2):
            if sid == 'COLR' and len(v) >= 3:
                legacy['COLR'] = tuple(c / 255.0 for c in v[:3])
            elif sid == 'FLAG':
                flags = struct.unpack('>H', v[:2])[0]
            elif sid in _PCT:
                legacy[_PCT[sid]] = struct.unpack('>H', v[:2])[0] / 256.0
            elif sid in _FLOAT:
                legacy[_FLOAT[sid]] = struct.unpack('>f', v[:4])[0]
            elif sid == 'GLOS':
                legacy['GLOS'] = _gloss(struct.unpack('>H', v[:2])[0])
            elif sid == 'SMAN':
                sman = struct.unpack('>f', v[:4])[0]
            elif sid == 'RIND':
                legacy['RIND'] = struct.unpack('>f', v[:4])[0]
            elif sid in _TEX_CHANNEL:
                tex = _texture(sid, _s0(v, 0)[0])
                s.blocks.append(tex)
            elif tex is None:
                continue
            elif sid == 'TFLG':
                f = struct.unpack('>H', v[:2])[0]
                tex['axis'] = 0 if f & 1 else 2 if f & 4 else 1
                tex['negative'] = bool(f & 16)
            elif sid == 'TSIZ':
                tex['size'] = tuple(x if abs(x) > 1e-9 else 1.0
                                    for x in struct.unpack('>fff', v[:12]))
            elif sid == 'TCTR':
                tex['center'] = struct.unpack('>fff', v[:12])
            elif sid == 'TIMG':
                img = _s0(v, 0)[0]
                tex['image'] = None if img in ('', '(none)') else img
            elif sid == 'TWRP':
                tex['wrap'] = struct.unpack('>HH', v[:4])
            elif sid == 'TCLR' and len(v) >= 3:
                tex['value'] = tuple(c / 255.0 for c in v[:3])
            elif sid == 'TVAL':
                tex['value'] = (struct.unpack('>H', v[:2])[0] / 256.0,)
            elif sid == 'TAMP':
                tex['amplitude'] = struct.unpack('>f', v[:4])[0]
            elif sid == 'TFP0' and tex['type'] == 'IMAP':     # width repeats
                tex['repeat'] = (struct.unpack('>f', v[:4])[0], tex['repeat'][1])
            elif sid == 'TFP1' and tex['type'] == 'IMAP':     # height repeats
                tex['repeat'] = (tex['repeat'][0], struct.unpack('>f', v[:4])[0])
            elif sid == 'TOPC':
                tex['opacity'] = struct.unpack('>f', v[:4])[0]
        if 'GLOS' not in legacy and legacy.get('SPEC'):
            legacy['GLOS'] = 0.4
        if flags & _LUMINOUS and 'LUMI' not in legacy:
            legacy['LUMI'] = 1.0
        # LightWave 5 leaves DIFF out when it is 0 (mostly on glowing surfaces)
        legacy.setdefault('DIFF', 0.0)
        if flags & _SMOOTHING:
            s.smoothing = sman if sman else math.radians(89.5)
        else:
            s.smoothing = 0.0
        s.double_sided = bool(flags & _DOUBLE_SIDED)
        # LightWave 5 has one texture per channel; give them a stable order
        for n, blk in enumerate(s.blocks):
            blk['ordinal'] = bytes([0x80 + n])
        s.blocks = [blk for blk in s.blocks
                    if blk['type'] != 'IMAP' or blk['image']]
        surfs[name] = s
    return surfs
