"""LightWave texture layers (the classic texture stack) -> Blender nodes.

The same stack appears in two places:

* LWO2 classic surfaces: BLOK chunks on the surface, one channel each.
* LWO3 Standard nodes: each channel of the node (Color, Diffuse, Bump...)
  can carry a TXTR list of the same BLOKs. LightWave 2018+ stores old
  classic surfaces this way when it upgrades a scene.

Layers are evaluated bottom to top (LightWave sorts them by their ordinal
string; the highest ordinal is on top). Supported layers:

* Image maps with UV, planar, cylindrical, spherical or cubic projection,
  using LightWave's texture centre / size / rotation in object coordinates.
  materials.py uses the same projections for Image and NormalMap nodes.
* Turbulence and Fractal Noise as Blender noise with LightWave's octaves,
  contrast and range, and Honeycomb; other noise-like procedurals as noise.
* Gradients driven by a weight map, slope or incidence angle (the weight
  map ones are how artists paint where grime may go), through a colour
  ramp over the gradient's range. Other gradient inputs are skipped.
* Blending: normal, additive, subtractive, multiply, difference, and alpha
  (a layer that masks the one below it).

Texture coordinates come from the mesh attribute ``lw_position``: each
point's original LightWave object-space position (Blender axis order), so
textures stay put whatever the item's pivot.
"""
import math
import struct

POSITION_ATTR = 'lw_position'
WEIGHT_ATTR = 'lw_wmap:'          # + weight map name

# LWO2 channel id -> channel name used everywhere here
CHANNELS = {'COLR': 'Color', 'DIFF': 'Diffuse', 'SPEC': 'Specular',
            'GLOS': 'Glossiness', 'REFL': 'Reflection', 'TRAN': 'Transparency',
            'LUMI': 'Luminosity', 'BUMP': 'Bump', 'TRNL': 'Translucency'}
_SCALAR = ('Diffuse', 'Specular', 'Glossiness', 'Reflection', 'Transparency',
           'Luminosity', 'Translucency')

PLANAR, CYLINDRICAL, SPHERICAL, CUBIC, FRONT, UV = 0, 1, 2, 3, 4, 5


def new_layer(kind, channel):
    return {'type': kind, 'channel': channel, 'ordinal': b'', 'enabled': True,
            'opacity': 1.0, 'blend': 0, 'negative': False,
            'projection': UV, 'axis': 0, 'image': None, 'uv': None,
            'wrap': (1, 1), 'repeat': (1.0, 1.0), 'center': (0.0, 0.0, 0.0), 'size': (1.0, 1.0, 1.0),
            'rotation': (0.0, 0.0, 0.0), 'func': None, 'func_data': b'',
            'value': None, 'amplitude': 1.0,
            'grad_input': None, 'grad_item': None, 'grad_range': (0.0, 1.0),
            'grad_keys': [], 'grad_interp': []}


def _ord(data):
    return data.split(b'\0', 1)[0]


def _vx(data, i=0):
    if data[i] == 0xFF:
        return struct.unpack('>I', data[i:i + 4])[0] & 0xFFFFFF
    return struct.unpack('>H', data[i:i + 2])[0]


def _floats(data, n):
    n = min(n, len(data) // 4)
    return struct.unpack('>' + 'f' * n, data[:4 * n])


def _s0(data):
    return data.split(b'\0', 1)[0].decode('latin-1')


def _func(layer, data):
    name = data.split(b'\0', 1)[0]
    layer['func'] = name.decode('latin-1')
    n = len(name) + 1
    layer['func_data'] = data[n + (n & 1):]


def _apply_field(layer, cid, v, clips):
    """One BLOK field (bytes payload), shared by LWO2 and LWO3."""
    if cid == 'PROJ':
        layer['projection'] = struct.unpack('>H', v[:2])[0]
    elif cid == 'AXIS':
        layer['axis'] = struct.unpack('>H', v[:2])[0]
    elif cid == 'IMAG':
        layer['image'] = clips.get(_vx(v)) if clips else None
    elif cid == 'VMAP':
        layer['uv'] = _s0(v)
    elif cid == 'WRAP':
        layer['wrap'] = struct.unpack('>HH', v[:4])
    elif cid == 'WRPW':                 # spherical/cylindrical repeats
        layer['repeat'] = (_floats(v, 1)[0], layer['repeat'][1])
    elif cid == 'WRPH':
        layer['repeat'] = (layer['repeat'][0], _floats(v, 1)[0])
    elif cid == 'VALU':
        layer['value'] = _floats(v, 3)
    elif cid == 'FUNC':
        _func(layer, v)
    elif cid == 'TAMP':
        layer['amplitude'] = _floats(v, 1)[0]
    elif cid == 'PNAM':
        layer['grad_input'] = _s0(v)
    elif cid == 'INAM':
        layer['grad_item'] = _s0(v)
    elif cid == 'GRST':
        layer['grad_range'] = (_floats(v, 1)[0], layer['grad_range'][1])
    elif cid == 'GREN':
        layer['grad_range'] = (layer['grad_range'][0], _floats(v, 1)[0])
    elif cid == 'FKEY':
        n = len(v) // 20
        layer['grad_keys'] = [struct.unpack('>5f', v[20 * k:20 * k + 20]) for k in range(n)]
    elif cid == 'IKEY':
        layer['grad_interp'] = list(struct.unpack('>' + 'H' * (len(v) // 2), v[:len(v) // 2 * 2]))


def _apply_header(layer, cid, v):
    if cid == 'CHAN' and layer['channel'] is None:
        layer['channel'] = CHANNELS.get(v[:4].decode('latin-1'))
    elif cid == 'ENAB':
        layer['enabled'] = struct.unpack('>H', v[:2])[0] != 0
    elif cid == 'OPAC':
        layer['blend'] = struct.unpack('>H', v[:2])[0]
        layer['opacity'] = _floats(v[2:], 1)[0]
    elif cid == 'NEGA':
        layer['negative'] = struct.unpack('>H', v[:2])[0] != 0


def _apply_tmap(layer, cid, v):
    if cid == 'CNTR':
        layer['center'] = _floats(v, 3)
    elif cid == 'SIZE':
        layer['size'] = tuple(s if abs(s) > 1e-9 else 1.0 for s in _floats(v, 3))
    elif cid == 'ROTA':
        layer['rotation'] = _floats(v, 3)
    elif cid == 'OREF':
        name = _s0(v + b'\0')
        layer['other_reference'] = name not in ('', '(none)')


# ------------------------------------------------------------------ LWO2

def _sub2(b, s, e):
    out = []
    i = s
    while i + 6 <= e:
        cid = b[i:i + 4].decode('latin-1')
        sz = struct.unpack('>H', b[i + 4:i + 6])[0]
        out.append((cid, b[i + 6:i + 6 + sz]))
        i += 6 + sz + (sz & 1)
    return out


def parse_lwo2(d, clips):
    """An LWO2 surface BLOK (payload bytes) -> layer dict."""
    subs = _sub2(d, 0, len(d))
    if not subs:
        return None
    kind, hdr = subs[0]
    layer = new_layer(kind, None)
    ordinal = hdr.split(b'\0', 1)[0]
    layer['ordinal'] = ordinal
    n = len(ordinal) + 1
    for cid, v in _sub2(hdr, n + (n & 1), len(hdr)):
        _apply_header(layer, cid, v)
    for cid, v in subs[1:]:
        if cid == 'TMAP':
            for tid, tv in _sub2(v, 0, len(v)):
                _apply_tmap(layer, tid, tv)
        else:
            _apply_field(layer, cid, v, clips)
    if layer['channel'] is None:
        layer['channel'] = 'Color'
    return layer


# ------------------------------------------------------------------ LWO3

def _raw(v):
    """LWO3 nested FORMs keep their payload in a chunk named four spaces."""
    if isinstance(v, list):
        for k, x in v:
            if k == '    ':
                return x
        return b''
    return v


def parse_lwo3_blok(tree, channel, clips):
    """An LWO3 BLOK (parsed IFF tree) from a node channel -> layer dict."""
    if not tree:
        return None
    kind, hdr = tree[0]
    layer = new_layer(kind, channel)
    if isinstance(hdr, list):
        for cid, v in hdr:
            if cid == '    ':
                layer['ordinal'] = _ord(v)
            else:
                _apply_header(layer, cid, _raw(v))
    for cid, v in tree[1:]:
        if cid == 'TMAP' and isinstance(v, list):
            for tid, tv in v:
                _apply_tmap(layer, tid, _raw(tv))
        else:
            _apply_field(layer, cid, _raw(v), clips)
    return layer


def node_layers(ndta, clips, find):
    """Texture layers on the channels of a Standard node: {channel: [layer]}."""
    out = {}
    attr = find(ndta, 'SATR') or find(ndta, 'ATTR')
    meta = find(attr, 'META') if attr else None
    adat = find(meta, 'ADAT') if meta else None
    for k, entr in adat or []:
        if k != 'ENTR':
            continue
        name = _s0(find(entr, 'NAME') or b'')
        valu = find(entr, 'VALU')
        txtr = find(valu, 'TXTR') if isinstance(valu, list) else None
        for bk, blok in txtr or []:
            if bk != 'BLOK':
                continue
            layer = parse_lwo3_blok(blok, name, clips)
            if layer:
                out.setdefault(name, []).append(layer)
    return out


# ------------------------------------------------------------------ build

def _is_sock(v):
    return hasattr(v, 'is_output')


def _sock(socks, identifier):
    for s in socks:
        if s.identifier == identifier:
            return s
    raise KeyError(identifier)


class LayerStack:
    """Builds one material's texture stack onto a Principled BSDF."""

    def __init__(self, builder, nt, bsdf, obj_dir):
        self.b = builder
        self.nt = nt
        self.bsdf = bsdf
        self.obj_dir = obj_dir
        self.y = 400
        self.used_position = False
        self.weight_maps = set()
        self._pos = None

    # -- helpers -------------------------------------------------------
    def node(self, kind, x=-700):
        n = self.nt.nodes.new(kind)
        n.location = (x, self.y)
        self.y -= 180
        return n

    def link(self, a, b):
        self.nt.links.new(a, b)

    def mix(self, a, bval, fac, blend='MIX', rgb=True):
        m = self.node('ShaderNodeMix', -250)
        m.data_type = 'RGBA' if rgb else 'FLOAT'
        if rgb:
            m.blend_type = blend
        m.clamp_factor = False              # opacity may pass 100%
        kind = 'Color' if rgb else 'Float'
        self._set(_sock(m.inputs, 'Factor_Float'), fac)
        self._set(_sock(m.inputs, 'A_' + kind), a, rgb)
        self._set(_sock(m.inputs, 'B_' + kind), bval, rgb)
        return _sock(m.outputs, 'Result_' + kind)

    def math(self, op, a, bval):
        m = self.node('ShaderNodeMath', -250)
        m.operation = op
        self._set(m.inputs[0], a)
        self._set(m.inputs[1], bval)
        return m.outputs[0]

    def _set(self, sock, val, rgb=False):
        if hasattr(val, 'is_output'):
            self.link(val, sock)
            return
        if rgb or (hasattr(sock.default_value, '__len__') and len(sock.default_value) == 4):
            v = val if isinstance(val, (tuple, list)) else (val, val, val)
            sock.default_value = (v[0], v[1], v[2], 1.0)
        else:
            sock.default_value = val

    def position(self):
        """LightWave object-space position (Blender axis order)."""
        if self._pos is None:
            a = self.node('ShaderNodeAttribute', -1500)
            a.attribute_type = 'GEOMETRY'
            a.attribute_name = POSITION_ATTR
            self._pos = a.outputs['Vector']
            self.used_position = True
        return self._pos

    @staticmethod
    def rotation_steps(layer):
        """Turns from object to texture space, in order (Blender axes).
        Measured in LightWave 2019: node pictures turn the opposite way from
        classic layers with the same angles."""
        h, p, bank = layer['rotation']
        if layer.get('node'):
            return ('X_AXIS', -p), ('Z_AXIS', h), ('Y_AXIS', -bank)
        return ('Y_AXIS', bank), ('Z_AXIS', -h), ('X_AXIS', p)

    def turned(self, layer, v):
        """A direction or centred position turned into texture space."""
        for axis, ang in self.rotation_steps(layer):
            if abs(ang) > 1e-7:
                r = self.node('ShaderNodeVectorRotate', -1150)
                r.rotation_type = axis
                r.inputs['Angle'].default_value = ang
                self.link(v, r.inputs['Vector'])
                v = r.outputs['Vector']
        return v

    def cubic_coords(self, layer, ts, tex):
        """Cubic projection: each side takes the planar projection along the
        axis it faces most. (Blender's box mapping turns or mirrors some.)"""
        side, top = self.cubic_sides(layer)
        p = self.node('ShaderNodeSeparateXYZ', -850)
        self.link(ts, p.inputs[0])
        lx, ly, lz = p.outputs['X'], p.outputs['Z'], p.outputs['Y']
        comb = self.node('ShaderNodeCombineXYZ', -700)
        self.link(self.math('ADD', self.mix(lx, lz, side, rgb=False), 0.5), comb.inputs['X'])
        self.link(self.math('ADD', self.mix(ly, lz, top, rgb=False), 0.5), comb.inputs['Y'])
        self.link(comb.outputs[0], tex.inputs['Vector'])

    def cubic_sides(self, layer):
        """Masks of the surfaces that face sideways (x) and up or down (y)."""
        geo = self.node('ShaderNodeNewGeometry', -1500)
        tr = self.node('ShaderNodeVectorTransform', -1350)
        tr.vector_type, tr.convert_from, tr.convert_to = 'NORMAL', 'WORLD', 'OBJECT'
        self.link(geo.outputs['True Normal'], tr.inputs[0])
        size = self.node('ShaderNodeVectorMath', -1000)
        size.operation = 'ABSOLUTE'
        self.link(self.turned(layer, tr.outputs[0]), size.inputs[0])
        n = self.node('ShaderNodeSeparateXYZ', -950)
        self.link(size.outputs[0], n.inputs[0])
        nx, ny, nz = n.outputs['X'], n.outputs['Z'], n.outputs['Y']      # LightWave axes
        return (self.math('GREATER_THAN', nx, self.math('MAXIMUM', ny, nz)),
                self.math('GREATER_THAN', ny, self.math('MAXIMUM', nx, nz)))

    def each_mix(self, a, b, where):
        """Vector a, or b where the mask is 1."""
        m = self.node('ShaderNodeMix', -250)
        m.data_type = 'VECTOR'
        self._set(_sock(m.inputs, 'Factor_Float'), where)
        for key, v in (('A_Vector', a), ('B_Vector', b)):
            self._set(_sock(m.inputs, key), v)
        return _sock(m.outputs, 'Result_Vector')

    def texture_space(self, layer):
        """Position in the layer's texture space: centred, unrotated and
        divided by the texture size (Blender axis order)."""
        cx, cy, cz = layer['center']
        sx, sy, sz = layer['size']
        v = self.position()
        ref = layer.get('reference')
        sub = self.node('ShaderNodeVectorMath', -1300)
        sub.operation = 'SUBTRACT'
        self.link(v, sub.inputs[0])
        sub.inputs[1].default_value = (cx, cz, cy)
        if ref:
            sub.label = 'LW reference object'
            sub['lw_reference'] = ref
        v = self.turned(layer, sub.outputs[0])
        if layer['projection'] == SPHERICAL:     # size makes no difference to it
            return v
        div = self.node('ShaderNodeVectorMath', -1000)
        div.operation = 'DIVIDE'
        self.link(v, div.inputs[0])
        div.inputs[1].default_value = (sx, sz, sy)
        v = div.outputs[0]
        if ref:
            turn = self.node('ShaderNodeMapping', -950)
            turn.label = 'LW reference object'
            turn['lw_reference'] = ref
            self.link(v, turn.inputs['Vector'])
            grow = self.node('ShaderNodeVectorMath', -950)
            grow.operation = 'MULTIPLY'
            grow.label = 'LW reference object'
            grow['lw_reference'] = ref
            grow.inputs[1].default_value = (1.0, 1.0, 1.0)
            self.link(turn.outputs[0], grow.inputs[0])
            v = grow.outputs[0]
        return v

    def image_coords(self, layer, tex):
        proj = layer['projection']
        if proj == UV:
            if layer['uv']:
                uv = self.node('ShaderNodeUVMap', -900)
                uv.uv_map = layer['uv']
                self.link(uv.outputs['UV'], tex.inputs['Vector'])
            return
        ts = self.texture_space(layer)
        if proj == PLANAR:
            s, t = self.flat_coords(layer, ts)
            comb = self.node('ShaderNodeCombineXYZ', -700)
            self.link(self.math('ADD', s, 0.5), comb.inputs['X'])
            self.link(self.math('ADD', t, 0.5), comb.inputs['Y'])
            self.link(comb.outputs[0], tex.inputs['Vector'])
            return
        if proj in (SPHERICAL, CYLINDRICAL):
            self.wrapped_coords(layer, ts, tex, proj)
            return
        if proj != CUBIC:
            self.b.unsupported.add('front image projection (shown as cubic)')
        self.cubic_coords(layer, ts, tex)

    def flat_coords(self, layer, ts):
        """Right and up of a planar projection, 0 at its centre."""
        sep = self.node('ShaderNodeSeparateXYZ', -850)
        self.link(ts, sep.inputs[0])
        lx, ly, lz = sep.outputs['X'], sep.outputs['Z'], sep.outputs['Y']
        # along y the picture's top is at +z
        return {0: (lz, ly), 1: (lx, lz)}.get(layer['axis'], (lx, ly))

    def wrapped_coords(self, layer, ts, tex, proj):
        """Spherical and cylindrical projections, as in the LightWave SDK:
        longitude around the axis is u; latitude (spherical) or the
        position along the axis (cylindrical) is v."""
        sep = self.node('ShaderNodeSeparateXYZ', -950)
        self.link(ts, sep.inputs[0])
        lx, ly, lz = sep.outputs['X'], sep.outputs['Z'], sep.outputs['Y']
        neg = lambda v: self.math('MULTIPLY', v, -1.0)
        axis = layer['axis']
        if axis == 0:                       # (x', y', z') with y' along the axis
            xp, yp, zp = lz, lx, neg(ly)
        elif axis == 1:
            xp, yp, zp = neg(lx), ly, lz
        else:
            xp, yp, zp = neg(lx), lz, neg(ly)
        # heading = -atan2(x', z'); u = 1 - heading / 2pi (wrapped by repeat)
        heading = neg(self.math('ARCTAN2', xp, zp))
        if layer.get('node') and proj == CYLINDRICAL and axis != 1:
            heading = neg(heading)          # measured: nodes wrap these the other way
        u = self.math('SUBTRACT', 1.0, self.math('DIVIDE', heading, 2 * math.pi))
        if proj == SPHERICAL:
            r = self.math('SQRT', self.math('ADD', self.math('MULTIPLY', xp, xp),
                                            self.math('MULTIPLY', zp, zp)), 0.0)
            lat = self.math('ARCTAN2', yp, r)
            v = self.math('ADD', self.math('DIVIDE', lat, math.pi), 0.5)
        else:
            v = self.math('ADD', yp, 0.5)
        rw, rh = layer.get('repeat', (1.0, 1.0))
        if rw and rw != 1.0:
            u = self.math('MULTIPLY', u, rw)
        if rh and rh != 1.0:
            v = self.math('MULTIPLY', v, rh)
        comb = self.node('ShaderNodeCombineXYZ', -700)
        self.link(u, comb.inputs['X'])
        self.link(v, comb.inputs['Y'])
        self.link(comb.outputs[0], tex.inputs['Vector'])
        tex.extension = 'REPEAT'

    # -- one layer -> (value, alpha) ---------------------------------------
    def layer_value(self, layer, want_rgb):
        """(value socket or constant, alpha socket or constant)."""
        op = layer['opacity']
        if layer['type'] == 'IMAP':
            if not layer['image']:
                return None
            img = self.b.image(layer['image'], data=layer['channel'] != 'Color',
                               hint_dir=self.obj_dir)
            if img is None:
                return None
            tex = self.node('ShaderNodeTexImage', -550)
            tex.image = img
            self.image_coords(layer, tex)
            val = tex.outputs['Color']
            if layer['negative']:
                inv = self.node('ShaderNodeInvert', -400)
                self.link(val, inv.inputs['Color'])
                val = inv.outputs['Color']
            if not want_rgb:
                bw = self.node('ShaderNodeRGBToBW', -400)
                self.link(val, bw.inputs['Color'])
                val = bw.outputs['Val']
            alpha = op
            if want_rgb and img.alpha_mode != 'NONE' and img.depth in (32, 64, 128):
                alpha = self.math('MULTIPLY', tex.outputs['Alpha'], op)
            return val, alpha
        if layer['type'] == 'PROC':
            noise = self.noise(layer)
            if noise is None:
                return None
            if layer['channel'] == 'Bump':
                return noise, op
            v = layer['value'] or (1.0,)
            const = (v + (v[0], v[0]))[:3] if want_rgb else v[0]
            return const, self.math('MULTIPLY', noise, op)
        if layer['type'] == 'GRAD':
            res = self.gradient(layer)
            if res is None:
                return None
            col, a = res
            val = col if want_rgb else self._red(col)
            if layer['negative']:
                if want_rgb:
                    inv = self.node('ShaderNodeInvert', -400)
                    self.link(val, inv.inputs['Color'])
                    val = inv.outputs['Color']
                else:
                    val = self.math('SUBTRACT', 1.0, val)
            return val, self.math('MULTIPLY', a, op)
        self.b.unsupported.add(f"{layer['type'].lower()} texture layers")
        return None

    def gradient(self, layer):
        """(colour socket, alpha socket) of a gradient layer, or None."""
        inp = layer['grad_input'] or ''
        keys = layer['grad_keys']
        if not keys:
            return None
        if inp == 'Weight Map' and layer['grad_item'] and layer['grad_item'] != '(none)':
            a = self.node('ShaderNodeAttribute', -1300)
            a.attribute_type = 'GEOMETRY'
            a.attribute_name = WEIGHT_ATTR + layer['grad_item']
            self.weight_maps.add(layer['grad_item'])
            x = a.outputs['Fac']
        elif inp == 'Weight Map':
            x = 0.0                       # no map picked: weight 0 everywhere
        elif inp in ('Slope', 'Incidence Angle'):
            geo = self.node('ShaderNodeNewGeometry', -1450)
            dot = self.node('ShaderNodeVectorMath', -1300)
            dot.operation = 'DOT_PRODUCT'
            self.link(geo.outputs['Normal'], dot.inputs[0])
            if inp == 'Slope':
                dot.inputs[1].default_value = (0.0, 0.0, 1.0)
            else:
                self.link(geo.outputs['Incoming'], dot.inputs[1])
            ab = self.math('ABSOLUTE', dot.outputs['Value'], 0.0)
            x = self.math('MULTIPLY', self.math('ARCCOSINE', ab, 0.0), 180.0 / math.pi)
        else:
            self.b.unsupported.add(f'gradient input {inp!r}')
            return None
        lo, hi = layer['grad_range']
        span = (hi - lo) or 1.0
        if isinstance(x, (int, float)):
            fac = (x - lo) / span
        else:
            fac = self.math('DIVIDE', self.math('SUBTRACT', x, lo), span)
        ramp = self.node('ShaderNodeValToRGB', -1000)
        cr = ramp.color_ramp
        interp = layer['grad_interp']
        cr.interpolation = 'CONSTANT' if interp and all(i == 2 for i in interp) else (
            'EASE' if interp and all(i == 1 for i in interp) else 'LINEAR')
        pts = sorted(((k[0] - lo) / span, k[1:]) for k in keys)
        while len(cr.elements) < len(pts):
            cr.elements.new(0.5)
        for el, (pos, rgba) in zip(cr.elements, pts):
            el.position = min(1.0, max(0.0, pos))
            el.color = rgba
        for el in list(cr.elements)[len(pts):]:
            cr.elements.remove(el)
        if isinstance(fac, float):
            ramp.inputs['Fac'].default_value = fac
        else:
            self.link(fac, ramp.inputs['Fac'])
        return ramp.outputs['Color'], ramp.outputs['Alpha']

    # -- procedurals
    def signed_noise(self, v, size, octaves, small, x=-550):
        """Octaves of noise around 0, each twice as fine and `small` times as
        strong as the one before, divided by the sum of those strengths.
        `octaves` may have a fraction, for a weaker last one."""
        n = self.node('ShaderNodeTexNoise', x)
        n.noise_dimensions = '3D'
        detail = max(0.0, min(15.0, octaves - 1.0))
        scale, rough, lac = 1.0 / size, max(0.0, small), 2.0
        if rough > 1.0:                     # finer is stronger: start there
            detail = float(math.ceil(detail))
            scale, rough, lac = scale * 2.0 ** detail, 1.0 / rough, 0.5
        for key, val in (('Scale', scale), ('Detail', detail), ('Roughness', rough),
                         ('Lacunarity', lac)):
            n.inputs[key].default_value = val
        self.link(v, n.inputs['Vector'])
        return self.math('SUBTRACT', self.math('MULTIPLY', n.outputs[0], 2.0), 1.0)

    def clamped(self, v):
        c = self.node('ShaderNodeClamp', -250)
        self.link(v, c.inputs['Value'])
        return c.outputs[0]

    def turbulence(self, v, frequencies, contrast, small, flat=False):
        """LightWave's Turbulence, 0 to 1 around 0.5 (measured octave by
        octave against LightWave 2019). flat: Turbulence2D's."""
        n = self.signed_noise(v, *((1.0, frequencies + 1.0) if flat
                                   else (1.18, frequencies + 1.0)), small)
        gain = (0.72 if flat else 1.0) / max(1e-3, 1.0 - min(1.0, contrast))
        return self.clamped(self.math('ADD', self.math('MULTIPLY', n, gain), 0.5))

    def fractal_noise(self, v, octaves, contrast, small):
        """LightWave's Fractal Noise: 0.5 plus contrast times the sum of its
        octaves (not averaged, unlike Turbulence)."""
        octaves = int(max(0, min(16, octaves)))
        total = sum(small ** i for i in range(octaves))
        if not total or not contrast:
            return 0.5
        n = self.signed_noise(v, 1.6, octaves, small)
        return self.clamped(self.math('ADD', self.math('MULTIPLY', n, 0.6 * contrast * total), 0.5))

    def honeycomb(self, s, t, line, fuzz):
        """LightWave's Honeycomb: 1 on the lines, 0 inside the cells. Cells
        are 1 high (row to row) and 2 / sqrt(3) wide; the soft edge of the
        upright lines is twice as wide as that of the slanted ones."""
        m = self.math
        row = m('FLOOR', m('ADD', t, 0.5), 0.0)
        y = m('ABSOLUTE', m('SUBTRACT', t, row), 0.0)
        odd = m('MULTIPLY', m('FLOORED_MODULO', row, 2.0), 0.5)
        col = m('ADD', m('ADD', m('MULTIPLY', s, math.sqrt(3) / 2), odd), 0.5)
        u = m('MULTIPLY', m('ABSOLUTE', m('SUBTRACT', m('FRACT', col, 0.0), 0.5), 0.0), 2.0)
        upright = m('SUBTRACT', 1.0, u)
        slanted = m('ABSOLUTE', m('SUBTRACT', m('SUBTRACT', 1.0, m('MULTIPLY', u, 0.5)),
                                  m('MULTIPLY', y, 1.5)), 0.0)

        def edge(dist, soft):
            r = self.node('ShaderNodeMapRange', -400)
            r.interpolation_type = 'SMOOTHSTEP'
            self.link(dist, r.inputs['Value'])
            r.inputs['From Min'].default_value = line / 2
            r.inputs['From Max'].default_value = line / 2 + max(soft, 1e-4)
            r.inputs['To Min'].default_value, r.inputs['To Max'].default_value = 1.0, 0.0
            return r.outputs['Result']
        return self.mix(edge(upright, 2 * fuzz), edge(slanted, fuzz),
                        m('GREATER_THAN', y, 1.0 / 3.0), rgb=False)

    def noise(self, layer):
        """Value of a procedural layer, 0 to 1, or None."""
        name = (layer['func'] or '').lower()
        data = layer['func_data']
        layer = {**layer, 'projection': PLANAR}         # procedurals have none
        v = lambda: self.texture_space(layer)
        try:
            if name in ('turbulence', 'fractal noise'):
                octaves, contrast, small = struct.unpack('>iff', data[:12])
                make = self.turbulence if name == 'turbulence' else self.fractal_noise
                out = make(v(), octaves, contrast, small)
            elif name == 'honeycomb':
                line, fuzz = struct.unpack('>ff', data[:8])
                out = self.honeycomb(*self.flat_coords(layer, v()), line, fuzz)
            elif any(k in name for k in ('turb', 'fbm', 'fractal', 'noise', 'grit', 'dented',
                                         'crumple', 'puffy', 'smoky')):
                self.b.unsupported.add(f"procedural texture {layer['func']!r} (as noise)")
                out = self.turbulence(v(), 3.0, 0.0, 0.5)
            else:
                self.b.unsupported.add(f"procedural texture {layer['func']!r}")
                return None
        except struct.error:
            self.b.unsupported.add(f"procedural texture {layer['func']!r}")
            return None
        if layer['negative']:
            out = self.math('SUBTRACT', 1.0, out)
        return out

    # -- the stack ---------------------------------------------------------
    def channel(self, name, base, layers):
        """Apply the layers of one channel over its base value; returns the
        resulting socket or the untouched constant.

        Measured in LightWave 2019: the highest ordinal is on top (of equal
        ones, the first in the file), and an alpha layer masks only the
        layer directly below it."""
        rgb = name == 'Color'
        cur = base
        layers = [l for l in layers if l['enabled']]
        layers = sorted(reversed(layers), key=lambda l: l['ordinal'])     # bottom first
        for layer, above in zip(layers, [*layers[1:], None]):
            if layer['blend'] == 5:
                continue                                 # applied with the one below
            if layer.get('other_reference'):
                self.b.unsupported.add('reference object of a texture layer')
            res = self.layer_value(layer, rgb)
            if res is None:
                continue
            val, alpha = res
            if above and above['blend'] == 5:
                mask = self.mask(above)
                if mask is not None:
                    alpha = self.math('MULTIPLY', alpha, mask)
            blend = layer['blend']
            if name == 'Bump':
                h = self.math('MULTIPLY', val, alpha)
                cur = h if cur is None else self.math('ADD', cur, h)
                continue
            if blend == 7:
                cur = self.mix(cur, val, alpha, 'ADD', rgb)
            elif blend == 1:                            # fades what is below, too
                cur = self.mix(cur, self.each('MULTIPLY', val, -1.0, rgb), alpha, 'MIX', rgb)
            elif blend == 2:
                if rgb:
                    cur = self.mix(cur, val, alpha, 'DIFFERENCE', True)
                else:
                    apart = self.math('ABSOLUTE', self.math('SUBTRACT', cur, val), 0.0)
                    cur = self.mix(cur, apart, alpha, 'MIX', False)
            elif blend == 3:                            # the square root of the product
                both = self.each('MULTIPLY', cur, val, rgb)
                if rgb:
                    root = self.node('ShaderNodeGamma', -250)
                    root.inputs['Gamma'].default_value = 0.5
                    self.link(both, root.inputs['Color'])
                    both = root.outputs[0]
                else:
                    both = self.math('SQRT', both, 0.0)
                cur = self.mix(cur, both, alpha, 'MIX', rgb)
            elif blend == 4:
                self.b.unsupported.add('Divide blending of texture layers')
                cur = self.mix(cur, val, alpha, 'DIVIDE', rgb)
            elif blend == 6:
                self.b.unsupported.add('displacement texture layers')
                continue
            else:
                cur = self.mix(cur, val, alpha, 'MIX', rgb)
            if blend == 1 or (layer['opacity'] > 1.0 and blend != 7):
                cur = self.each('MAXIMUM', cur, 0.0, rgb)
        return cur

    def mask(self, layer):
        """What an alpha layer leaves of the layer below it, 0 to 1."""
        if layer['type'] == 'PROC':                     # its own value plays no part
            val, alpha = self.noise(layer), layer['opacity']
            if val is None:
                return None
        else:
            res = self.layer_value(layer, False)
            if res is None:
                return None
            val, alpha = res
        less = self.math('MULTIPLY', alpha, self.math('SUBTRACT', val, 1.0))
        return self.clamped(self.math('ADD', less, 1.0))

    def each(self, op, a, b, rgb=True):
        """Math on a value, or on every channel of a colour."""
        if not rgb:
            return self.math(op, a, b)
        n = self.node('ShaderNodeVectorMath', -250)
        n.operation = op
        for sock, v in zip(n.inputs, (a, b)):
            if _is_sock(v):
                self.link(v, sock)
            else:
                sock.default_value = v[:3] if isinstance(v, (tuple, list)) else (v,) * 3
        return n.outputs[0]

    def _red(self, val):
        sep = self.node('ShaderNodeSeparateColor', -400)        # greys, as a rule
        self.link(val, sep.inputs[0])
        return sep.outputs[0]

    def _bw(self, val):
        bw = self.node('ShaderNodeRGBToBW', -400)
        self.link(val, bw.inputs['Color'])
        return bw.outputs['Val']

    def build(self, base, layers):
        """base: {channel: value}; layers: {channel: [layer]}. Wires the
        results into the BSDF and returns True if anything was textured."""
        n = self.bsdf
        out = {}
        for ch, ls in layers.items():
            if ch in CHANNELS.values() and ls:
                out[ch] = self.channel(ch, base.get(ch) if ch != 'Bump' else None, ls)
        if not out:
            return False
        col = out.get('Color', base.get('Color', (0.8, 0.8, 0.8)))
        diff = out.get('Diffuse', base.get('Diffuse', 1.0))
        if _is_sock(col) or _is_sock(diff):
            d = diff if _is_sock(diff) else (diff, diff, diff)
            base_col = self.mix(col, d, 1.0, 'MULTIPLY', True)
            self.link(base_col, n.inputs['Base Color'])
            # glow is the surface colour, whatever the diffuse value
            if base.get('Luminosity') and _is_sock(col):
                self.link(col, n.inputs['Emission Color'])
        simple = {'Specular': ('Specular IOR Level', None),
                  'Glossiness': ('Roughness', 'invert'),
                  'Reflection': ('Metallic', None),
                  'Transparency': ('Transmission Weight', None),
                  'Luminosity': ('Emission Strength', None)}
        for ch, (sock, conv) in simple.items():
            v = out.get(ch)
            if not _is_sock(v):
                continue
            if conv == 'invert':
                v = self.math('SUBTRACT', 1.0, v)
            self.link(v, n.inputs[sock])
        h = out.get('Bump')
        if _is_sock(h):
            bump = self.node('ShaderNodeBump', -100)
            bump.inputs['Strength'].default_value = min(1.0, base.get('Bump', 1.0)) * 0.5
            self.link(h, bump.inputs['Height'])
            self.link(bump.outputs['Normal'], n.inputs['Normal'])
        return True
