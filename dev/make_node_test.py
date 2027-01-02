"""Write a LightWave scene of flat panels that measures surface nodes: bump,
normal maps, Multiply/Add Materials and Occlusion.

    python dev/make_node_test.py <folder> [nodes|layers|projections|
                                           projections-lwo2|projections-lwob]

Render <folder>/Scenes/nodetest.lws in LightWave 2019 (content directory =
<folder>) and import it in Blender: every panel is one flat value, to compare
with the "plain" panel. rects.json has each panel's place in the picture.

Results (LightWave 2019.1.5), which the importer follows:

* Multiply Material 40% gives 0.40 x, Add Materials the sum.
* Principled's diffuse is Disney's, a few percent off Blender's on tilted
  surfaces; roughness is 0 here so that it is known: N.L (1 - (1 - N.L)^5 / 2).
* A NormalMap's tilt is the map's, times its amplitude; green is up, and
  InvertY turns it over.
* Bump: with H the brightness after one more sRGB decode (even in a scene
  whose pictures are linear) and a the amplitude x the material's Bump
  Height, the normal N becomes N (1 - 0.21 a H) - 0.044 a grad H, the
  gradient being per UV tile. The tile's size in metres, the picture's in
  pixels and the camera's distance make no difference. Surface.Bump does the
  same as the material's Bump. With a normal map too, its direction M takes
  N's place once: M - 0.21 a H N - 0.044 a grad H.
* Occlusion.Out is 1.128 for an open surface. Mode 0 has no distance limit,
  mode 1 uses the distance.
* Image node (layers): opacity x the picture's alpha mixes it over the
  background by the blending mode, with no limit at 100%. A wired opacity
  replaces the stored one. IINV inverts the alpha, INCR the colour.
* Projections: the picture's top is at +y, or +z along the y axis. Cubic
  sides take the planar projection of their axis; spherical ignores the size.
  Nodes turn a picture the opposite way from classic layers and run a
  cylinder along x or z the other way round. A planar NormalMap leans the
  normal along the lines of equal v and u on the surface.
"""
import json
import os
import struct
import sys
import zlib

# ---------------------------------------------------------------- LWO3 forms


def chunk(cid, data):
    return cid.encode() + struct.pack('>I', len(data)) + data + b'\0' * (len(data) & 1)


def form(kind, *parts):
    return chunk('FORM', kind.encode() + b''.join(parts))


def s0(s):
    b = s.encode('latin-1') + b'\0'
    return b + b'\0' * (len(b) & 1)


def u4(n):
    return struct.pack('>I', n)


def param(cid, *nums):
    """An image node parameter (amplitude, scale...)."""
    return form(cid, form('VPRM', chunk('    ', u4(3) + u4(0)), form(
        'VPVL', chunk('    ', struct.pack(f'>{len(nums)}fH', *nums, 0)))))


def attributes(values):
    """Node values: floats, or colours as three floats."""
    entries = b''
    for name, v in values.items():
        if isinstance(v, tuple):
            valu = form('VALU', chunk('    ', s0('vparam3')), form(
                'VALU', chunk('    ', u4(3) + struct.pack('>3d', *v))))
        else:
            valu = form('VALU', chunk('    ', s0('vparam')), form(
                'VALU', chunk('    ', u4(1) + struct.pack('>d', v))))
        entries += form('ENTR', chunk('NAME', s0(name)), chunk('FLAG', u4(0)), valu)
    return form('ATTR', form('META', chunk('VERS', u4(1)), chunk('ENUM', u4(0)),
                             form('ADAT', entries)))


def node(server, values=None, file=None, tiled=False, amplitude=1.0, flip=(0, 0, 0),
         uv='UV', mode=None, distance=1.0, name=None, projection=5, axis=2,
         scale=(1, 1, 1), position=(0, 0, 0), rotation=(0, 0, 0), wrap=1, opacity=1.0,
         background=(0, 0, 0), blend=0, invert_alpha=0, invert_color=0):
    """One node (named "<server> (1)" unless given) for surface()."""
    data = attributes(values) if values else b''
    if server in ('Image', 'NormalMap'):
        clip = b'' if file is None else form('IIMG', form('CLIP', form(
            'UDIM' if tiled else 'STIL', chunk('    ', s0(file) + (u4(10) if tiled else b''))),
            chunk('FLAG', u4(0x80))))
        data = b''.join((
            chunk('IPIX', u4(1)), chunk('IMIP', u4(1)),
            form('IMST', chunk('    ', struct.pack('>f', 1.0))),
            *(chunk(k, u4(f)) for k, f in zip(('IINX', 'IINY', 'IINZ'), flip)
              if server == 'NormalMap'),
            clip, param('IBMP', amplitude), chunk('IMAP', u4(projection)),
            chunk('IAXS', u4(axis)),
            param('IUTD', 1.0), param('IVTD', 1.0), param('ISCL', *scale),
            param('IPOS', *position), param('IROT', *rotation),
            param('IFAL', 0.0, 0.0, 0.0), chunk('IFOT', u4(0)), chunk('IWRL', u4(0)),
            chunk('IREF', s0('')), chunk('IUVI', s0(uv)), chunk('IUTI', u4(0)),
            chunk('ITIM', u4(0)), chunk('IUTL', u4(wrap)), chunk('IVTL', u4(wrap))))
        if server == 'Image':
            data = (param('IBGC', *background) + param('IOPC', opacity)
                    + chunk('IMOD', u4(blend)) + chunk('IINV', u4(invert_alpha))
                    + chunk('INCR', u4(invert_color)) + data)
    elif server == 'Vec Mul':
        data = param('VMLA', 0.0, 0.0, 0.0) + param('VMLB', 0.0, 0.0, 0.0)
    elif server == 'Occlusion':
        data = (chunk('OMDE', u4(mode or 0)) + param('OMAX', distance)
                + chunk('OSMP', u4(8)) + chunk('OUTR', u4(1)))
    return server, name or f'{server} (1)', data


def surface(name, nodes, links):
    """SURF form. links: (to node, its input, from node, its output)."""
    graph = b''
    for server, nname, data in [('Surface', 'Surface', b'')] + nodes:
        graph += chunk('NSRV', s0(server)) + form(
            'NTAG', chunk('NRNM', s0(server)), chunk('NNME', s0(nname)),
            chunk('NCRD', struct.pack('>ii', 0, 0)), chunk('NMOD', u4(1)),
            chunk('NSEL', u4(0)), form('NDTA', data))
    wires = b''.join(chunk('INME', s0(a)) + chunk('IINM', s0(b)) + chunk('IINN', s0(c))
                     + chunk('IONM', s0(d)) for a, b, c, d in links)
    return form('SURF', chunk('    ', s0(name) + s0('')), chunk('SMAN', struct.pack('>f', 0)),
                chunk('VERS', u4(1915)), form(
                    'NODS', form('NROT', chunk('NLOC', struct.pack('>ff', 0, 0)),
                                 chunk('NZOM', struct.pack('>f', 1)), chunk('NSTA', b'\0\1')),
                    chunk('NVER', u4(1)), form('NNDS', graph), form('NCON', wires)))


def write_lwo(path, quads, surfaces):
    """quads: (surface name, four points). The UV map "UV" spans each quad."""
    names = list(dict.fromkeys(q[0] for q in quads))
    pts, uv = b'', b'TXUV' + struct.pack('>H', 2) + s0('UV')
    pol, tag = b'FACE', b'SURF'
    for n, (name, corners) in enumerate(quads):
        for k, (p, t) in enumerate(zip(corners, ((0, 0), (0, 1), (1, 1), (1, 0)))):
            pts += struct.pack('>fff', *p)
            uv += struct.pack('>Hff', n * 4 + k, *t)
        pol += struct.pack('>5H', 4, *range(n * 4, n * 4 + 4))
        tag += struct.pack('>HH', n, names.index(name))
    body = (b'LWO3' + chunk('TAGS', b''.join(map(s0, names)))
            + chunk('LAYR', struct.pack('>HHfff', 0, 0, 0, 0, 0) + s0(''))
            + chunk('PNTS', pts) + chunk('VMAP', uv) + chunk('POLS', pol)
            + chunk('PTAG', tag) + b''.join(surfaces))
    with open(path, 'wb') as f:
        f.write(chunk('FORM', body))


def write_png(path, w, h, pixel):
    """pixel(x, y) -> (r, g, b) or (r, g, b, alpha), y down."""
    def part(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    raw = b''.join(b'\0' + b''.join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack(
                    '>IIBBBBB', w, h, 8, 6 if len(pixel(0, 0)) == 4 else 2, 0, 0, 0))
                + part(b'IDAT', zlib.compress(raw)) + part(b'IEND', b''))


# -------------------------------------------------------------- the panels

P, I, N = 'Principled BSDF (1)', 'Image (1)', 'NormalMap (1)'
M, A, O = 'Multiply Material (1)', 'Add Materials (1)', 'Occlusion (1)'
SHADE = ('Surface', 'Material', P, 'Material')


def pbr(**values):
    return node('Principled BSDF', {'Color': (0.3, 0.3, 0.3), 'Roughness': 0.0,
                                    'Specular': 0.0, 'Metallic': 0.0, **values})


def panels():
    """(name, width, nodes, links); a name ending in "wall" gets a wall."""
    bump = [SHADE, (P, 'Bump', I, 'Bump')]
    normal = [SHADE, (P, 'Normal', N, 'Normal')]
    tint = [('Surface', 'Material', M, 'Material'), (M, 'Material', P, 'Material')]
    both = [('Surface', 'Material', A, 'Material'), (A, 'A', P, 'Material')]

    def ramp(file='ramp', amplitude=4.0, **values):
        return [pbr(**values), node('Image', file=f'Images/{file}.png', amplitude=amplitude)]

    def tilt(file, **kw):
        return [pbr(), node('NormalMap', file=f'Images/{file}.png', **kw)]

    def occ(mode, distance):
        return [pbr(), node('Multiply Material'), node('Occlusion', mode=mode, distance=distance)]

    shade_occ = tint + [(M, 'Color', O, 'Out')]
    return [
        ('plain', 1, [pbr()], [SHADE]),
        ('bump', 1, ramp(), bump),
        ('bump 2 m', 2, ramp(), bump),
        ('bump amplitude 2', 1, ramp(amplitude=2.0), bump),
        ('bump height 50%', 1, ramp(**{'Bump Height': 0.5}), bump),
        ('bump half ramp', 1, ramp('half'), bump),
        ('bump up', 1, ramp('up'), bump),
        ('surface bump', 1, ramp(), [SHADE, ('Surface', 'Bump', I, 'Bump')]),
        ('normal red', 1, tilt('red'), normal),
        ('normal green', 1, tilt('green'), normal),
        ('normal green flipped', 1, tilt('green', flip=(0, 1, 0)), normal),
        ('normal red 50%', 1, tilt('red', amplitude=0.5), normal),
        ('surface normal', 1, tilt('red'), [SHADE, ('Surface', 'Normal', N, 'Normal')]),
        ('bump and normal', 1, ramp() + tilt('red')[1:], bump + [(P, 'Normal', N, 'Normal')]),
        ('multiply 40%', 1, [pbr(), node('Multiply Material', {'Color': (0.4, 0.4, 0.4)})], tint),
        ('add', 1, [pbr(), node('Add Materials')], both + [(A, 'B', P, 'Material')]),
        ('occlusion 0.2 m wall', 1, occ(1, 0.2), shade_occ),
        ('occlusion wall', 1, occ(0, 0.2), shade_occ),
    ]


def scene(width, height, cx, cy, distance, zoom):
    def motion(*v):
        return 'NumChannels 9\n' + '\n'.join(
            f'Channel {i}\n{{ Envelope\n  1\n  Key {a} 0 0 0 0 0 0 0 0\n  Behaviors 1 1\n}}'
            for i, a in enumerate(v))
    spaces = '\n'.join(f'ColorSpace{k} "Linear" "none"' for k in (
        'Viewer', 'SurfaceColor', 'LightColor', 'PaletteFiles', '8BitFiles',
        'FloatFiles', 'Alpha', 'Output', 'OutputAlpha'))
    return f"""LWSC
5

FirstFrame 0
LastFrame 0
FrameStep 1
CurrentFrame 0
FramesPerSecond 30

LoadObjectLayer 1 10000000 Objects/nodetest.lwo
ShowObject 6 7
ObjectMotion
{motion(0, 0, 0, 0, 0, 0, 1, 1, 1)}

AddLight 20000000
LightName Distant
LightMotion
{motion(0, 0, -5, .7, .4, 0, 1, 1, 1)}
LightColor 1 1 1
LightIntensity 2
LightType 0
ShadowType 0

AddCamera 30000000
CameraName Camera
CameraMotion
{motion(cx, cy, -distance, 0, 0, 0, 1, 1, 1)}
ZoomFactor {zoom}
FrameSize {width} {height}
PixelAspect 1
ApertureHeight 0.015

EnableRadiosity 0
SolidBackdrop 1
BackdropColor 0 0 0
{spaces}
"""


def layer_panels():
    """Pictures over a background. Every panel is one flat grey."""
    col = [SHADE, (P, 'Color', I, 'Color')]

    def grey(n, name=None, **kw):
        return node('Image', file=f'Images/grey{n}.png', name=name, **kw)

    def over(top, back, opacity_from=None, output='Color', **kw):
        extra = [grey(opacity_from, 'O')] if opacity_from else []
        return ([pbr(), grey(top, **kw), grey(back, 'B'), *extra],
                [*col, (I, 'Bg Color', 'B', 'Color')]
                + ([(I, 'Opacity', 'O', output)] if opacity_from else []))

    def times(output, *nodes):
        return ([pbr(Color=(0.4, 0.4, 0.4)), node('Multiply Material'), *nodes], [
            ('Surface', 'Material', M, 'Material'), (M, 'Material', P, 'Material'),
            (M, 'Color', I, output)])

    def product(*sources):
        return ([pbr(), node('Vec Mul')] + [grey(n, k) for k, n in sources],
                [SHADE, (P, 'Color', 'Vec Mul (1)', 'Result')]
                + [('Vec Mul (1)', k, k, 'Color') for k, _ in sources])
    found = {'plain': ([pbr(Color=(0.4, 0.4, 0.4))], [SHADE])}
    for mode in range(8):
        found[f'blend {mode}'] = over(40, 20, blend=mode)
        found[f'blend {mode} darker'] = over(15, 45, blend=mode)
    found.update({
        'add 50%': over(40, 20, blend=1, opacity=0.5),
        'opacity 25%': over(40, 20, opacity=0.25),
        'opacity 150%': over(40, 20, opacity=1.5),
        'opacity 50% stored background': (
            [pbr(), grey(40, opacity=0.5, background=(0.2, 0.2, 0.2))], col),
        'opacity 50% luma': times('Luma', grey(40, opacity=0.5)),
        'opacity 50% alpha': times('Alpha', grey(40, opacity=0.5)),
        'opacity wired': over(40, 20, 50),
        'opacity wired, 50% stored': over(40, 20, 50, opacity=0.5),
        'opacity from alpha': over(40, 20, '40alpha', 'Alpha'),
        'alpha channel': over('40alpha', 20),
        'alpha channel inverted': over('40alpha', 20, invert_alpha=1),
        'no alpha channel inverted': over(60, 20, invert_alpha=1),
        'colour inverted': ([pbr(), grey(60, invert_color=1)], col),
        'vec mul': product(('A', 50), ('B', 40)), 'vec mul, B unwired': product(('A', 50))})
    return [(name, 0.5, *v) for name, v in found.items()]


TILT = (0.45, 0.3)        # depth gained per metre right and up
SIZE, OFFSET = (1.3, 1.7, 0.9), (0.1, 0.2, 0.05)


def projection_panels(form='LWO3'):
    """Tilted panels with a picture (red grows right, green up) projected on
    them. form: LWO3 (Image and NormalMap nodes), LWO2 or LWOB (classic)."""
    classic = form != 'LWO3'
    spherical, cylindrical, cubic = (2, 1, 3) if classic else (1, 2, 4)

    def picture(**kw):
        offset = kw.pop('offset', OFFSET)
        kw = {'scale': SIZE, 'projection': 0, **kw}

        def make(name, x, y):
            at = (x + offset[0], y + offset[1], offset[2])
            if form == 'LWO2':
                return classic_surface(name, at, **kw)
            if form == 'LWOB':
                return lwob_surface(name, at, **kw)
            file = kw.get('file', 'rg')
            kind = 'Image' if file == 'rg' else 'NormalMap'
            args = {k: v for k, v in kw.items() if k != 'file'}
            return surface(name, [pbr(), node(kind, file=f'Images/{file}.png',
                                              position=at, **args)],
                           [SHADE, (P, 'Color', I, 'Color') if kind == 'Image'
                            else (P, 'Normal', N, 'Normal')])
        return make

    def white(name, x, y):
        if form == 'LWO2':
            return classic_surface(name)
        if form == 'LWOB':
            return lwob_surface(name)
        return surface(name, [pbr(Color=(0.5, 0.5, 0.5))], [SHADE])
    side, top = (-1.8, 0), (0, 1.8)
    out = [('white', 1, white, None, TILT)]
    for axis in range(3):
        out.append((f'planar {"xyz"[axis]}', 1, picture(axis=axis), None, TILT))
    if form == 'LWOB':
        return out
    turn = (0.7, 0.25, 0.15)
    for axis in range(3):
        a = 'xyz'[axis]
        out += [(f'planar {a} turned', 1, picture(axis=axis, rotation=turn), None, TILT),
                (f'cylindrical {a}', 1, picture(projection=cylindrical, axis=axis), None, TILT),
                (f'spherical {a}', 1, picture(projection=spherical, axis=axis), None, TILT)]
    out += [('white side', 1, white, None, side),
            ('cubic side', 1, picture(projection=cubic), None, side),
            ('white top', 1, white, None, top),
            ('cubic top', 1, picture(projection=cubic), None, top)]
    if not classic:
        for wrap, mode in enumerate(('reset', 'repeat', 'mirror', 'edge')):
            out.append((f'tiling {mode}', 1, picture(
                axis=2, scale=(0.5, 0.5, 0.5), offset=(0, 0, 0), wrap=wrap,
                background=(0.1, 0.1, 0.1)), None, TILT))
        out += [('normal y', 1, picture(file='red', axis=1), None, TILT),
                ('normal z', 1, picture(file='green', axis=2), None, TILT)]
    return out


def sub(cid, data):
    return cid.encode() + struct.pack('>H', len(data)) + data + b'\0' * (len(data) & 1)


def classic_surface(name, at=None, projection=0, axis=2, scale=(1, 1, 1), rotation=(0, 0, 0)):
    """LWO2 surface, with the picture as a texture layer if `at` is given."""
    def vec(v):
        return struct.pack('>fffH', *v, 0)
    data = sub('COLR', vec((0.5, 0.5, 0.5))) + sub('DIFF', struct.pack('>fH', 1, 0))
    if at:
        data += sub('BLOK', sub('IMAP', b'\x80\0' + sub('CHAN', b'COLR') + sub('ENAB', b'\0\1')
                                + sub('OPAC', struct.pack('>HfH', 0, 1, 0)))
                    + sub('TMAP', sub('CNTR', vec(at)) + sub('SIZE', vec(scale))
                          + sub('ROTA', vec(rotation)) + sub('OREF', s0('(none)'))
                          + sub('FALL', b'\0\0' + vec((0, 0, 0))) + sub('CSYS', b'\0\0'))
                    + sub('PROJ', struct.pack('>H', projection))
                    + sub('AXIS', struct.pack('>H', axis)) + sub('IMAG', b'\0\1')
                    + sub('WRAP', b'\0\1\0\1') + sub('WRPW', struct.pack('>fH', 1, 0))
                    + sub('WRPH', struct.pack('>fH', 1, 0)) + sub('PIXB', b'\0\1'))
    return chunk('SURF', s0(name) + s0('') + data)


def lwob_surface(name, at=None, projection=0, axis=2, scale=(1, 1, 1)):
    """LightWave 5 surface, with a planar colour picture if `at` is given."""
    data = (sub('COLR', bytes((128, 128, 128, 0))) + sub('FLAG', b'\0\0')
            + sub('VDIF', struct.pack('>f', 1)))
    if at:
        data += (sub('CTEX', s0('Planar Image Map')) + sub('TIMG', s0('Images/rg.png'))
                 + sub('TWRP', b'\0\2\0\2') + sub('TFLG', struct.pack('>H', 1 << axis | 32))
                 + sub('TSIZ', struct.pack('>fff', *scale))
                 + sub('TCTR', struct.pack('>fff', *at)))
    return chunk('SURF', s0(name) + data)


def write_classic(path, quads, surfaces, form):
    """LWO2 or LWOB object."""
    names = list(dict.fromkeys(q[0] for q in quads))
    if form == 'LWO2':
        write_lwo(path, quads, [chunk('CLIP', u4(1) + sub('STIL', s0('Images/rg.png')))] + surfaces)
        with open(path, 'rb') as f:
            data = f.read().replace(b'LWO3', b'LWO2', 1)
    else:
        pts = b''.join(struct.pack('>fff', *p) for _, c in quads for p in c)
        pol = b''.join(struct.pack('>6H', 4, *range(n * 4, n * 4 + 4), names.index(name) + 1)
                       for n, (name, _) in enumerate(quads))
        data = chunk('FORM', b'LWOB' + chunk('PNTS', pts) + chunk('SRFS', b''.join(map(s0, names)))
                     + chunk('POLS', pol) + b''.join(surfaces))
    with open(path, 'wb') as f:
        f.write(data)


def write(root, rows=None, form='LWO3'):
    """rows: (name, width, nodes, links[, slope]); nodes may be a function of
    (name, centre x, centre y) that returns the finished surface."""
    for d in ('Objects', 'Scenes', 'Images'):
        os.makedirs(os.path.join(root, d), exist_ok=True)

    def picture(name, w, h, pixel):
        write_png(os.path.join(root, 'Images', name + '.png'), w, h, pixel)
    picture('ramp', 256, 8, lambda x, y: (x,) * 3)
    picture('half', 256, 8, lambda x, y: (x // 2,) * 3)
    picture('up', 8, 256, lambda x, y: (255 - y,) * 3)
    picture('red', 8, 8, lambda x, y: (191, 128, 238))        # leaning 30 degrees
    picture('green', 8, 8, lambda x, y: (128, 191, 238))
    picture('rg', 128, 128, lambda x, y: (x, 127 - y, 60))
    for n in (15, 20, 40, 45, 50, 60):
        picture(f'grey{n}', 8, 8, lambda x, y: (round(n * 2.55),) * 3)
    picture('grey40alpha', 8, 8, lambda x, y: (102, 102, 102, 64))

    quads, surfs, rects = [], [], []
    x = y = 0.0
    for name, w, nodes, links, *slope in rows or panels():
        if x + w > 7:
            x, y = 0.0, y - 1.4
        dx, dy = slope[0] if slope else (0, 0)
        quads.append((name, [(x + a * w, y + b, dx * (a - 0.5) * w + dy * (b - 0.5))
                             for a, b in ((0, 0), (0, 1), (1, 1), (1, 0))]))
        surfs.append(nodes(name, x + w / 2, y + 0.5) if callable(nodes)
                     else surface(name, nodes, links))
        rects.append([name, x, y, w])
        if name.endswith('wall'):
            quads.append(('plain', [(x + w, y, 0), (x + w, y + 1, 0),
                                    (x + w, y + 1, -1), (x + w, y, -1)]))
            x += 2.0
        x += w + 0.3
    path = os.path.join(root, 'Objects', 'nodetest.lwo')
    if form == 'LWO3':
        write_lwo(path, quads, surfs)
    else:
        write_classic(path, quads, surfs, form)
    width, height, cx, cy, distance, zoom = 900, 640, 3.4, y / 2 + 0.5, 30, 8
    with open(os.path.join(root, 'Scenes', 'nodetest.lws'), 'w', newline='\r\n') as f:
        f.write(scene(width, height, cx, cy, distance, zoom))
    s = zoom / distance * height / 2
    with open(os.path.join(root, 'rects.json'), 'w') as f:      # name, centre, width, 1 m
        json.dump([[n, (a + w / 2 - cx) * s + width / 2, height / 2 - (b + 0.5 - cy) * s,
                    w * s, s] for n, a, b, w in rects], f)


SETS = {'nodes': (panels, 'LWO3'), 'layers': (layer_panels, 'LWO3'),
        'projections': (projection_panels, 'LWO3'),
        'projections-lwo2': (lambda: projection_panels('LWO2'), 'LWO2'),
        'projections-lwob': (lambda: projection_panels('LWOB'), 'LWOB')}


def read_panels(pixels, rects):
    """{panel: [[r, g, b] in the middle and near each corner]} of a render,
    relative to the white panel of the same slope (which is 0.5) or the plain
    one (0.4). pixels: rows from the top, at any size."""
    k = len(pixels) / 640
    found, unit = {}, 1.0
    for name, cx, cy, w, s in rects:
        spots = []
        for a, b in ((0, 0), (-0.3, -0.3), (0.3, -0.3), (-0.3, 0.3), (0.3, 0.3)):
            x, y = (cx + a * w) * k, (cy + b * s) * k
            r = max(1, round(3 * k))
            spots.append(pixels[int(y) - r:int(y) + r + 1, int(x) - r:int(x) + r + 1, :3].mean((0, 1)))
        if name.startswith(('white', 'plain')):
            unit = spots[0].mean() / (0.5 if name.startswith('white') else 0.4)
        found[name] = [[round(float(c / unit), 3) for c in p] for p in spots]
    return found


if __name__ == '__main__':
    kind = sys.argv[2] if len(sys.argv) > 2 else 'nodes'
    make, version = SETS[kind]
    write(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'nodetest'), make(), version)
