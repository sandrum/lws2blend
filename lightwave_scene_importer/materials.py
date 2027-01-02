"""LightWave surfaces -> Blender materials.

LWO3 surfaces carry a node graph (FORM NODS): nodes (NSRV server name +
NTAG with instance name and NDTA data) and connections (FORM NCON with
INME = destination node, IINM = destination input, IINN = source node,
IONM = source output). Each LightWave node is translated into one or a few
Blender nodes; inputs that are not connected take the LightWave values.

Older surfaces without nodes (COLR/DIFF/SPEC/... and BLOK texture layers)
are converted to a Principled BSDF as well.
"""
import math
import os
import re
import struct

from . import ilbm, layers
from .content import UDIM

try:
    import bpy
    from mathutils import Matrix, Vector
except ImportError:     # surfaces can be read without Blender (tools/check_scene.py)
    bpy = None

# ------------------------------------------------------------------ IFF tree


def _tree(b, s, e):
    """Parse a 4-byte-size IFF region into [(id, payload_or_children)]."""
    out = []
    i = s
    while i + 8 <= e:
        cid = b[i:i + 4]
        sz = struct.unpack('>I', b[i + 4:i + 8])[0]
        ds = i + 8
        if cid == b'FORM':
            out.append((b[ds:ds + 4].decode('latin-1'), _tree(b, ds + 4, ds + sz)))
        else:
            out.append((cid.decode('latin-1'), b[ds:ds + sz]))
        i = ds + sz + (sz & 1)
    return out


def _s(data):
    return data.split(b'\0', 1)[0].decode('latin-1')


def _find(tree, key):
    for k, v in tree:
        if k == key:
            return v
    return None


def _findall(tree, key):
    return [v for k, v in tree if k == key]


def _u4(data):
    return struct.unpack('>I', data[:4])[0]


def _f4(data):
    return struct.unpack('>f', data[:4])[0]


def _attr_values(ndta):
    """Read ATTR/META/ADAT entries (node parameters) -> {name: value}."""
    vals = {}
    attr = _find(ndta, 'ATTR') or _find(ndta, 'SATR')
    meta = _find(attr, 'META') if attr else None
    adat = _find(meta, 'ADAT') if meta else None
    if not adat:
        return vals
    for k, entr in adat:
        if k != 'ENTR':
            continue
        name = _s(_find(entr, 'NAME') or b'')
        valu = _find(entr, 'VALU')
        vals[name] = _read_valu(valu) if valu else None
    return vals


def _read_valu(valu):
    kind = None
    for k, v in valu:
        if k == '    ' and kind is None:
            kind = _s(v)
            raw = v[len(v.split(b'\0', 1)[0]) + 1:]
            raw = raw[1:] if (len(kind) + 1) & 1 else raw
            if kind == 'int' and len(raw) >= 4:
                return struct.unpack('>i', raw[:4])[0]
            if kind == 'double' and len(raw) >= 8:
                return struct.unpack('>d', raw[:8])[0]
            if kind == 'float' and len(raw) >= 4:
                return struct.unpack('>f', raw[:4])[0]
        elif k == 'VALU':
            for kk, vv in v:
                if kk == '    ' and len(vv) >= 4:
                    n = _u4(vv)
                    d = struct.unpack('>' + 'd' * n, vv[4:4 + 8 * n])
                    return d[0] if n == 1 else d
    return None


def _vprm(tree, key, default):
    """Image node parameters: FORM <key> { FORM VPRM { ...; FORM VPVL {f4..} } }"""
    f = _find(tree, key)
    if not f:
        return default
    vprm = _find(f, 'VPRM')
    vpvl = _find(vprm, 'VPVL') if vprm else None
    raw = _find(vpvl, '    ') if vpvl else None
    if raw is None:
        return default
    n = (len(raw) - 2) // 4
    v = struct.unpack('>' + 'f' * n, raw[:4 * n])
    return v[0] if n == 1 else v


# ------------------------------------------------------------------ parse


def _clip_path(clip):
    """Image path of a CLIP form (None if it has no file). The tile number
    of a UDIM tile set becomes <UDIM>."""
    for kind, v in clip or []:
        if kind not in ('STIL', 'ISEQ', 'UDIM') or not isinstance(v, list):
            continue
        path = _s(_find(v, '    ') or b'')
        if kind == 'UDIM':
            path = re.sub(r'1\d{3}(?=\.[^./\\]*$)', UDIM, path)
        return path or None
    return None


class LWNode:
    def __init__(self, server, name, ndta):
        self.server = server
        self.name = name
        self.ndta = ndta or []
        self.values = _attr_values(self.ndta) if self.ndta else {}
        self.image = None
        self.gradient = None
        if server in ('Image', 'NormalMap'):
            self._parse_image()
        elif server == 'Gradient':
            self._parse_gradient()

    def _parse_gradient(self):
        keys = []
        ckey = _find(self.ndta, 'CKEY')
        cur = None
        for k, v in (ckey or []):
            if k == 'CKNM':
                cur = {'pos': 0.0, 'color': (1, 1, 1), 'alpha': 1.0}
                keys.append(cur)
            elif cur is None:
                continue
            elif k == 'CKPS':
                cur['pos'] = _vprm([('CKPS', v)], 'CKPS', 0.0)
            elif k == 'CKCL':
                cur['color'] = _vprm([('CKCL', v)], 'CKCL', (1, 1, 1))
            elif k == 'CKAL':
                cur['alpha'] = _vprm([('CKAL', v)], 'CKAL', 1.0)
        self.gradient = {'keys': keys,
                         'background': _vprm(self.ndta, 'CKBG', (0, 0, 0))}

    def _parse_image(self):
        t = self.ndta
        img = {}
        iimg = _find(t, 'IIMG')
        path = _clip_path(_find(iimg, 'CLIP')) if iimg else None
        if path:
            img['path'] = path
        img['uv'] = _s(_find(t, 'IUVI') or b'') or None
        imap = _find(t, 'IMAP')
        img['projection'] = _u4(imap) if imap else 5
        iaxs = _find(t, 'IAXS')
        img['axis'] = _u4(iaxs) if iaxs else 0
        img['invert'] = bool(_u4(_find(t, 'INCR') or b'\0\0\0\0'))
        img['invert_alpha'] = bool(_u4(_find(t, 'IINV') or b'\0\0\0\0'))
        img['blend'] = _u4(_find(t, 'IMOD') or b'\0\0\0\0')
        img['reference'] = _s(_find(t, 'IREF') or b'')
        img['opacity'] = _vprm(t, 'IOPC', 1.0)
        img['background'] = _vprm(t, 'IBGC', (0.0, 0.0, 0.0))
        img['scale'] = _vprm(t, 'ISCL', (1.0, 1.0, 1.0))
        img['position'] = _vprm(t, 'IPOS', (0.0, 0.0, 0.0))
        img['rotation'] = _vprm(t, 'IROT', (0.0, 0.0, 0.0))
        img['u_tile'] = _u4(_find(t, 'IUTL') or b'\0\0\0\1')
        img['v_tile'] = _u4(_find(t, 'IVTL') or b'\0\0\0\1')
        img['u_repeat'] = _vprm(t, 'IUTD', 1.0)
        img['v_repeat'] = _vprm(t, 'IVTD', 1.0)
        img['amplitude'] = _vprm(t, 'IBMP', 1.0)         # bump / normal strength
        # NormalMap: flipped channels (Y is a DirectX map)
        img['flip'] = tuple(bool(_u4(_find(t, k) or b'\0\0\0\0'))
                            for k in ('IINX', 'IINY', 'IINZ'))
        img['pixel_blend'] = bool(_u4(_find(t, 'IPIX') or b'\0\0\0\1'))
        self.image = img


def _load_image(full):
    """A Blender image for a texture file. Amiga IFF ILBM images (Blender
    can't read them) are decoded here and packed into the .blend."""
    try:
        with open(full, 'rb') as f:
            head = f.read(12)
    except OSError:
        return None
    if ilbm.is_ilbm(head):
        try:
            with open(full, 'rb') as f:
                w, h, px = ilbm.decode(f.read())
        except Exception:
            return None
        img = bpy.data.images.new(os.path.basename(full), w, h, alpha=True)
        img.pixels.foreach_set((px[::-1].astype('float32') / 255.0).ravel())
        img.filepath_raw = full
        img.pack()
        return img
    try:
        return bpy.data.images.load(full, check_existing=False)
    except RuntimeError:
        return None


class LWSurface:
    def __init__(self, name):
        self.name = name
        self.nodes = {}
        self.links = []          # (dst_node, dst_input, src_node, src_output)
        self.legacy = {}         # classic channels
        self.blocks = []         # classic texture layers (layers.py dicts)
        self.clips = {}          # clip index -> image path (LWO3)
        self.double_sided = False
        self.smoothing = None


def parse_surface(obj_bytes, start, end):
    t = _tree(obj_bytes, start, end)
    name = None
    surf = None
    for k, v in t:
        if k == '    ' and name is None:
            name = _s(v)
            surf = LWSurface(name)
        elif surf is None:
            continue
        elif k == 'NODS':
            _parse_nodes(v, surf)
        elif k in ('COLR',):
            surf.legacy['COLR'] = struct.unpack('>fff', v[:12])
        elif k in ('DIFF', 'SPEC', 'LUMI', 'TRAN', 'REFL', 'GLOS', 'TRNL', 'RIND', 'BUMP'):
            surf.legacy[k] = _f4(v)
        elif k == 'SMAN':
            surf.smoothing = _f4(v)
        elif k == 'SIDE':
            surf.double_sided = (struct.unpack('>H', v[:2])[0] & 3) == 3
        elif k == 'BLOK':
            surf.blocks.append(v)
    return surf


def _parse_nodes(nods, surf):
    nnds = _find(nods, 'NNDS') or []
    server = None
    for k, v in nnds:
        if k == 'NSRV':
            server = _s(v)
        elif k == 'NTAG' and server:
            name = _s(_find(v, 'NNME') or b'') or server
            surf.nodes[name] = LWNode(server, name, _find(v, 'NDTA'))
            server = None
    for con in _findall(nods, 'NCON'):
        cur = {}
        for k, v in con:
            cur[k] = _s(v)
            if k == 'IONM':
                surf.links.append((cur.get('INME'), cur.get('IINM'),
                                   cur.get('IINN'), cur.get('IONM')))
                cur = {}


def _sub2(b, s, e):
    """LWO2 sub-chunks: 4-byte id + 2-byte size."""
    out = []
    i = s
    while i + 6 <= e:
        cid = b[i:i + 4].decode('latin-1')
        sz = struct.unpack('>H', b[i + 4:i + 6])[0]
        out.append((cid, b[i + 6:i + 6 + sz]))
        i += 6 + sz + (sz & 1)
    return out


def _s0(data, i=0):
    j = data.index(b'\0', i)
    n = j - i + 1
    return data[i:j].decode('latin-1'), i + n + (n & 1)


def _vx2(data, i):
    if data[i] == 0xFF:
        return struct.unpack('>I', data[i:i + 4])[0] & 0xFFFFFF, i + 4
    return struct.unpack('>H', data[i:i + 2])[0], i + 2


def _parse_surface_lwo2(b, s, e, clips):
    name, i = _s0(b[s:e])
    _, i = _s0(b[s:e], i)            # source surface (unused)
    surf = LWSurface(name)
    for cid, d in _sub2(b, s + i, e):
        if cid == 'COLR':
            surf.legacy['COLR'] = struct.unpack('>fff', d[:12])
        elif cid in ('DIFF', 'SPEC', 'LUMI', 'TRAN', 'REFL', 'GLOS', 'TRNL', 'RIND', 'BUMP'):
            surf.legacy[cid] = struct.unpack('>f', d[:4])[0]
        elif cid == 'SMAN':
            surf.smoothing = struct.unpack('>f', d[:4])[0]
        elif cid == 'SIDE':
            surf.double_sided = (struct.unpack('>H', d[:2])[0] & 3) == 3
        elif cid == 'BLOK':
            blk = layers.parse_lwo2(d, clips)
            if blk:
                surf.blocks.append(blk)
    return surf



def _clips_lwo2(b, total):
    clips = {}
    i = 12
    while i + 8 <= total:
        cid = b[i:i + 4]
        sz = struct.unpack('>I', b[i + 4:i + 8])[0]
        if cid == b'CLIP':
            idx = struct.unpack('>I', b[i + 8:i + 12])[0]
            for sid, d in _sub2(b, i + 12, i + 8 + sz):
                if sid == 'STIL':
                    clips[idx] = _s0(d)[0]
        i += 8 + sz + (sz & 1)
    return clips


def read_surfaces(lwo_path):
    """Return {surface name: LWSurface} for an LWOB, LWO2 or LWO3 object."""
    with open(lwo_path, 'rb') as f:
        b = f.read()
    if b[8:12] in (b'LWOB', b'LWLO'):
        from .lwob import read_lwob_surfaces
        return read_lwob_surfaces(lwo_path)
    total = 8 + struct.unpack('>I', b[4:8])[0]
    surfs = {}
    if b[8:12] == b'LWO2':
        clips = _clips_lwo2(b, total)
        i = 12
        while i + 8 <= total:
            cid = b[i:i + 4]
            sz = struct.unpack('>I', b[i + 4:i + 8])[0]
            if cid == b'SURF':
                srf = _parse_surface_lwo2(b, i + 8, i + 8 + sz, clips)
                surfs[srf.name] = srf
            i += 8 + sz + (sz & 1)
        return surfs
    clips = {}
    i = 12
    while i + 8 <= total:
        cid = b[i:i + 4]
        sz = struct.unpack('>I', b[i + 4:i + 8])[0]
        if cid == b'FORM' and b[i + 8:i + 12] == b'CLIP':
            t = _tree(b, i + 12, i + 8 + sz)
            idx = _find(t, '    ')
            path = _clip_path(t)
            if path and idx:
                clips[_u4(idx)] = path
        elif cid == b'FORM' and b[i + 8:i + 12] == b'SURF':
            s = parse_surface(b, i + 12, i + 8 + sz)
            if s is not None:
                surfs[s.name] = s
        i += 8 + sz + (sz & 1)
    for s in surfs.values():
        s.clips = clips
    return surfs


# ------------------------------------------------------------------ build

# Measured on LightWave 2019 renders (dev/make_node_test.py). An Image node's
# bump turns the normal N into N (1 - BUMP_FLATTEN a H) - BUMP_SLOPE a grad H,
# with H the picture's brightness put through an sRGB decode (on top of the
# scene's own colour conversion; a power of BUMP_GAMMA is within 1%), a the
# amplitude, and the gradient per UV tile. A normal map's direction takes the
# place of the first N only. OCCLUSION_OPEN is what an Occlusion node gives in the open.
BUMP_GAMMA = 2.3
BUMP_SLOPE = 0.044
BUMP_FLATTEN = 0.21
BUMP_LAYER = 5.4                 # the same for a Bump Layer's procedurals, per texture size
OCCLUSION_OPEN = 1.128

# The Image node's Mapping numbers, as layers.py's (the classic layers' order
# differs), and its Blending and U/V Tiling modes
_PROJECTIONS = {0: layers.PLANAR, 1: layers.SPHERICAL, 2: layers.CYLINDRICAL,
                3: layers.FRONT, 4: layers.CUBIC}
_BLENDS = {0: 'MIX', 1: 'ADD', 2: 'SUBTRACT', 3: 'MULTIPLY', 4: 'SCREEN', 5: 'DARKEN',
           6: 'LIGHTEN', 7: 'DIFFERENCE'}
_TILINGS = {0: 'CLIP', 1: 'REPEAT', 2: 'MIRROR', 3: 'EXTEND'}

# Procedural texture nodes: the first letter of their chunk names
_TEXTURES = {'Turbulence2D': 'T', 'Turbulent Noise': 'T', 'Turbulence': 'T', 'Honeycomb': 'H',
             'Crumple': 'C', 'Crackle': 'C'}
# Outputs of the Input node -> (Blender node, its output)
_INPUTS = {'Ray Distance': ('ShaderNodeCameraData', 'View Distance'),
           'Smooth Normal': ('ShaderNodeNewGeometry', 'Normal'),
           'Normal dU': ('ShaderNodeVectorMath', 'Vector')}

# LightWave Principled BSDF input -> (Blender input, converter)
_PRINCIPLED = {
    'Color': ('Base Color', None),
    'Roughness': ('Roughness', None),
    'Metallic': ('Metallic', None),
    'Specular': ('Specular IOR Level', None),
    'Specular Tint': ('Specular Tint', 'tint'),
    'Sheen': ('Sheen Weight', None),
    'Sheen Tint': ('Sheen Tint', 'tint'),
    'Subsurface': ('Subsurface Weight', None),
    'Distance': ('Subsurface Scale', None),
    'Luminous': ('Emission Strength', None),
    'Luminous Color': ('Emission Color', None),
    'Anisotropic': ('Anisotropic', None),
    'Rotation': ('Anisotropic Rotation', None),
    'Clearcoat': ('Coat Weight', None),
    'Clearcoat Gloss': ('Coat Roughness', 'invert'),
    'Transparency': ('Transmission Weight', None),
    'Refraction Index': ('IOR', None),
    'Normal': ('Normal', None),
}


class MaterialBuilder:
    def __init__(self, resolver, linear_8bit=True, log=print, ambient=None,
                 classic_diffuse=True, radiosity=True, srgb_data=False):
        self.resolver = resolver
        # LightWave's own highlight on Standard and classic surfaces
        self.classic_diffuse = classic_diffuse
        self.linear_8bit = linear_8bit
        # LightWave converts every 8-bit picture of an sRGB scene, data too
        self.srgb_data = srgb_data
        # LightWave ambient light (colour * intensity): a flat, unshadowed
        # term added to every diffuse surface.
        self.ambient = ambient if ambient and max(ambient) > 0 else None
        self.radiosity = radiosity
        self.log = log
        self.images = {}
        self.unsupported = set()
        self.has_classic_specular = False

    # -- images
    def image(self, path, data=False, hint_dir=None):
        full = self.resolver.resolve(path, hint_dir) if path else None
        if full is None:
            if path:
                self.log(f'  missing image: {path}')
            return None
        key = (full, data)
        if key not in self.images:
            img = (self._load_tiles(path, hint_dir) if UDIM in path
                   else _load_image(full))
            if img is None:
                self.log(f'  unreadable image: {path}')
                return None
            img.name = os.path.basename(full)
            img['lw_path'] = path
            try:
                if self.linear_8bit or (data and not self.srgb_data):
                    img.colorspace_settings.name = 'Non-Color'
            except TypeError:
                pass
            self.images[key] = img
        return self.images[key]

    def _load_tiles(self, path, hint_dir):
        """A UDIM tile set as one tiled image."""
        tiles = self.resolver.resolve_tiles(path, hint_dir)
        first = min(tiles)
        img = _load_image(tiles[first])
        if img is None:
            return None
        folder, name = os.path.split(tiles[first])
        at = len(os.path.basename(path.replace('\\', '/')).split(UDIM, 1)[0])
        img.source = 'TILED'
        img.filepath = os.path.join(folder, name[:at] + UDIM + name[at + 4:])
        have = {t.number for t in img.tiles}
        for n in sorted(set(tiles) - have):
            img.tiles.new(tile_number=n)
        for t in list(img.tiles):
            if t.number not in tiles and len(img.tiles) > 1:
                img.tiles.remove(t)
        return img

    # -- material
    def build(self, mat, surf, obj_dir=None, uv_size=None):
        """uv_size: function giving the metres one UV tile covers on this
        surface, for a UV map name (bump needs it)."""
        self.uv_size = uv_size or (lambda uv: 1.0)
        if bpy.app.version < (5, 0, 0):      # always on from Blender 5
            mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        out.location = (600, 0)
        if surf is None:
            bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
            nt.links.new(bsdf.outputs[0], out.inputs['Surface'])
            return
        mat.use_backface_culling = False
        self.uses_position = False
        self.weight_maps = set()
        self.absorption = None
        if not (surf.nodes and self._build_nodes(nt, out, surf, obj_dir)):
            self._build_legacy(nt, out, surf, obj_dir)
        if self.ambient:
            self._add_ambient(nt, out)
        self._see_through(nt)
        if self.classic_diffuse:
            self._classic_highlights(nt)
        if not self.radiosity:
            self._keep_glow_to_itself(mat)
        if self.uses_position:
            mat['lw_uses_position'] = True
        if self.weight_maps:
            mat['lw_weight_maps'] = sorted(self.weight_maps)

    def _keep_glow_to_itself(self, mat):
        """Without radiosity a glowing surface (luminosity or the ambient
        term) lights nothing else; in Cycles it would light its neighbours."""
        nt = mat.node_tree
        keep = None
        for n in list(nt.nodes):
            name = {'ShaderNodeBsdfPrincipled': 'Emission Strength',
                    'ShaderNodeEmission': 'Strength'}.get(n.bl_idname)
            if name is None:
                continue
            strength = n.inputs[name]
            if not strength.links and not strength.default_value:
                continue
            if keep is None:
                lp = nt.nodes.new('ShaderNodeLightPath')
                keep = nt.nodes.new('ShaderNodeMath')
                keep.operation = 'SUBTRACT'
                keep.label = 'LW glow: not on diffuse rays'
                keep.inputs[0].default_value = 1.0
                nt.links.new(lp.outputs['Is Diffuse Ray'], keep.inputs[1])
                mat.cycles.emission_sampling = 'NONE'
            mul = nt.nodes.new('ShaderNodeMath')
            mul.operation = 'MULTIPLY'
            if strength.links:
                nt.links.new(strength.links[0].from_socket, mul.inputs[0])
            else:
                mul.inputs[0].default_value = strength.default_value
            nt.links.new(keep.outputs[0], mul.inputs[1])
            nt.links.new(mul.outputs[0], strength)

    @staticmethod
    def _see_through(nt):
        """What transparency does to the rest of a surface in LightWave:
        Standard and classic surfaces glow less, and the colour of a
        Principled one doesn't tint what is seen through it."""
        for n in list(nt.nodes):
            if n.bl_idname != 'ShaderNodeBsdfPrincipled':
                continue
            clear = n.inputs['Transmission Weight']
            if not clear.links and clear.default_value <= 0.0:
                continue
            if n.get('lw_classic_diffuse'):
                glow = n.inputs['Emission Strength']
                if glow.links or glow.default_value:
                    _fade(nt, clear, glow)
            elif n.get('lw_clear_color') and (clear.links or clear.default_value >= 1.0):
                mix = nt.nodes.new('ShaderNodeMix')
                mix.data_type = 'RGBA'
                mix.location = (n.location[0] - 200, n.location[1] + 150)
                color = n.inputs['Base Color']
                a, b = (next(i for i in mix.inputs if i.identifier == k + '_Color') for k in 'AB')
                _copy_input(nt, clear, mix.inputs['Factor'])
                _copy_input(nt, color, a)
                b.default_value = (1.0, 1.0, 1.0, 1.0)
                nt.links.new(next(o for o in mix.outputs if o.identifier == 'Result_Color'), color)

    def _classic_highlights(self, nt):
        """LightWave's Standard/classic highlight, measured against LightWave
        2018+ renders (dev/make_std_test.py): a Phong-like lobe much tighter
        and stronger than Principled's, left out of diffuse bounces."""
        for n in list(nt.nodes):
            if n.bl_idname == 'ShaderNodeBsdfPrincipled' and n.get('lw_classic_diffuse'):
                lp = nt.nodes.new('ShaderNodeLightPath')
                lp.location = (n.location[0] - 700, n.location[1] - 850)
                self._classic_specular(nt, n, lp)

    def _classic_specular(self, nt, n, lp):
        """Replace Principled's specular with LightWave's highlight."""
        spec_in = n.inputs['Specular IOR Level']
        spec = spec_in.links[0].from_socket if spec_in.links else float(spec_in.default_value)
        if not spec_in.links and spec <= 0.0:
            return
        alpha, strength = classic_highlight(n.get('lw_gloss', 0.4))
        x, y = n.location
        gl = nt.nodes.new('ShaderNodeBsdfGlossy')
        gl.label = 'LW specular'
        gl.location = (x, y - 700)
        gl.distribution = 'GGX'
        gl.inputs['Roughness'].default_value = math.sqrt(alpha)
        self.has_classic_specular = True
        amt = nt.nodes.new('ShaderNodeMath')
        amt.operation = 'MULTIPLY'
        amt.use_clamp = False
        amt.location = (x - 250, y - 700)
        if not isinstance(spec, float):
            # a textured specular channel can stack past 100%
            clamp = nt.nodes.new('ShaderNodeClamp')
            clamp.location = (x - 450, y - 700)
            nt.links.new(spec, clamp.inputs['Value'])
            spec = clamp.outputs[0]
        else:
            spec = min(1.0, spec)
        if isinstance(spec, float):
            amt.inputs[0].default_value = spec
        else:
            nt.links.new(spec, amt.inputs[0])
        amt.inputs[1].default_value = strength
        # no highlight on diffuse (radiosity) bounces
        off = nt.nodes.new('ShaderNodeMath')
        off.operation = 'SUBTRACT'
        off.location = (x - 450, y - 850)
        off.inputs[0].default_value = 1.0
        nt.links.new(lp.outputs['Is Diffuse Ray'], off.inputs[1])
        amt2 = nt.nodes.new('ShaderNodeMath')
        amt2.operation = 'MULTIPLY'
        amt2.location = (x - 100, y - 850)
        nt.links.new(amt.outputs[0], amt2.inputs[0])
        nt.links.new(off.outputs[0], amt2.inputs[1])
        nt.links.new(amt2.outputs[0], gl.inputs['Color'])
        for l in list(spec_in.links):
            nt.links.remove(l)
        spec_in.default_value = 0.0
        for l in n.inputs['Normal'].links:
            nt.links.new(l.from_socket, gl.inputs['Normal'])
        out = n.outputs[0]
        targets = [l.to_socket for l in out.links]
        add = nt.nodes.new('ShaderNodeAddShader')
        add.location = (x + 300, y - 300)
        nt.links.new(out, add.inputs[0])
        nt.links.new(gl.outputs[0], add.inputs[1])
        for t in targets:
            nt.links.new(add.outputs[0], t)

    def _add_ambient(self, nt, out):
        """Surface colour (already scaled by diffuse) times the ambient
        light, emitted on top of the shaded result, as LightWave adds it.
        Done per BSDF, so combined materials add or tint it too."""
        for n in [n for n in nt.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled']:
            self._add_ambient_to(nt, n)

    def _add_ambient_to(self, nt, bsdf):
        shaded = bsdf.outputs[0]
        targets = [l.to_socket for l in shaded.links]
        if not targets:
            return
        amb = self.ambient
        x, y = bsdf.location
        emit = nt.nodes.new('ShaderNodeEmission')
        emit.label = 'LW ambient'
        emit.location = (x + 200, y - 250)
        base = bsdf.inputs['Base Color']
        if base.links:
            mul = nt.nodes.new('ShaderNodeMix')
            mul.data_type = 'RGBA'
            mul.blend_type = 'MULTIPLY'
            mul.inputs['Factor'].default_value = 1.0
            mul.location = (x, y - 250)
            nt.links.new(base.links[0].from_socket, mul.inputs['A'])
            mul.inputs['B'].default_value = (amb[0], amb[1], amb[2], 1)
            nt.links.new(mul.outputs['Result'], emit.inputs['Color'])
        else:
            c = base.default_value
            emit.inputs['Color'].default_value = (c[0] * amb[0], c[1] * amb[1], c[2] * amb[2], 1)
        clear = bsdf.inputs['Transmission Weight']
        if clear.links or clear.default_value > 0.0:
            _fade(nt, clear, emit.inputs['Strength'])
        add = nt.nodes.new('ShaderNodeAddShader')
        add.location = (x + 300, y - 100)
        nt.links.new(shaded, add.inputs[0])
        nt.links.new(emit.outputs[0], add.inputs[1])
        for t in targets:
            nt.links.new(add.outputs[0], t)

    def _build_nodes(self, nt, out, surf, obj_dir):
        # which node feeds Surface.Material?
        src = None
        for dst, dsti, s, so in surf.links:
            if surf.nodes.get(dst) and surf.nodes[dst].server == 'Surface' and dsti == 'Material':
                src = s
        if src is None:
            return False
        made = {}
        self.normals = {}           # BSDF node name -> normal socket
        self.bumps = {}             # BSDF node name -> [(height, amplitude, tile size)]

        def make(name, x):
            if name in made:
                return made[name]
            lw = surf.nodes.get(name)
            if lw is None:
                return None
            if lw.server in ('Multiply Material', 'Add Materials'):
                made[name] = None              # guards against a loop
                made[name] = self._combine(nt, lw, surf, make, x)
                return made[name]
            made[name] = self._make_node(nt, lw, x, surf, obj_dir)
            # wire its inputs
            y = 300
            for dst, dsti, s, so in surf.links:
                if dst != name:
                    continue
                src_bl = make(s, x - 400)
                if src_bl is None:
                    if lw.server == 'Vec Mul' and dsti in made[name]['inputs']:
                        # a source that can't be converted must not blacken it
                        made[name]['inputs'][dsti][0].default_value = (1.0, 1.0, 1.0)
                    continue
                self._connect(nt, src_bl, so, made[name], lw, dsti, y)
                y -= 220
            return made[name]

        shader = make(src, 200)
        if shader is None or shader.get('socket_out') is None:
            return False
        nt.links.new(shader['socket_out'], out.inputs['Surface'])
        if shader.get('absorption'):
            self._absorb(nt, out, *shader['absorption'])
        # Surface.Normal and Surface.Bump shade every material of the surface
        for dst, dsti, s, so in surf.links:
            if dsti not in ('Normal', 'Bump') or dst not in surf.nodes \
                    or surf.nodes[dst].server != 'Surface':
                continue
            src_bl = make(s, -200)
            for n in [n for n in nt.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled']:
                if src_bl is not None and dsti == 'Bump':
                    self._add_bump(n, src_bl, so)
                elif src_bl is not None:
                    self._set_normal(nt, n, src_bl, so)
        self._wire_normals(nt)
        return True

    @staticmethod
    def _absorb(nt, out, left, distance):
        """Colour glass by its depth: `left` of the light is left after
        `distance` metres (measured: exactly that, to the power of depth)."""
        depth = [-math.log(max(1e-4, min(1.0, c))) / max(1e-6, distance) for c in left]
        if max(depth) < 1e-6:
            return
        n = nt.nodes.new('ShaderNodeVolumeAbsorption')
        n.label = 'LW transmittance'
        n.location = (out.location[0] - 250, out.location[1] - 250)
        n.inputs['Density'].default_value = max(depth)
        n.inputs['Color'].default_value = (*(1.0 - d / max(depth) for d in depth), 1.0)
        nt.links.new(n.outputs[0], out.inputs['Volume'])

    # -- normals and bump
    def _set_normal(self, nt, bsdf, src, src_out):
        """Note a node's normal for a BSDF. One the material has of its own
        stays."""
        o = src['outputs'].get(src_out) or next(iter(src['outputs'].values()), None)
        if o is None or bsdf.name in self.normals:
            return
        if not src.get('is_normal'):
            nm = nt.nodes.new('ShaderNodeNormalMap')
            nt.links.new(o, nm.inputs['Color'])
            o = nm.outputs['Normal']
        self.normals[bsdf.name] = o

    def _add_bump(self, bsdf, src, src_out, height=1.0):
        """Note a node's bump for a BSDF; bumps add up."""
        if src.get('bumps') == [] and src_out == src.get('bump_out', 'Bump'):
            return                              # wired, but flat
        if src_out != src.get('bump_out', 'Bump') or not src.get('bumps'):
            self.unsupported.add('bump that does not come from an Image node')
            return
        self.bumps.setdefault(bsdf.name, []).extend(
            (h, a * height, size) for h, a, size in src['bumps'])

    def _wire_normals(self, nt):
        """Wire the normals and bumps noted for each BSDF."""
        def math_node(op, a, b=0.0, c=0.0):
            n = nt.nodes.new('ShaderNodeMath')
            n.operation = op
            n.location = at
            for s, v in zip(n.inputs, (a, b, c)):
                if isinstance(v, (int, float)):
                    s.default_value = v
                else:
                    nt.links.new(v, s)
            return n.outputs[0]

        def vector_node(op, a, b=None, scale=None):
            n = nt.nodes.new('ShaderNodeVectorMath')
            n.operation = op
            n.location = at
            nt.links.new(a, n.inputs[0])
            if b is not None:
                nt.links.new(b, n.inputs[1])
            if scale is not None:
                nt.links.new(scale, n.inputs['Scale'])
            return n.outputs['Value' if op == 'DOT_PRODUCT' else 'Vector']

        for name in dict.fromkeys([*self.normals, *self.bumps]):
            bsdf = nt.nodes[name]
            at = (bsdf.location[0] - 200, bsdf.location[1] - 500)
            normal = self.normals.get(name)
            if name in self.bumps:
                # The slope BUMP_SLOPE a grad H / (1 - BUMP_FLATTEN a H) is that
                # of the height -ln(1 - BUMP_FLATTEN a H) BUMP_SLOPE / BUMP_FLATTEN
                left = 1.0
                for h, a, size in self.bumps[name]:
                    left = math_node('MULTIPLY_ADD', h, -BUMP_FLATTEN * a, left)
                left = math_node('MAXIMUM', left, 0.05)
                bump = nt.nodes.new('ShaderNodeBump')
                bump.label = 'LW bump'
                bump.location = at
                bump.inputs['Strength'].default_value = 1.0
                bump.inputs['Distance'].default_value = (
                    self.bumps[name][0][2] * BUMP_SLOPE / BUMP_FLATTEN)
                nt.links.new(math_node('LOGARITHM', left, math.exp(-1)), bump.inputs['Height'])
                bumped = bump.outputs['Normal']
                if normal is None:
                    normal = bumped
                else:
                    # LightWave adds the bump's change of the surface's own
                    # normal N to the normal map's direction
                    own = nt.nodes.new('ShaderNodeNewGeometry').outputs['Normal']
                    length = math_node('DIVIDE', left, vector_node('DOT_PRODUCT', bumped, own))
                    moved = vector_node('SCALE', bumped, scale=length)
                    change = vector_node('SUBTRACT', moved, own)
                    normal = vector_node('NORMALIZE', vector_node('ADD', normal, change))
            sock = bsdf.inputs['Normal']
            if sock.links and sock.links[0].from_node.bl_idname == 'ShaderNodeBump':
                sock = sock.links[0].from_node.inputs['Normal']     # under classic bump layers
            nt.links.new(normal, sock)

    def _image_bump(self, nt, img, color, raw, x):
        """(height socket, amplitude, metres per tile) of an Image node's
        Bump output. In LightWave a tile's size in metres and the picture's
        in pixels make no difference; Blender's Bump works in metres, hence
        the tile size."""
        if raw and not (self.linear_8bit or self.srgb_data):    # loaded as data, LightWave converts it
            g = nt.nodes.new('ShaderNodeGamma')
            g.inputs['Gamma'].default_value = 2.2
            g.location = (x + 200, -250)
            nt.links.new(color, g.inputs['Color'])
            color = g.outputs['Color']
        bw = nt.nodes.new('ShaderNodeRGBToBW')
        bw.location = (x + 350, -250)
        nt.links.new(color, bw.inputs['Color'])
        sq = nt.nodes.new('ShaderNodeMath')
        sq.operation = 'POWER'
        sq.label = 'LW bump height'
        sq.location = (x + 500, -250)
        nt.links.new(bw.outputs['Val'], sq.inputs[0])
        sq.inputs[1].default_value = BUMP_GAMMA
        if img.get('projection', 5) == 5:
            size = self.uv_size(img.get('uv'))
        else:
            size = max(abs(c) for c in img.get('scale', (1.0, 1.0, 1.0)))
        return sq.outputs[0], img.get('amplitude', 1.0), size

    def _tint_shader(self, nt, shader, factor, x, gain=1.0):
        """A shader times a brightness (a number or a socket) times gain."""
        parts = []
        for share in (min(1.0, gain), gain - 1.0):
            if share <= 0.0:
                continue
            f = factor
            if share != 1.0:
                if isinstance(f, float):
                    f *= share
                else:
                    m = nt.nodes.new('ShaderNodeMath')
                    m.operation = 'MULTIPLY'
                    m.location = (x - 180, 250)
                    nt.links.new(f, m.inputs[0])
                    m.inputs[1].default_value = share
                    f = m.outputs[0]
            mix = nt.nodes.new('ShaderNodeMixShader')     # with an empty (black) shader
            mix.label = 'LW Multiply Material'
            mix.location = (x, 200)
            if isinstance(f, float):
                mix.inputs[0].default_value = min(1.0, max(0.0, f))
            else:
                nt.links.new(f, mix.inputs[0])
            nt.links.new(shader, mix.inputs[2])
            parts.append(mix.outputs[0])
        if len(parts) == 1:
            return parts[0]
        add = nt.nodes.new('ShaderNodeAddShader')
        add.location = (x + 180, 200)
        for i, p in enumerate(parts):
            nt.links.new(p, add.inputs[i])
        return add.outputs[0]

    def _combine(self, nt, lw, surf, make, x):
        """Multiply Material and Add Materials, which take whole materials."""
        ins = {i: (s, o) for d, i, s, o in surf.links if d == lw.name}

        def shader(name):
            src = make(ins[name][0], x - 400) if name in ins else None
            return src and src.get('socket_out')

        if lw.server == 'Add Materials':
            parts = [p for p in (shader('A'), shader('B')) if p]
            out = parts[0] if parts else None
            if len(parts) == 2:
                add = nt.nodes.new('ShaderNodeAddShader')
                add.label = lw.name
                add.location = (x, 0)
                nt.links.new(parts[0], add.inputs[0])
                nt.links.new(parts[1], add.inputs[1])
                out = add.outputs[0]
        else:
            out = shader('Material')
            gain = 1.0
            col = lw.values.get('Color')
            col = col if isinstance(col, tuple) else (1.0 if col is None else col,) * 3
            factor = float(0.2126 * col[0] + 0.7152 * col[1] + 0.0722 * col[2])
            tinted = max(col) - min(col) > 1e-3
            if 'Color' in ins:
                name, so = ins['Color']
                src = make(name, x - 400)
                outs = src['outputs'] if src else {}
                factor = outs.get(so) or next(iter(outs.values()), None)
                gain = (src or {}).get('gain', 1.0)
                tinted = factor is not None and factor.type == 'RGBA'
                if tinted:
                    bw = nt.nodes.new('ShaderNodeRGBToBW')
                    bw.location = (x - 180, 250)
                    nt.links.new(factor, bw.inputs['Color'])
                    factor = bw.outputs['Val']
            if tinted:
                self.unsupported.add('coloured Multiply Material (brightness only)')
            if out is not None and factor is not None:
                out = self._tint_shader(nt, out, factor, x, gain)
        return {'node': out and out.node, 'outputs': {'Material': out} if out else {},
                'inputs': {}, 'socket_out': out}

    @staticmethod
    def _projection(img):
        """Projection settings of an Image or NormalMap node for layers.py."""
        return {'node': True, 'projection': _PROJECTIONS.get(img['projection'], layers.FRONT),
                'axis': img['axis'], 'uv': img['uv'], 'center': img['position'],
                'size': tuple(c or 1.0 for c in img['scale']), 'rotation': img['rotation'],
                'repeat': (img['u_repeat'], img['v_repeat']), 'reference': img['reference']}

    def _planar_normal(self, nt, img, color, x):
        """Normal socket of a NormalMap node with planar projection.

        Blender's Normal Map node needs a UV map; here red and green lean the
        normal along the lines of equal v and u on the surface. Measured
        against LightWave 2019 on tilted panels."""
        layer = self._projection(img)
        ls = layers.LayerStack(self, nt, None, None)

        def sides(axis):
            """The picture's axes in object space: texture axes turned back."""
            s, t = {0: ((0, 1, 0), (0, 0, 1)), 1: ((1, 0, 0), (0, 1, 0))}.get(
                axis, ((1, 0, 0), (0, 0, 1)))
            s, t = Vector(s), Vector(t)
            for turn, angle in reversed(ls.rotation_steps(layer)):
                turn = Matrix.Rotation(-angle, 3, turn[0])
                s, t = turn @ s, turn @ t
            return s, t

        def vec(op, a, b=None, scale=None):
            n = nt.nodes.new('ShaderNodeVectorMath')
            n.operation = op
            n.location = (x + 300, -400)
            for key, v in ((0, a), (1, b), ('Scale', scale)):
                if hasattr(v, 'is_output'):
                    nt.links.new(v, n.inputs[key])
                elif v is not None:
                    n.inputs[key].default_value = v
            return n.outputs['Value' if op == 'DOT_PRODUCT' else 'Vector']

        def world(v):
            n = nt.nodes.new('ShaderNodeVectorTransform')
            n.location = (x + 100, -400)
            n.vector_type, n.convert_from, n.convert_to = 'VECTOR', 'OBJECT', 'WORLD'
            if hasattr(v, 'is_output'):
                nt.links.new(v, n.inputs[0])
            else:
                n.inputs[0].default_value = v
            return n.outputs[0]

        k = max(0.0, img['amplitude'])
        sep = nt.nodes.new('ShaderNodeSeparateXYZ')
        sep.location = (x + 300, -150)
        # colour to direction, and the strength: (2r - 1) k, (2g - 1) k, 1 + (2b - 2) k
        nt.links.new(vec('ADD', vec('MULTIPLY', color, (2 * k,) * 3),
                         (-k, -k, 1 - 2 * k)), sep.inputs[0])
        geo = nt.nodes.new('ShaderNodeNewGeometry')
        geo.location = (x + 100, -550)
        own = geo.outputs['Normal']
        if layer['projection'] == layers.CUBIC:
            side, top = ls.cubic_sides(layer)
            (s, t), (sx, tx), (sy, ty) = sides(2), sides(0), sides(1)

            def pick(a, b, where):
                return a if a == b else ls.each_mix(a, b, where)
            s, t = pick(s, sx, side), pick(t, tx, side)
            s, t = pick(s, sy, top), pick(t, ty, top)
        else:
            s, t = sides(img['axis'])
        s, t = world(s), world(t)
        sign = nt.nodes.new('ShaderNodeMath')
        sign.operation = 'SIGN'
        nt.links.new(vec('DOT_PRODUCT', own, vec('CROSS_PRODUCT', s, t)), sign.inputs[0])
        along_u = vec('SCALE', vec('NORMALIZE', vec('CROSS_PRODUCT', t, own)), scale=sep.outputs[0])
        along_v = vec('SCALE', vec('NORMALIZE', vec('CROSS_PRODUCT', own, s)), scale=sep.outputs[1])
        lean = vec('SCALE', vec('ADD', along_u, along_v), scale=sign.outputs[0])
        return vec('NORMALIZE', vec('ADD', lean, vec('SCALE', own, scale=sep.outputs[2])))

    def _over_background(self, nt, surf, img, res, links, color, alpha, see_through, x):
        """Lay an Image node's picture over its background, as LightWave
        does: opacity (the wired one, if any) times the picture's alpha
        mixes them, without limits, by the node's blending mode. Returns the
        (colour, alpha) sockets."""
        wired = {i for _, i, _, _ in links}
        opacity = img.get('opacity', 1.0)
        blend = img.get('blend', 0)
        if 'Blending' in wired:
            # the whole part of the wired value picks the mode; masks (the
            # only thing seen wired here) stay below 1, which is Normal
            src = next(surf.nodes.get(s) for _, i, s, _ in links if i == 'Blending')
            value = _vprm(src.ndta, 'SCLR', 0.0) if src and src.server == 'Scalar' else 0.0
            blend = int(max(0.0, value))
        if not (wired & {'Opacity', 'Bg Color'} or see_through or blend
                or abs(opacity - 1.0) > 1e-4):
            return color, None
        if see_through and img.get('invert_alpha'):
            inv = nt.nodes.new('ShaderNodeMath')
            inv.operation = 'SUBTRACT'
            inv.location = (x + 200, 250)
            inv.inputs[0].default_value = 1.0
            nt.links.new(alpha, inv.inputs[1])
            alpha = inv.outputs[0]
        amount = nt.nodes.new('ShaderNodeMath')
        amount.operation = 'MULTIPLY'
        amount.label = 'LW opacity'
        amount.location = (x + 350, 250)
        amount.inputs[0].default_value = opacity
        if see_through:
            nt.links.new(alpha, amount.inputs[1])
        else:
            amount.inputs[1].default_value = 0.0 if img.get('invert_alpha') else 1.0
        if blend not in _BLENDS:
            self.unsupported.add(f'Image node blending mode {blend} (as normal)')
        mix = nt.nodes.new('ShaderNodeMix')
        mix.data_type = 'RGBA'
        mix.blend_type = _BLENDS.get(blend, 'MIX')
        mix.clamp_factor = mix.clamp_result = False
        mix.label = 'LW background'
        mix.location = (x + 500, 150)
        socks = {s.identifier: s for s in mix.inputs}
        nt.links.new(amount.outputs[0], socks['Factor_Float'])
        bg = img.get('background', (0.0, 0.0, 0.0))
        socks['A_Color'].default_value = (*(bg if isinstance(bg, tuple) else (bg,) * 3), 1.0)
        nt.links.new(color, socks['B_Color'])
        res['inputs']['Opacity'] = (amount.inputs[0], None)
        res['inputs']['Bg Color'] = (socks['A_Color'], None)
        out = next(o for o in mix.outputs if o.identifier == 'Result_Color')
        return out, amount.outputs[0]

    def _texture_node(self, nt, lw, surf, res, x):
        """A procedural texture node: its value, times the opacity, lays the
        foreground over the background colour. Measured in LightWave 2019."""
        s, c = lw.server, _TEXTURES[lw.server]

        def num(key, default):
            return _vprm(lw.ndta, c + key, default)

        def flag(key, default=0):
            return _u4(_find(lw.ndta, c + key) or struct.pack('>I', default))
        projection = flag('MAP') if s == 'Turbulence2D' else 0
        layer = {'node': True, 'type': 'PROC', 'projection': _PROJECTIONS.get(projection, layers.UV),
                 'axis': flag('AXS', 2), 'uv': _s(_find(lw.ndta, 'TUVI') or b'') or None,
                 'center': num('POS', (0.0,) * 3), 'rotation': num('ROT', (0.0,) * 3),
                 'size': tuple(k or 1.0 for k in _rgb(num('SCL', 1.0))), 'repeat': (1.0, 1.0),
                 'reference': _s(_find(lw.ndta, c + 'REF') or b'').replace('(none)', '')}
        ls = layers.LayerStack(self, nt, None, None)
        if s == 'Turbulence2D':
            at = nt.nodes.new('ShaderNodeVectorMath')     # stands in for an image
            at.operation = 'MULTIPLY'
            at.label = lw.name
            at.inputs[1].default_value = (1.0, 1.0, 0.0)
            ls.image_coords(layer, at)
            value = ls.turbulence(at.outputs[0], num('FRQ', 3.0), num('CNT', 0.0),
                                  num('SML', 0.5), flat=True)
        else:
            space = ls.texture_space(layer)
            if s == 'Turbulence':
                value = ls.turbulence(space, num('FRE', 3.0), num('CON', 0.0), num('SML', 0.5))
            elif s == 'Turbulent Noise':
                value = self._turbulent_noise(ls, space, num('OCT', 6.0), num('LAL', 2.0),
                                              num('INC', 0.5), flag('NOS'))
            elif s == 'Honeycomb':
                value = ls.honeycomb(*ls.flat_coords(layer, space), num('LIN', 0.3),
                                     num('FUZ', 0.3))
            else:                       # Crumple, Crackle: like noise, same spread
                mean, spread = (0.46, 0.5) if s == 'Crumple' else (0.29, 0.44)
                noise = ls.signed_noise(space, 0.17, 2.0, 0.5)
                value = ls.clamped(ls.math('ADD', ls.math('MULTIPLY', noise, spread), mean))
                self.unsupported.add(s + ' (approximated with Noise)')
        if layer['projection'] != layers.UV and not layer['reference']:
            self.uses_position = True
        if flag('INV'):
            value = ls.math('SUBTRACT', 1.0, value)
        picture = nt.nodes.new('ShaderNodeRGB')
        picture.label = lw.name
        picture.location = (x, 0)
        picture.outputs[0].default_value = (*_rgb(num('FGC', 0.5)), 1.0)
        img = {'opacity': num('OPC', 1.0), 'blend': flag('MOD'), 'background': num('BGC', 0.0)}
        color, alpha = self._over_background(
            nt, surf, img, res, [l for l in surf.links if l[0] == lw.name],
            picture.outputs[0], value, True, x)
        res['node'] = picture
        res['outputs'] = {'Color': color, 'Alpha': alpha}
        return res

    def _turbulent_noise(self, ls, v, octaves, lacunarity, increment, kind):
        """The sum (not the average) of octaves of absolute noise."""
        gain = {0: 1.05, 2: 0.71, 3: 0.8}.get(kind)
        if gain is None:
            self.unsupported.add('Turbulent Noise of this noise type (as Perlin)')
            gain = 1.05
        total = None
        for i in range(int(max(1, min(10, math.ceil(octaves))))):
            part = gain * lacunarity ** (-increment * i) * min(1.0, octaves - i)
            one = ls.math('MULTIPLY', ls.math('ABSOLUTE', ls.signed_noise(
                v, lacunarity ** -i, 1.0, 0.5), 0.0), part)
            total = one if total is None else ls.math('ADD', total, one)
        return ls.clamped(total)

    def _layer_node(self, nt, lw, surf, res, x, obj_dir):
        """Color Layer and Scalar Layer nodes: a classic texture stack over
        the Color or Scalar input."""
        rgb = lw.server == 'Color Layer'
        name = 'Color' if rgb else 'Scalar'
        tree = _find(lw.ndta, 'CTEX' if rgb else 'STEX') or []
        tree = _find(_find(tree, 'IWAT') or [], 'TBLK') or []
        stack = [l for l in (layers.parse_lwo3_blok(b, name, surf.clips)
                             for k, b in tree if k == 'BLOK') if l]
        ls = layers.LayerStack(self, nt, None, obj_dir)
        base = nt.nodes.new('ShaderNodeMix')                # passes A on
        base.data_type = 'RGBA' if rgb else 'FLOAT'
        base.label = lw.name
        base.location = (x - 400, 0)
        next(i for i in base.inputs if i.identifier == 'Factor_Float').default_value = 0.0
        kind = 'Color' if rgb else 'Float'
        under = next(i for i in base.inputs if i.identifier == 'A_' + kind)
        under.default_value = (0.0, 0.0, 0.0, 1.0) if rgb else 0.0
        out = ls.channel(name, next(o for o in base.outputs if o.identifier == 'Result_' + kind),
                         stack)
        self.uses_position |= ls.used_position
        self.weight_maps |= ls.weight_maps
        res['node'] = base
        res['inputs'] = {name: (under, None)}
        res['outputs'] = {name: out}
        return res

    def _image_texture(self, nt, lw, x, bimg):
        """Image Texture node with the projection of an Image or NormalMap."""
        img = lw.image
        n = nt.nodes.new('ShaderNodeTexImage')
        n.label = lw.name
        n.location = (x, 0)
        if bimg is not None:
            n.image = bimg
        n.interpolation = 'Closest' if not img.get('pixel_blend', True) else 'Linear'
        n.extension = _TILINGS.get(img.get('u_tile', 1), 'REPEAT')
        if img.get('projection', 5) == 5:
            if img.get('uv'):
                uv = nt.nodes.new('ShaderNodeUVMap')
                uv.uv_map = img['uv']
                uv.location = (x - 250, -150)
                vec = uv.outputs['UV']
                rep = (img.get('u_repeat', 1.0), img.get('v_repeat', 1.0))
                if rep != (1.0, 1.0):
                    mp = nt.nodes.new('ShaderNodeMapping')
                    mp.inputs['Scale'].default_value = (rep[0], rep[1], 1.0)
                    mp.location = (x - 180, -150)
                    nt.links.new(vec, mp.inputs['Vector'])
                    vec = mp.outputs['Vector']
                nt.links.new(vec, n.inputs['Vector'])
        else:
            extension = n.extension
            layers.LayerStack(self, nt, None, None).image_coords(self._projection(img), n)
            n.extension = extension
            self.uses_position = True
        return n

    def _make_node(self, nt, lw, x, surf, obj_dir):
        v = lw.values
        res = {'node': None, 'outputs': {}, 'inputs': {}, 'socket_out': None}
        s = lw.server
        if s in ('Principled BSDF', 'Standard', 'Conductor', 'Dielectric',
                 'Octane Metallic Material', 'Octane Universal Material',
                 'Octane Glossy Material', 'Octane Diffuse Material'):
            n = nt.nodes.new('ShaderNodeBsdfPrincipled')
            n.label = lw.name
            n.location = (x, 0)
            res['node'] = n
            res['socket_out'] = n.outputs['BSDF']
            if s == 'Principled BSDF':
                for lwname, (bname, conv) in _PRINCIPLED.items():
                    val = v.get(lwname)
                    if bname not in n.inputs:
                        continue
                    sock = n.inputs[bname]
                    if val is not None:                 # Normal has no value
                        _set_default(sock, val, conv)
                    res['inputs'][lwname] = (sock, conv)
                n['lw_clear_color'] = True
                tr = v.get('Transparency') or 0
                if tr:
                    n.inputs['Transmission Weight'].default_value = tr
                    res['absorption'] = (v.get('Transmittance') or (1.0, 1.0, 1.0),
                                         v.get('Transmittance Distance') or 1.0)
            elif s == 'Standard':
                n['lw_classic_diffuse'] = True
                col = v.get('Color', (0.8, 0.8, 0.8))
                _set_default(n.inputs['Base Color'], col, None)
                diff = v.get('Diffuse', 1.0)
                if isinstance(col, tuple):
                    n.inputs['Base Color'].default_value = (
                        col[0] * diff, col[1] * diff, col[2] * diff, 1.0)
                gl = v.get('Glossiness', 0.4)
                n['lw_gloss'] = float(gl) if isinstance(gl, (int, float)) else 0.4
                n.inputs['Roughness'].default_value = max(0.0, 1.0 - gl)
                n.inputs['Specular IOR Level'].default_value = v.get('Specular', 0.0)
                n.inputs['Metallic'].default_value = v.get('Reflection', 0.0)
                n.inputs['Transmission Weight'].default_value = v.get('Transparency', 0.0)
                n.inputs['IOR'].default_value = v.get('Refraction Index', 1.0) or 1.0
                lumi = v.get('Luminosity', 0.0)
                if lumi:
                    # luminosity glows with the surface colour, not colour * diffuse
                    _set_default(n.inputs['Emission Color'], col, None)
                    n.inputs['Emission Strength'].default_value = lumi
                stack = layers.node_layers(lw.ndta, surf.clips, _find)
                if stack:
                    base = {'Color': col if isinstance(col, tuple) else (0.8, 0.8, 0.8),
                            'Diffuse': diff, 'Specular': v.get('Specular', 0.0),
                            'Glossiness': gl, 'Reflection': v.get('Reflection', 0.0),
                            'Transparency': v.get('Transparency', 0.0),
                            'Luminosity': lumi, 'Bump': 1.0}
                    self._stack(nt, n, base, stack, obj_dir)
                res['inputs'] = {'Color': (n.inputs['Base Color'], None),
                                 'Specular': (n.inputs['Specular IOR Level'], None),
                                 'Glossiness': (n.inputs['Roughness'], 'invert'),
                                 'Reflection': (n.inputs['Metallic'], None),
                                 'Transparency': (n.inputs['Transmission Weight'], None),
                                 'Luminosity': (n.inputs['Emission Strength'], None),
                                 'Normal': (n.inputs['Normal'], None)}
            elif s == 'Conductor':
                _set_default(n.inputs['Base Color'], v.get('Color', (0.9, 0.9, 0.9)), None)
                n.inputs['Metallic'].default_value = 1.0
                n.inputs['Roughness'].default_value = v.get('Roughness', 0.1)
                res['inputs'] = {'Color': (n.inputs['Base Color'], None),
                                 'Roughness': (n.inputs['Roughness'], None),
                                 'Normal': (n.inputs['Normal'], None)}
            elif s == 'Dielectric':
                n.inputs['Transmission Weight'].default_value = 1.0
                n.inputs['Roughness'].default_value = v.get('Roughness', 0.0)
                n.inputs['IOR'].default_value = v.get('Refraction Index', 1.5) or 1.5
                _set_default(n.inputs['Base Color'], v.get('Color', (1.0, 1.0, 1.0)), None)
                res['absorption'] = (v.get('Transmittance') or (1.0, 1.0, 1.0),
                                     v.get('Transmittance Distance') or 1.0)
                res['inputs'] = {'Color': (n.inputs['Base Color'], None),
                                 'Roughness': (n.inputs['Roughness'], None),
                                 'Refraction Index': (n.inputs['IOR'], None),
                                 'Normal': (n.inputs['Normal'], None)}
            else:   # Octane materials: approximate
                n.inputs['Metallic'].default_value = 1.0 if 'Metallic' in s else 0.0
                self.unsupported.add(s + ' (approximated)')
            res['outputs'] = {'Material': n.outputs['BSDF'], 'Color': n.outputs['BSDF']}
            h = v.get('Bump Height', 1.0)
            res['bump_height'] = float(h) if isinstance(h, (int, float)) else 1.0
            return res

        if s == 'NormalMap':
            img = lw.image or {}
            bimg = self.image(img.get('path'), data=True, hint_dir=obj_dir)
            if bimg is None:                    # an empty map would tilt the surface
                return None
            n = self._image_texture(nt, lw, x - 300, bimg)
            color = n.outputs['Color']
            if any(img['flip']):
                sep = nt.nodes.new('ShaderNodeSeparateColor')
                com = nt.nodes.new('ShaderNodeCombineColor')
                sep.location, com.location = (x - 20, -150), (x + 260, -150)
                nt.links.new(color, sep.inputs[0])
                for i, flip in enumerate(img['flip']):
                    c = sep.outputs[i]
                    if flip:
                        inv = nt.nodes.new('ShaderNodeMath')
                        inv.operation = 'SUBTRACT'
                        inv.location = (x + 120, -150 - 60 * i)
                        inv.inputs[0].default_value = 1.0
                        nt.links.new(c, inv.inputs[1])
                        c = inv.outputs[0]
                    nt.links.new(c, com.inputs[i])
                color = com.outputs[0]
            res['is_normal'] = True
            if img['projection'] in (0, 4):
                res['outputs'] = {'Normal': self._planar_normal(nt, img, color, x)}
                return res
            if img['projection'] != 5:
                self.unsupported.add('normal map projection other than UV, planar or cubic')
                return None
            nm = nt.nodes.new('ShaderNodeNormalMap')
            nm.label = lw.name
            nm.location = (x + 420, -150)
            nm.inputs['Strength'].default_value = max(0.0, img['amplitude'])
            if img.get('uv'):
                nm.uv_map = img['uv']
            nt.links.new(color, nm.inputs['Color'])
            res['node'] = nm
            res['outputs'] = {'Normal': nm.outputs['Normal']}
            return res

        if s == 'Occlusion':
            # Measured: 1 - occlusion, times OCCLUSION_OPEN, over an
            # unlimited (mode 0) or a given distance (mode 1)
            ao = nt.nodes.new('ShaderNodeAmbientOcclusion')
            ao.label = lw.name
            ao.location = (x, 300)
            ranged = _u4(_find(lw.ndta, 'OMDE') or b'\0\0\0\0') == 1
            ao.inputs['Distance'].default_value = (
                _vprm(lw.ndta, 'OMAX', 1.0) if ranged else 10000.0)
            res['node'] = ao
            res['gain'] = OCCLUSION_OPEN
            res['outputs'] = {'Out': ao.outputs['AO']}
            return res

        if s == 'Image' and not (lw.image or {}).get('path'):
            # no image assigned: LightWave outputs the background colour
            bg = (lw.image or {}).get('background', (0.0, 0.0, 0.0))
            bg = bg if isinstance(bg, tuple) else (bg, bg, bg)
            rgb = nt.nodes.new('ShaderNodeMix')            # passes A on
            rgb.data_type = 'RGBA'
            rgb.label = lw.name + ' (no image)'
            rgb.location = (x, 0)
            rgb.inputs['Factor'].default_value = 0.0
            back = next(i for i in rgb.inputs if i.identifier == 'A_Color')
            back.default_value = (bg[0], bg[1], bg[2], 1.0)
            out = next(o for o in rgb.outputs if o.identifier == 'Result_Color')
            res['inputs'] = {'Bg Color': (back, None)}
            bw = nt.nodes.new('ShaderNodeRGBToBW')
            bw.location = (x + 200, -80)
            nt.links.new(out, bw.inputs['Color'])
            res['node'] = rgb
            res['outputs'] = {'Color': out, 'Luma': bw.outputs['Val'],
                              'Alpha': bw.outputs['Val'], 'Result': out}
            return res

        if s == 'Image':
            img = lw.image or {}

            def is_data(name, seen=()):
                """Is the image used for data (Luma/Alpha into roughness etc.),
                also as the background of one that is?"""
                return any(src == name and (
                    so in ('Luma', 'Alpha')
                    or dsti in ('Roughness', 'Metallic', 'Normal', 'Specular')
                    or (dsti == 'Bg Color' and dst not in seen and is_data(dst, (*seen, name))))
                    for dst, dsti, src, so in surf.links)
            data_hint = is_data(lw.name)
            bimg = self.image(img.get('path'), data=data_hint, hint_dir=obj_dir)
            n = self._image_texture(nt, lw, x, bimg)
            color = n.outputs['Color']
            if img.get('invert'):
                inv = nt.nodes.new('ShaderNodeInvert')
                inv.location = (x + 200, 80)
                nt.links.new(color, inv.inputs['Color'])
                color = inv.outputs['Color']
            picture = color
            # an alpha channel, or nothing around the picture, shows the background
            see_through = bimg is not None and (
                n.extension == 'CLIP' or bimg.depth in (32, 64, 128))
            color, alpha = self._over_background(
                nt, surf, img, res, [l for l in surf.links if l[0] == lw.name],
                color, n.outputs['Alpha'], see_through, x)
            bw = nt.nodes.new('ShaderNodeRGBToBW')
            bw.location = (x + 200, -80)
            nt.links.new(color, bw.inputs['Color'])
            res['node'] = n
            res['outputs'] = {'Color': color, 'Luma': bw.outputs['Val'],
                              'Alpha': alpha or n.outputs['Alpha'], 'Result': color}
            # bump wired into the node adds to its own
            outs = [(s2, o2) for d2, i2, s2, o2 in surf.links
                    if s2 == lw.name and o2 == 'Bump']
            if outs and bimg is not None:
                res['bumps'] = [self._image_bump(nt, img, picture, data_hint, x)]
            return res

        if s in _TEXTURES:
            return self._texture_node(nt, lw, surf, res, x)

        if s in ('Color Layer', 'Scalar Layer'):
            return self._layer_node(nt, lw, surf, res, x, obj_dir)

        if s == 'Bump Layer':
            tree = _find(_find(_find(lw.ndta, 'BTEX') or [], 'IWAT') or [], 'TBLK') or []
            stack = [layers.parse_lwo3_blok(b, 'Bump', surf.clips) for k, b in tree if k == 'BLOK']
            ls = layers.LayerStack(self, nt, None, obj_dir)
            total = None
            for l in stack:
                if not (l and l['enabled']) or l['type'] == 'IMAP' and not l['image']:
                    continue
                height = ls.noise(l) if l['type'] == 'PROC' and l['blend'] in (0, 7) else None
                if height is None:
                    self.unsupported.add('Bump Layer of other than procedural textures')
                    continue
                # as steep at any texture size
                h = ls.math('MULTIPLY', height, l['opacity'] * (l['value'] or (0.8,))[0]
                            * sum(l['size']) / 3)
                total = h if total is None else ls.math('ADD', total, h)
            self.uses_position |= ls.used_position
            # an empty stack is no bump
            res['bumps'] = [] if total is None else [(total, 1.0, BUMP_LAYER)]
            return res

        if s in ('Scalar', 'Color'):
            n = nt.nodes.new('ShaderNodeValue' if s == 'Scalar' else 'ShaderNodeRGB')
            n.label = lw.name
            n.location = (x, 0)
            if s == 'Scalar':
                n.outputs[0].default_value = _vprm(lw.ndta, 'SCLR', 0.0)
            else:
                n.outputs[0].default_value = (*_rgb(_vprm(lw.ndta, 'COLR', 0.0)), 1.0)
            res['node'] = n
            res['outputs'] = {s: n.outputs[0]}
            return res

        if s in ('Add', 'Vec Add', 'Vec Add 4'):
            names = ('Vec 1', 'Vec 2', 'Vec 3', 'Vec 4') if s == 'Vec Add 4' else ('A', 'B')
            total = None
            for k, name in enumerate(names):
                if total is None or k > 1:
                    n = nt.nodes.new('ShaderNodeVectorMath')
                    n.operation = 'ADD'
                    n.label = lw.name
                    n.location = (x + 60 * k, 0)
                    if total is not None:
                        nt.links.new(total, n.inputs[0])
                    total = n.outputs[0]
                sock = n.inputs[min(k, 1)]
                sock.default_value = _rgb(_vprm(lw.ndta, {'A': 'VADA', 'B': 'VADB'}.get(name, ''),
                                                0.0))
                res['inputs'][name] = (sock, None)
            res['node'] = n
            res['outputs'] = {'Result': total}
            res['bumps'] = []                   # bumps wired in add up, too
            res['bump_out'] = 'Result'
            return res

        if s == 'Clamp':
            n = nt.nodes.new('ShaderNodeClamp')
            n.label = lw.name
            n.location = (x, 0)
            n.inputs['Min'].default_value = _vprm(lw.ndta, 'CLPL', 0.0)
            n.inputs['Max'].default_value = _vprm(lw.ndta, 'CLPH', 1.0)
            res['node'] = n
            res['inputs'] = {'In': (n.inputs['Value'], None)}
            res['outputs'] = {'Out': n.outputs[0]}
            return res

        if s == 'Fresnel':
            n = nt.nodes.new('ShaderNodeFresnel')
            n.label = lw.name
            n.location = (x, 0)
            n.inputs['IOR'].default_value = _vprm(lw.ndta, 'FIOR', 1.5)
            inv = nt.nodes.new('ShaderNodeMath')
            inv.operation = 'SUBTRACT'
            inv.location = (x + 200, -100)
            inv.inputs[0].default_value = 1.0
            nt.links.new(n.outputs[0], inv.inputs[1])
            res['node'] = n
            res['inputs'] = {'Refraction Index': (n.inputs['IOR'], None),
                             'Normal': (n.inputs['Normal'], 'plain')}
            res['outputs'] = {'Result': n.outputs[0], 'Inverse': inv.outputs[0]}
            return res

        if s == 'Input' and any(l[2] == lw.name and l[3] in _INPUTS for l in surf.links):
            for name in {l[3] for l in surf.links if l[2] == lw.name and l[3] in _INPUTS}:
                kind, out_name = _INPUTS[name]
                n = nt.nodes.new(kind)
                n.label = 'LW ' + name
                n.location = (x, 0)
                if name == 'Normal dU':
                    # lies along the surface: as a normal it is always seen
                    # edge on (measured with Fresnel, its only use)
                    n.operation = 'CROSS_PRODUCT'
                    geo = nt.nodes.new('ShaderNodeNewGeometry')
                    geo.location = (x - 200, 0)
                    nt.links.new(geo.outputs['Incoming'], n.inputs[0])
                    n.inputs[1].default_value = (0.0, 0.0, 1.0)
                res['outputs'][name] = n.outputs[out_name]
            res['node'] = n
            res['only_named'] = True
            return res

        if s == 'Vec Mul':
            n = nt.nodes.new('ShaderNodeVectorMath')
            n.operation = 'MULTIPLY'
            n.label = lw.name
            n.location = (x, 0)
            for i, (name, key) in enumerate((('A', 'VMLA'), ('B', 'VMLB'))):
                n.inputs[i].default_value = _vprm(lw.ndta, key, (0.0, 0.0, 0.0))
                res['inputs'][name] = (n.inputs[i], None)
            res['node'] = n
            res['outputs'] = {'Result': n.outputs[0]}
            return res

        if s == 'Incidence':
            # LightWave: angle between view and normal, 1.0 facing the
            # camera, 0.0 at a glancing angle (linear in angle over 90 deg)
            geo = nt.nodes.new('ShaderNodeNewGeometry')
            geo.location = (x - 400, 0)
            dot = nt.nodes.new('ShaderNodeVectorMath')
            dot.operation = 'DOT_PRODUCT'
            dot.location = (x - 200, 0)
            nt.links.new(geo.outputs['Normal'], dot.inputs[0])
            nt.links.new(geo.outputs['Incoming'], dot.inputs[1])
            ab = nt.nodes.new('ShaderNodeMath')
            ab.operation = 'ABSOLUTE'
            ab.location = (x - 50, 0)
            nt.links.new(dot.outputs['Value'], ab.inputs[0])
            ac = nt.nodes.new('ShaderNodeMath')
            ac.operation = 'ARCCOSINE'
            ac.location = (x + 100, 0)
            nt.links.new(ab.outputs[0], ac.inputs[0])
            res_n = nt.nodes.new('ShaderNodeMath')
            res_n.operation = 'MULTIPLY_ADD'
            res_n.location = (x + 250, 0)
            nt.links.new(ac.outputs[0], res_n.inputs[0])
            res_n.inputs[1].default_value = -2.0 / math.pi
            res_n.inputs[2].default_value = 1.0
            res['node'] = res_n
            out_sock = res_n.outputs[0]
            res['outputs'] = {'Result': out_sock, 'Alpha': out_sock, 'Color': out_sock}
            return res

        if s == 'Gradient':
            ramp = nt.nodes.new('ShaderNodeValToRGB')
            ramp.location = (x, 0)
            keys = sorted((lw.gradient or {}).get('keys', []), key=lambda k: k['pos'])
            if keys:
                cr = ramp.color_ramp
                while len(cr.elements) > 1:
                    cr.elements.remove(cr.elements[-1])
                for i, k in enumerate(keys):
                    el = cr.elements[0] if i == 0 else cr.elements.new(
                        min(1.0, max(0.0, k['pos'])))
                    el.position = min(1.0, max(0.0, k['pos']))
                    c = k['color'] if isinstance(k['color'], tuple) else (k['color'],) * 3
                    el.color = (c[0], c[1], c[2], max(0.0, min(1.0, k['alpha'])))
            # LightWave layers each key's colour over the gradient background
            # by the key's alpha, so the Color output is alpha-blended.
            bgc = (lw.gradient or {}).get('background', (0.0, 0.0, 0.0))
            bgc = bgc if isinstance(bgc, tuple) else (bgc,) * 3
            mix = nt.nodes.new('ShaderNodeMix')
            mix.data_type = 'RGBA'
            mix.location = (x + 250, 0)
            mix.inputs['A'].default_value = (bgc[0], bgc[1], bgc[2], 1.0)
            nt.links.new(ramp.outputs['Alpha'], mix.inputs['Factor'])
            nt.links.new(ramp.outputs['Color'], mix.inputs['B'])
            res['node'] = ramp
            res['inputs'] = {'Input': (ramp.inputs['Fac'], None)}
            res['outputs'] = {'Color': mix.outputs['Result'],
                              'Alpha': ramp.outputs['Alpha'],
                              'Result': mix.outputs['Result']}
            return res

        if s == 'Vertex Color':
            ca = nt.nodes.new('ShaderNodeVertexColor')
            ca.location = (x, 0)
            res['node'] = ca
            res['outputs'] = {'Color': ca.outputs['Color'], 'Alpha': ca.outputs['Alpha']}
            return res

        if s in ('Input', 'Surface'):
            return None
        self.unsupported.add(s)
        return None

    def _connect(self, nt, src, src_out, dst, lw_dst, dst_in, y):
        if src is None or dst is None:
            return
        if dst_in == 'Bump':
            if dst.get('bump_height') is not None and dst.get('node') is not None:
                self._add_bump(dst['node'], src, src_out, dst['bump_height'])
            elif dst.get('bumps') and src_out == 'Bump':
                dst['bumps'] += src.get('bumps') or []
            return
        target = dst['inputs'].get(dst_in)
        if dst.get('bump_out') and src_out == src.get('bump_out', 'Bump') and src.get('bumps'):
            dst['bumps'] += src['bumps']
            return
        if target is not None and target[0].name == 'Normal' and target[1] != 'plain':
            self._set_normal(nt, dst['node'], src, src_out)
            return
        if src.get('is_normal') and target is not None and target[1] != 'plain':
            return                              # a direction is no colour or value
        o = src['outputs'].get(src_out)
        if o is None and not src.get('only_named'):
            o = next(iter(src['outputs'].values()), None)
        if o is None or target is None:
            return
        sock, conv = target
        if conv in ('invert',):
            inv = nt.nodes.new('ShaderNodeMath')
            inv.operation = 'SUBTRACT'
            inv.inputs[0].default_value = 1.0
            nt.links.new(o, inv.inputs[1])
            o = inv.outputs[0]
        nt.links.new(o, sock)

    # -- classic surfaces
    def _build_legacy(self, nt, out, surf, obj_dir):
        n = nt.nodes.new('ShaderNodeBsdfPrincipled')
        n['lw_classic_diffuse'] = True
        n.location = (200, 0)
        L = surf.legacy
        col = L.get('COLR', (0.8, 0.8, 0.8))
        diff = L.get('DIFF', 1.0)
        n.inputs['Base Color'].default_value = (col[0] * diff, col[1] * diff, col[2] * diff, 1)
        n.inputs['Specular IOR Level'].default_value = min(1.0, L.get('SPEC', 0.0))
        n['lw_gloss'] = float(L.get('GLOS', 0.4))
        n.inputs['Roughness'].default_value = 1.0 - L.get('GLOS', 0.4)
        n.inputs['Metallic'].default_value = L.get('REFL', 0.0)
        if L.get('TRAN'):
            n.inputs['Transmission Weight'].default_value = L['TRAN']
            n.inputs['IOR'].default_value = L.get('RIND', 1.0)
        if L.get('LUMI'):
            # luminosity glows with the surface colour, not colour * diffuse
            n.inputs['Emission Color'].default_value = (col[0], col[1], col[2], 1)
            n.inputs['Emission Strength'].default_value = L['LUMI']
        nt.links.new(n.outputs[0], out.inputs['Surface'])
        stack = {}
        for blk in surf.blocks:
            if isinstance(blk, dict):
                stack.setdefault(blk['channel'], []).append(blk)
            else:
                self.unsupported.add('classic texture layers (LWO3 classic)')
        if stack:
            base = {'Color': tuple(col), 'Diffuse': diff,
                    'Specular': min(1.0, L.get('SPEC', 0.0)),
                    'Glossiness': L.get('GLOS', 0.4), 'Reflection': L.get('REFL', 0.0),
                    'Transparency': L.get('TRAN', 0.0), 'Luminosity': L.get('LUMI', 0.0),
                    'Bump': L.get('BUMP', 1.0)}
            self._stack(nt, n, base, stack, obj_dir)

    def _stack(self, nt, bsdf, base, stack, obj_dir):
        ls = layers.LayerStack(self, nt, bsdf, obj_dir)
        ls.build(base, stack)
        if ls.used_position:
            self.uses_position = True
        self.weight_maps |= ls.weight_maps


def classic_highlight(gloss):
    """(GGX alpha, colour scale) of a Glossy BSDF matching LightWave's
    classic/Standard highlight at this glossiness.

    Measured on LightWave 2018+ renders (dev/make_std_test.py): the
    highlight falls off like cos(theta)^n of the half-angle, with n = 20 at
    10% glossiness and ~580 at 40%, and peaks at 1.8 and ~24 x specular x
    light. The GGX lobe gets the same half-width and the same peak (a GGX
    peak is colour / (4 pi alpha^2))."""
    # measured between 10% and 40%; below 10% the fit is not extrapolated
    g = min(1.0, max(0.1, float(gloss)))
    n = 2.0 ** (16.2 * g + 2.7)
    th = math.acos(0.5 ** (1.0 / n))                 # half-maximum angle
    c4 = math.cos(th) ** 4
    a2 = math.tan(th) ** 2 / max(1e-9, math.sqrt(2.0 / c4) - 1.0)
    peak = 1.79 * math.exp(8.63 * (g - 0.1))
    # measured in an old scene, whose lights LightWave makes pi times stronger
    return math.sqrt(a2), 4.0 * a2 * peak


def _copy_input(nt, source, target):
    """Give a socket the link or the value of another."""
    if source.links:
        nt.links.new(source.links[0].from_socket, target)
    else:
        target.default_value = source.default_value


def _fade(nt, clear, strength):
    """Scale a strength by what transparency leaves of the surface."""
    left = nt.nodes.new('ShaderNodeMath')
    left.operation = 'SUBTRACT'
    left.inputs[0].default_value = 1.0
    _copy_input(nt, clear, left.inputs[1])
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    mul.label = 'LW: less when transparent'
    _copy_input(nt, strength, mul.inputs[0])
    nt.links.new(left.outputs[0], mul.inputs[1])
    nt.links.new(mul.outputs[0], strength)


def _rgb(v):
    """A parameter as three numbers."""
    return tuple(v[:3]) if isinstance(v, tuple) else (v, v, v)


def _set_default(sock, val, conv):
    """Set a Blender socket default from a LightWave value."""
    try:
        dv = sock.default_value
        is_vec = hasattr(dv, '__len__')
        if conv == 'tint':
            # LightWave tints are percentages; Blender 4+ tints are colours
            # where white means "untinted"
            if is_vec:
                sock.default_value = (1.0, 1.0, 1.0, 1.0)[:len(dv)]
            return
        if isinstance(val, (tuple, list)):
            if is_vec:
                vals = list(val[:3]) + [1.0] * (len(dv) - 3)
                sock.default_value = vals[:len(dv)]
            else:
                sock.default_value = sum(val[:3]) / 3.0
        else:
            if conv == 'invert':
                val = 1.0 - val
            if is_vec:
                sock.default_value = ([val] * 3 + [1.0])[:len(dv)]
            else:
                sock.default_value = val
    except (TypeError, ValueError, AttributeError):
        pass
