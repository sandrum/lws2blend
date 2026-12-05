"""Write a brightness calibration scene for LightWave vs Blender.

    python dev/make_std_test.py OUT_DIR

writes OUT_DIR/Objects/stdtest.lwo and two scenes:

    Scenes/stdtest_distant.lws   one distant light, intensity 1
    Scenes/stdtest_spot.lws      one spotlight at the camera, intensity 3.14,
                                 no falloff (like most old Gundam scenes)

The object has classic (LWO2) surfaces, which LightWave 2018+ turns into
Standard materials when it loads them:

    top row      flat panels, grey 0.5, diffuse 25/50/75/100%, white at 50%,
                 no specular
    middle row   flat panels, grey 0.5 at 50% diffuse with specular 25/50/100%
                 (glossiness 40%) and 50% specular at glossiness 10% / 80%
    bottom row   spheres: matte (100% diffuse), glossy (50% diffuse, 50%
                 specular) and a red armour surface (72% diffuse, 35% specular,
                 10% gloss)

Everything faces the camera and the light comes from the camera's
direction, so each panel renders as one flat value. Render both scenes in
LightWave (no radiosity, black backdrop, linear colour space), then compare
with dev/compare_std_test.py.
"""
import math
import os
import struct
import sys

PANEL = 0.45          # half size
ROWS = (
    # (y, [(x, surface)])
    (1.15, [(-2.6, 'D25'), (-1.3, 'D50'), (0.0, 'D75'), (1.3, 'D100'), (2.6, 'White D50')]),
    (0.0, [(-2.6, 'S25'), (-1.3, 'S50'), (0.0, 'S100'), (1.3, 'S50 G10'), (2.6, 'S50 G80')]),
)
SPHERES = [(-1.3, -1.3, 'Matte'), (0.0, -1.3, 'Glossy'), (1.3, -1.3, 'Red Armor')]

# name: (colour, diffuse, specular, glossiness)
SURFACES = {
    'D25': ((0.5, 0.5, 0.5), 0.25, 0.0, 0.4),
    'D50': ((0.5, 0.5, 0.5), 0.5, 0.0, 0.4),
    'D75': ((0.5, 0.5, 0.5), 0.75, 0.0, 0.4),
    'D100': ((0.5, 0.5, 0.5), 1.0, 0.0, 0.4),
    'White D50': ((1.0, 1.0, 1.0), 0.5, 0.0, 0.4),
    'S25': ((0.5, 0.5, 0.5), 0.5, 0.25, 0.4),
    'S50': ((0.5, 0.5, 0.5), 0.5, 0.5, 0.4),
    'S100': ((0.5, 0.5, 0.5), 0.5, 1.0, 0.4),
    'S50 G10': ((0.5, 0.5, 0.5), 0.5, 0.5, 0.1),
    'S50 G80': ((0.5, 0.5, 0.5), 0.5, 0.5, 0.8),
    'Matte': ((0.5, 0.5, 0.5), 1.0, 0.0, 0.4),
    'Glossy': ((0.5, 0.5, 0.5), 0.5, 0.5, 0.4),
    'Red Armor': ((0.576, 0.188, 0.165), 0.72, 0.35, 0.1),
}


ROOM_SURFACES = {
    'Room Grey': ((0.5, 0.5, 0.5), 1.0, 0.0, 0.4),
    'Room Red': ((0.8, 0.1, 0.1), 1.0, 0.0, 0.4),
}
WALL_Z, FLOOR_Y = 1.5, -2.2
# sample points for compare_std_test.py: (label, LightWave x, y, z)
ROOM_SAMPLES = [
    ('wall red', -3.3, 1.9, WALL_Z), ('wall grey', 3.3, 1.9, WALL_Z),
    ('wall red low', -3.3, -1.6, WALL_Z), ('wall grey low', 3.3, -1.6, WALL_Z),
] + [(f'floor x={x:+.1f} z={z:+.1f}', x, FLOOR_Y, z)
     for z in (1.0, 0.3, -0.5) for x in (-2.0, 0.0, 2.0)]


def _ch(cid, data):
    d = cid + struct.pack('>I', len(data)) + data
    return d + (b'\0' if len(data) & 1 else b'')


def _sub(cid, data):
    d = cid + struct.pack('>H', len(data)) + data
    return d + (b'\0' if len(data) & 1 else b'')


def _s0(s):
    b = s.encode() + b'\0'
    return b + (b'\0' if len(b) & 1 else b'')


def _vx(i):
    return struct.pack('>H', i) if i < 0xFF00 else struct.pack('>I', i | 0xFF000000)


def geometry():
    """Points, polygons (LightWave order: clockwise seen from outside) and
    the surface index of each polygon."""
    names = list(SURFACES)
    pts, polys, tags = [], [], []

    def add(p):
        pts.append(p)
        return len(pts) - 1

    for y, row in ROWS:
        for x, name in row:
            a = PANEL
            # facing the camera (-Z): top-left, top-right, bottom-right, bottom-left
            idx = [add((x - a, y + a, 0.0)), add((x + a, y + a, 0.0)),
                   add((x + a, y - a, 0.0)), add((x - a, y - a, 0.0))]
            polys.append(idx)
            tags.append(names.index(name))
    nu, nv, r = 48, 24, 0.55
    for cx, cy, name in SPHERES:
        grid = {}
        for j in range(nv + 1):
            th = math.pi * j / nv
            for i in range(nu):
                ph = 2 * math.pi * i / nu
                if j in (0, nv) and i:
                    grid[(i, j)] = grid[(0, j)]
                    continue
                grid[(i, j)] = add((cx + r * math.sin(th) * math.cos(ph),
                                    cy + r * math.cos(th),
                                    r * math.sin(th) * math.sin(ph)))
        for j in range(nv):
            for i in range(nu):
                q = [grid[(i, j)], grid[((i + 1) % nu, j)],
                     grid[((i + 1) % nu, j + 1)], grid[(i, j + 1)]]
                q = list(dict.fromkeys(q))               # poles: triangles
                # outward winding: cross(v1-v0, v2-v0) . (centroid - centre) > 0
                p = [pts[k] for k in q]
                e1 = [p[1][k] - p[0][k] for k in range(3)]
                e2 = [p[2][k] - p[0][k] for k in range(3)]
                n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
                     e1[0] * e2[1] - e1[1] * e2[0])
                c = [sum(v[k] for v in p) / len(p) for k in range(3)]
                out = (c[0] - cx, c[1] - cy, c[2])
                if sum(n[k] * out[k] for k in range(3)) < 0:
                    q = q[::-1]
                polys.append(q)
                tags.append(names.index(name))
    return names, pts, polys, tags


def write_lwo(path):
    names, pts, polys, tags = geometry()
    body = _ch(b'TAGS', b''.join(_s0(n) for n in names))
    body += _ch(b'LAYR', struct.pack('>HH', 0, 0) + struct.pack('>fff', 0, 0, 0) + _s0('Calibration'))
    body += _ch(b'PNTS', b''.join(struct.pack('>fff', *p) for p in pts))
    body += _ch(b'POLS', b'FACE' + b''.join(
        struct.pack('>H', len(q)) + b''.join(_vx(i) for i in q) for q in polys))
    body += _ch(b'PTAG', b'SURF' + b''.join(_vx(i) + struct.pack('>H', t)
                                            for i, t in enumerate(tags)))
    for name in names:
        col, diff, spec, glos = SURFACES[name]
        s = _s0(name) + _s0('')
        s += _sub(b'COLR', struct.pack('>fff', *col) + _vx(0))
        s += _sub(b'DIFF', struct.pack('>f', diff) + _vx(0))
        s += _sub(b'SPEC', struct.pack('>f', spec) + _vx(0))
        s += _sub(b'GLOS', struct.pack('>f', glos) + _vx(0))
        s += _sub(b'SMAN', struct.pack('>f', math.radians(89)))
        body += _ch(b'SURF', s)
    data = b'LWO2' + body
    with open(path, 'wb') as f:
        f.write(b'FORM' + struct.pack('>I', len(data)) + data)


def write_room(path):
    names = list(ROOM_SURFACES)
    pts, polys, tags = [], [], []

    def quad(corners, surf):
        base = len(pts)
        pts.extend(corners)
        polys.append([base, base + 1, base + 2, base + 3])
        tags.append(names.index(surf))

    top, x0, x1 = 2.6, -4.5, 4.5
    # back wall facing the camera (-Z), seen order: TL, TR, BR, BL
    quad([(x0, top, WALL_Z), (0, top, WALL_Z), (0, FLOOR_Y, WALL_Z), (x0, FLOOR_Y, WALL_Z)], 'Room Red')
    quad([(0, top, WALL_Z), (x1, top, WALL_Z), (x1, FLOOR_Y, WALL_Z), (0, FLOOR_Y, WALL_Z)], 'Room Grey')
    # floor facing up (+Y)
    quad([(x0, FLOOR_Y, -4.0), (x0, FLOOR_Y, WALL_Z), (x1, FLOOR_Y, WALL_Z), (x1, FLOOR_Y, -4.0)], 'Room Grey')
    body = _ch(b'TAGS', b''.join(_s0(n) for n in names))
    body += _ch(b'LAYR', struct.pack('>HH', 0, 0) + struct.pack('>fff', 0, 0, 0) + _s0('Room'))
    body += _ch(b'PNTS', b''.join(struct.pack('>fff', *p) for p in pts))
    body += _ch(b'POLS', b'FACE' + b''.join(
        struct.pack('>H', len(q)) + b''.join(_vx(i) for i in q) for q in polys))
    body += _ch(b'PTAG', b'SURF' + b''.join(_vx(i) + struct.pack('>H', t)
                                            for i, t in enumerate(tags)))
    for name in names:
        col, diff, spec, glos = ROOM_SURFACES[name]
        s = _s0(name) + _s0('')
        s += _sub(b'COLR', struct.pack('>fff', *col) + _vx(0))
        s += _sub(b'DIFF', struct.pack('>f', diff) + _vx(0))
        s += _sub(b'SPEC', struct.pack('>f', spec) + _vx(0))
        s += _sub(b'GLOS', struct.pack('>f', glos) + _vx(0))
        body += _ch(b'SURF', s)
    data = b'LWO2' + body
    with open(path, 'wb') as f:
        f.write(b'FORM' + struct.pack('>I', len(data)) + data)


def _env(vals):
    out = []
    for c, v in enumerate(vals):
        out.append(f'Channel {c}\n{{ Envelope\n  1\n  Key {v} 0 0 0 0 0 0 0 0\n  Behaviors 1 1\n}}')
    return '\n'.join(out)


def scene(light):
    cam = (0, -0.05, -10)
    if light in ('distant', 'spec', 'gi'):
        lamp = f"""AddLight 20000000
LightName Distant
LightMotion
NumChannels 9
{_env([0, 0, -10, 0, 0, 0, 1, 1, 1])}
LightColor 1 1 1
LightIntensity {dict(distant=1, spec=0.2, gi=0.5)[light]}
LightType 0
ShadowType 0"""
    else:
        lamp = f"""AddLight 20000000
LightName Spot
LightMotion
NumChannels 9
{_env([cam[0], cam[1], cam[2], 0, 0, 0, 1, 1, 1])}
LightColor 1 1 1
LightIntensity 3.14
LightType 2
LightFalloffType 0
LightConeAngle 45
LightEdgeAngle 5
ShadowType 0"""
    room = '' if light != 'gi' else f"""
LoadObjectLayer 1 10000001 Objects/stdtest_room.lwo
ShowObject 6 7
ObjectMotion
NumChannels 9
{_env([0, 0, 0, 0, 0, 0, 1, 1, 1])}
"""
    radiosity = 'EnableRadiosity 0' if light != 'gi' else '''EnableRadiosity 1
RadiosityType 1
RadiosityInterpolated 0
RadiosityIntensity 1
DiffuseBounces 2
RadiosityDirectionalRays 0
RadiosityUseGradients 0
RadiosityUseBehindTest 1
RadiosityRays 256
RayTracingEffects 0'''
    cs = '\n'.join(f'ColorSpace{k} "Linear" "none"' for k in (
        'Viewer', 'SurfaceColor', 'LightColor', 'PaletteFiles', '8BitFiles',
        'FloatFiles', 'Alpha', 'Output', 'OutputAlpha'))
    return f"""LWSC
5

FirstFrame 0
LastFrame 0
FrameStep 1
PreviewFirstFrame 0
PreviewLastFrame 0
PreviewFrameStep 1
CurrentFrame 0
FramesPerSecond 30

LoadObjectLayer 1 10000000 Objects/stdtest.lwo
ShowObject 6 7
ObjectMotion
NumChannels 9
{_env([0, 0, 0, 0, 0, 0, 1, 1, 1])}
{room}
{lamp}

AddCamera 30000000
CameraName Camera
ShowCamera 1 7
CameraMotion
NumChannels 9
{_env([cam[0], cam[1], cam[2], 0, 0, 0, 1, 1, 1])}
ZoomFactor 4.2
FrameSize 1200 700
PixelAspect 1
ApertureHeight 0.015

{radiosity}
SolidBackdrop 1
BackdropColor 0 0 0
{cs}
"""


def main():
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'stdtest')
    for d in ('Objects', 'Scenes'):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    write_lwo(os.path.join(root, 'Objects', 'stdtest.lwo'))
    write_room(os.path.join(root, 'Objects', 'stdtest_room.lwo'))
    for light in ('distant', 'spot', 'spec', 'gi'):
        with open(os.path.join(root, 'Scenes', f'stdtest_{light}.lws'), 'w', newline='\r\n') as f:
            f.write(scene(light))
    print(root)


if __name__ == '__main__':
    main()
