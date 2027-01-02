"""Write a LightWave scene of flat panels that measures surface nodes: bump,
normal maps, Multiply/Add Materials and Occlusion.

    python dev/make_node_test.py <folder>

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
         uv='UV', mode=None, distance=1.0, name=None):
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
            clip, param('IBMP', amplitude), chunk('IMAP', u4(5)), chunk('IAXS', u4(2)),
            param('IUTD', 1.0), param('IVTD', 1.0), param('ISCL', 1.0, 1.0, 1.0),
            param('IPOS', 0.0, 0.0, 0.0), param('IROT', 0.0, 0.0, 0.0),
            param('IFAL', 0.0, 0.0, 0.0), chunk('IFOT', u4(0)), chunk('IWRL', u4(0)),
            chunk('IREF', s0('')), chunk('IUVI', s0(uv)), chunk('IUTI', u4(0)),
            chunk('ITIM', u4(0)), chunk('IUTL', u4(1)), chunk('IVTL', u4(1))))
        if server == 'Image':
            data = (param('IBGC', 0.0, 0.0, 0.0) + param('IOPC', 1.0)
                    + chunk('IMOD', u4(0)) + chunk('IINV', u4(0)) + chunk('INCR', u4(0)) + data)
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
    """pixel(x, y) -> (r, g, b), y down."""
    def part(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    raw = b''.join(b'\0' + b''.join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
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


def write(root):
    for d in ('Objects', 'Scenes', 'Images'):
        os.makedirs(os.path.join(root, d), exist_ok=True)

    def picture(name, w, h, pixel):
        write_png(os.path.join(root, 'Images', name + '.png'), w, h, pixel)
    picture('ramp', 256, 8, lambda x, y: (x,) * 3)
    picture('half', 256, 8, lambda x, y: (x // 2,) * 3)
    picture('up', 8, 256, lambda x, y: (255 - y,) * 3)
    picture('red', 8, 8, lambda x, y: (191, 128, 238))        # leaning 30 degrees
    picture('green', 8, 8, lambda x, y: (128, 191, 238))

    quads, surfs, rects = [], [], []
    x = y = 0.0
    for name, w, nodes, links in panels():
        if x + w > 7:
            x, y = 0.0, y - 1.4
        quads.append((name, [(x, y, 0), (x, y + 1, 0), (x + w, y + 1, 0), (x + w, y, 0)]))
        surfs.append(surface(name, nodes, links))
        rects.append([name, x, y, w])
        if name.endswith('wall'):
            quads.append(('plain', [(x + w, y, 0), (x + w, y + 1, 0),
                                    (x + w, y + 1, -1), (x + w, y, -1)]))
            x += 2.0
        x += w + 0.3
    write_lwo(os.path.join(root, 'Objects', 'nodetest.lwo'), quads, surfs)
    width, height, cx, cy, distance, zoom = 900, 640, 3.4, y / 2 + 0.5, 30, 8
    with open(os.path.join(root, 'Scenes', 'nodetest.lws'), 'w', newline='\r\n') as f:
        f.write(scene(width, height, cx, cy, distance, zoom))
    s = zoom / distance * height / 2
    with open(os.path.join(root, 'rects.json'), 'w') as f:      # name, centre, width, 1 m
        json.dump([[n, (a + w / 2 - cx) * s + width / 2, height / 2 - (b + 0.5 - cy) * s,
                    w * s, s] for n, a, b, w in rects], f)


if __name__ == '__main__':
    write(os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'nodetest'))
