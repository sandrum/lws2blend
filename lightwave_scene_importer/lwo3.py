"""Reader for LightWave LWO2/LWO3 object files (LWOB is handed to lwob.py).

Returns plain Python/numpy data so it can be used both inside Blender and
in standalone tests. Coordinates are left in LightWave space (Y-up,
left-handed); conversion happens in the Blender builder.
"""
import struct
import numpy as np


class Layer:
    def __init__(self, number, flags, pivot, name, parent):
        self.number = number          # LAYR number (0-based in file)
        self.flags = flags            # bit0 = hidden
        self.pivot = pivot            # (x, y, z) LW space
        self.name = name
        self.parent = parent          # parent layer number or None
        self.points = np.zeros((0, 3), dtype=np.float32)
        self.polys = []               # list of tuples of point indices
        self.poly_type = []           # 'FACE' / 'PTCH' / 'SUBD' per poly
        self.surf_tag = None          # np.int32 per poly (index into tags)
        self.part_tag = None
        self.uv_maps = {}             # name -> {vert: (u, v)}
        self.uv_discont = {}          # name -> {(vert, poly): (u, v)}
        self.weight_maps = {}         # name -> {vert: w}
        self.normal_map = {}          # vert -> (nx, ny, nz)       (VMAP NORM)
        self.normal_disc = {}         # (vert, poly) -> normal     (VMAD NORM)
        self.morph_maps = {}          # name -> (kind 'MORF'|'SPOT', {vert: xyz})


class LWObject:
    def __init__(self, path):
        self.path = path
        self.tags = []
        self.layers = []
        self.clips = {}               # clip index -> image path
        self.surfaces = {}            # surface name -> raw dict
        self.version = None


def _s0(b, i):
    """Read a null-terminated, even-padded string. Returns (str, new_i)."""
    j = b.index(b'\x00', i)
    s = b[i:j].decode('latin-1')
    n = j - i + 1
    if n & 1:
        n += 1
    return s, i + n


def _vx(b, i):
    """Read a variable-length index (VX)."""
    if b[i] == 0xFF:
        return struct.unpack('>I', b[i:i + 4])[0] & 0x00FFFFFF, i + 4
    return (b[i] << 8) | b[i + 1], i + 2


def _iter_chunks(b, start, end, size_bytes):
    i = start
    fmt = '>I' if size_bytes == 4 else '>H'
    while i + 4 + size_bytes <= end:
        cid = b[i:i + 4]
        sz = struct.unpack(fmt, b[i + 4:i + 4 + size_bytes])[0]
        data_start = i + 4 + size_bytes
        yield cid, data_start, sz
        i = data_start + sz + (sz & 1)


def read_lwo(path):
    with open(path, 'rb') as f:
        b = f.read()
    if b[:4] == b'FORM' and b[8:12] in (b'LWOB', b'LWLO'):
        from .lwob import read_lwob          # LightWave 5 and earlier
        return read_lwob(path)
    if b[:4] != b'FORM' or b[8:12] not in (b'LWO2', b'LWO3'):
        raise ValueError(f'{path}: not a LightWave object file')
    obj = LWObject(path)
    obj.version = b[8:12].decode()
    lwo3 = obj.version == 'LWO3'
    total = 8 + struct.unpack('>I', b[4:8])[0]

    layer = None
    for cid, s, sz in _iter_chunks(b, 12, total, 4):
        e = s + sz
        if cid == b'TAGS':
            i = s
            while i < e:
                t, i = _s0(b, i)
                obj.tags.append(t)
        elif cid == b'LAYR':
            number, flags = struct.unpack('>HH', b[s:s + 4])
            pivot = struct.unpack('>fff', b[s + 4:s + 16])
            name, i = _s0(b, s + 16)
            parent = None
            if i + 2 <= e:
                p = struct.unpack('>h', b[i:i + 2])[0]
                parent = None if p == -1 else p
            layer = Layer(number, flags, pivot, name, parent)
            obj.layers.append(layer)
        elif cid == b'PNTS':
            if layer is None:                    # LWO without LAYR
                layer = Layer(0, 0, (0, 0, 0), '', None)
                obj.layers.append(layer)
            layer.points = np.frombuffer(b, dtype='>f4', count=sz // 4,
                                         offset=s).reshape(-1, 3).astype(np.float32)
        elif cid == b'POLS':
            ptype = b[s:s + 4].decode()
            i = s + 4
            polys = layer.polys
            types = layer.poly_type
            base = len(polys)
            while i < e:
                n = ((b[i] << 8) | b[i + 1]) & 0x03FF
                i += 2
                idx = []
                for _ in range(n):
                    if b[i] == 0xFF:
                        idx.append(struct.unpack('>I', b[i:i + 4])[0] & 0x00FFFFFF)
                        i += 4
                    else:
                        idx.append((b[i] << 8) | b[i + 1])
                        i += 2
                polys.append(tuple(idx))
                types.append(ptype)
            layer._pols_base = base
        elif cid == b'PTAG':
            # PTAG polygon indices are relative to the most recent POLS chunk
            ttype = b[s:s + 4]
            base = getattr(layer, '_pols_base', 0)
            i = s + 4
            if ttype in (b'SURF', b'PART'):
                attr = 'surf_tag' if ttype == b'SURF' else 'part_tag'
                arr = getattr(layer, attr)
                if arr is None or len(arr) < len(layer.polys):
                    new = np.full(len(layer.polys), -1, dtype=np.int32)
                    if arr is not None:
                        new[:len(arr)] = arr
                    arr = new
                    setattr(layer, attr, arr)
                while i < e:
                    p, i = _vx(b, i)
                    tag = struct.unpack('>H', b[i:i + 2])[0]
                    i += 2
                    if base + p < len(arr):
                        arr[base + p] = tag
        elif cid in (b'VMAP', b'VMAD'):
            vtype = b[s:s + 4]
            dim = struct.unpack('>H', b[s + 4:s + 6])[0]
            name, i = _s0(b, s + 6)
            if vtype not in (b'TXUV', b'WGHT', b'NORM', b'MORF', b'SPOT'):
                continue
            fmt = '>' + 'f' * dim
            step = 4 * dim
            out = {}
            if cid == b'VMAP':
                while i < e:
                    v, i = _vx(b, i)
                    out[v] = struct.unpack(fmt, b[i:i + step])
                    i += step
                if vtype == b'TXUV':
                    layer.uv_maps.setdefault(name, {}).update(out)
                elif vtype == b'WGHT':
                    layer.weight_maps.setdefault(name, {}).update(
                        {k: v[0] for k, v in out.items()})
                elif vtype == b'NORM':
                    layer.normal_map.update(out)
                else:
                    layer.morph_maps.setdefault(name, (vtype.decode(), {}))[1].update(out)
            else:
                base = getattr(layer, '_pols_base', 0)
                while i < e:
                    v, i = _vx(b, i)
                    p, i = _vx(b, i)
                    out[(v, base + p)] = struct.unpack(fmt, b[i:i + step])
                    i += step
                if vtype == b'TXUV':
                    layer.uv_discont.setdefault(name, {}).update(out)
                elif vtype == b'NORM':
                    layer.normal_disc.update(out)
        elif cid == b'FORM' and lwo3:
            ftype = b[s:s + 4]
            if ftype == b'CLIP':
                _read_clip3(b, s + 4, e, obj)
            elif ftype == b'SURF':
                _read_surf3(b, s + 4, e, obj)
        elif cid == b'CLIP' and not lwo3:
            idx = struct.unpack('>I', b[s:s + 4])[0]
            for sid, ss, ssz in _iter_chunks(b, s + 4, e, 2):
                if sid == b'STIL':
                    obj.clips[idx] = _s0(b, ss)[0]
        elif cid == b'SURF' and not lwo3:
            name, _ = _s0(b, s)
            obj.surfaces[name] = {}
    return obj


# In LWO3, nested FORMs carry their primary payload in a chunk whose ID is
# four spaces: FORM CLIP { '    ' <index> ; FORM STIL { '    ' <path> } }
_BLANK = b'    '


def _read_clip3(b, s, e, obj):
    idx = None
    for cid, cs, csz in _iter_chunks(b, s, e, 4):
        if cid == _BLANK and idx is None:
            idx = struct.unpack('>I', b[cs:cs + 4])[0]
        elif cid == b'FORM' and b[cs:cs + 4] in (b'STIL', b'ISEQ'):
            for sid, ss, ssz in _iter_chunks(b, cs + 4, cs + csz, 4):
                if sid == _BLANK:
                    obj.clips[idx] = _s0(b, ss)[0]
                    break


def _read_surf3(b, s, e, obj):
    surf = {'chunks': {}, 'nodes_raw': None}
    name = None
    for cid, cs, csz in _iter_chunks(b, s, e, 4):
        if cid == _BLANK and name is None:
            name, i = _s0(b, cs)
            if i < cs + csz:
                surf['source'] = _s0(b, i)[0]
        elif cid == b'FORM':
            ftype = b[cs:cs + 4]
            if ftype == b'NODS' or ftype == b'FNOD':
                surf['nodes_raw'] = (cs, cs + csz)
            surf['chunks'].setdefault(ftype.decode('latin-1'), []).append((cs, csz))
        else:
            surf['chunks'].setdefault(cid.decode('latin-1'), []).append(b[cs:cs + csz])
    obj.surfaces[name] = surf
