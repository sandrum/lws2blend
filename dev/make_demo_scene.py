"""Write an original demo scene (a small toy robot with props) for showing
the importer: render it in LightWave, import it into Blender, compare.

    python dev/make_demo_scene.py OUT_DIR

writes

    OUT_DIR/Objects/demo_robot.lwo   robot, one layer per moving part
    OUT_DIR/Objects/demo_props.lwo   studio sweep, tiled mat, ball, block, ring
    OUT_DIR/Images/demo_tiles.png    floor tiles (needs Pillow)
    OUT_DIR/Scenes/demo_robot.lws    1920 x 1080, 60 frames, posed at frame 24

What it exercises:

* multi-layer object with pivots and a parent hierarchy (body > head,
  arms > forearms), animated with TCB envelopes (a wave and a head turn)
* classic (LWO2) surfaces: colour, diffuse, specular, glossiness,
  luminosity (eyes), smoothing angle
* subpatches (antenna ball and the ring) at the scene's subpatch level
* a planar image map on the floor
* spot light with ray-traced shadows, a fill and a rim light
* Monte Carlo radiosity with one bounce, linear colour space
"""
import math
import os
import struct
import sys

# ------------------------------------------------------------------ IFF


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


def _lin(c):
    """sRGB 0..1 -> linear (the scene uses linear colour space)."""
    return tuple(round(x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4, 4) for x in c)


# name: (sRGB colour, diffuse, specular, glossiness, luminosity)
SURFACES = {
    'Robot Orange': ((0.96, 0.46, 0.12), 0.85, 0.35, 0.40, 0.0),
    'Robot White': ((0.92, 0.92, 0.90), 0.85, 0.25, 0.35, 0.0),
    'Robot Dark': ((0.13, 0.14, 0.17), 0.80, 0.45, 0.50, 0.0),
    'Joint Metal': ((0.62, 0.64, 0.68), 0.60, 0.50, 0.50, 0.0),
    'Eye Glow': ((0.35, 0.92, 1.00), 0.20, 0.00, 0.40, 1.0),
    'Antenna Red': ((0.92, 0.12, 0.10), 0.80, 0.50, 0.50, 0.0),
    'Ball Blue': ((0.15, 0.40, 0.92), 0.75, 0.50, 0.55, 0.0),
    'Block Yellow': ((1.00, 0.78, 0.15), 0.85, 0.30, 0.35, 0.0),
    'Ring Teal': ((0.08, 0.70, 0.62), 0.80, 0.45, 0.50, 0.0),
    'Floor': ((1.00, 1.00, 1.00), 0.90, 0.10, 0.20, 0.0),
    'Studio': ((0.55, 0.58, 0.64), 0.90, 0.00, 0.20, 0.0),
}
FLOOR_IMAGE = 'Images/demo_tiles.png'


# ------------------------------------------------------------------ geometry

class Layer:
    def __init__(self, name, pivot=(0.0, 0.0, 0.0), parent=None):
        self.name, self.pivot, self.parent = name, pivot, parent
        self.pts, self.faces, self.subd = [], [], []      # polys: (idx, surf)
        self._key = {}

    def point(self, p):
        k = tuple(round(v, 5) for v in p)
        if k not in self._key:
            self._key[k] = len(self.pts)
            self.pts.append(tuple(float(v) for v in p))
        return self._key[k]

    def poly(self, ps, surf, centre, subd=False):
        """ps: positions; wound so the normal points away from centre."""
        idx = list(dict.fromkeys(self.point(p) for p in ps))
        if len(idx) < 3:
            return
        p = [self.pts[i] for i in idx]
        e1 = [p[1][k] - p[0][k] for k in range(3)]
        e2 = [p[2][k] - p[0][k] for k in range(3)]
        n = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
             e1[0] * e2[1] - e1[1] * e2[0])
        c = [sum(v[k] for v in p) / len(p) for k in range(3)]
        out = centre(c) if callable(centre) else [c[k] - centre[k] for k in range(3)]
        if sum(n[k] * out[k] for k in range(3)) < 0:
            idx = idx[::-1]
        (self.subd if subd else self.faces).append((idx, surf))


def rounded_box(L, c, size, r, surf, n=6):
    h = [s / 2 for s in size]
    inner = [max(hh - r, 0.0) for hh in h]

    def mapped(q):
        i = [max(-inner[k], min(inner[k], q[k])) for k in range(3)]
        d = [q[k] - i[k] for k in range(3)]
        ln = math.sqrt(sum(x * x for x in d)) or 1.0
        return tuple(c[k] + i[k] + r * d[k] / ln for k in range(3))

    for ax in range(3):
        for sgn in (-1, 1):
            u, v = [k for k in range(3) if k != ax]
            grid = {}
            for a in range(n + 1):
                for b in range(n + 1):
                    q = [0.0, 0.0, 0.0]
                    q[ax] = sgn * h[ax]
                    q[u] = (-1 + 2 * a / n) * h[u]
                    q[v] = (-1 + 2 * b / n) * h[v]
                    grid[a, b] = mapped(q)
            for a in range(n):
                for b in range(n):
                    L.poly([grid[a, b], grid[a + 1, b], grid[a + 1, b + 1], grid[a, b + 1]],
                           surf, c)


def sphere(L, c, r, surf, nu=32, nv=16):
    g = {}
    for j in range(nv + 1):
        th = math.pi * j / nv
        for i in range(nu):
            ph = 2 * math.pi * i / nu
            g[i, j] = (c[0] + r * math.sin(th) * math.cos(ph), c[1] + r * math.cos(th),
                       c[2] + r * math.sin(th) * math.sin(ph))
    for j in range(nv):
        for i in range(nu):
            L.poly([g[i, j], g[(i + 1) % nu, j], g[(i + 1) % nu, j + 1], g[i, j + 1]], surf, c)


def cylinder(L, a, b, r, surf, seg=24):
    """Capped cylinder from a to b (vertical axis only: same x and z)."""
    ring = lambda y: [(a[0] + r * math.cos(2 * math.pi * i / seg), y,
                       a[2] + r * math.sin(2 * math.pi * i / seg)) for i in range(seg)]
    lo, hi = ring(min(a[1], b[1])), ring(max(a[1], b[1]))
    mid = (a[0], (a[1] + b[1]) / 2, a[2])
    axis = lambda p: (p[0] - mid[0], 0.0, p[2] - mid[2])
    for i in range(seg):
        j = (i + 1) % seg
        L.poly([lo[i], lo[j], hi[j], hi[i]], surf, axis)
    L.poly(lo, surf, mid)
    L.poly(hi, surf, mid)


def cage_cube(L, c, h, surf):
    """Subpatch cage: a cube that smooths into a ball."""
    for ax in range(3):
        for sgn in (-1, 1):
            u, v = [k for k in range(3) if k != ax]
            q = []
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = list(c)
                p[ax] += sgn * h
                p[u] += a * h
                p[v] += b * h
                q.append(tuple(p))
            L.poly(q, surf, c, subd=True)


def cage_torus(L, c, R, r, surf, nu=8, nv=6):
    """Subpatch cage for a ring lying flat (axis Y)."""
    g = {}
    for i in range(nu):
        ph = 2 * math.pi * i / nu
        for j in range(nv):
            th = 2 * math.pi * j / nv
            rr = R + r * math.cos(th)
            g[i, j] = (c[0] + rr * math.cos(ph), c[1] + r * math.sin(th), c[2] + rr * math.sin(ph))

    def tube(p):
        ph = math.atan2(p[2] - c[2], p[0] - c[0])
        k = (c[0] + R * math.cos(ph), c[1], c[2] + R * math.sin(ph))
        return [p[0] - k[0], p[1] - k[1], p[2] - k[2]]

    for i in range(nu):
        for j in range(nv):
            i1, j1 = (i + 1) % nu, (j + 1) % nv
            L.poly([g[i, j], g[i1, j], g[i1, j1], g[i, j1]], surf, tube, subd=True)


def robot_layers():
    body = Layer('Body', pivot=(0.0, 0.78, 0.0))
    rounded_box(body, (0, 1.25, 0), (1.1, 1.0, 0.8), 0.18, 'Robot Orange')
    rounded_box(body, (0, 1.33, -0.37), (0.62, 0.42, 0.1), 0.04, 'Robot Dark')
    sphere(body, (-0.14, 1.40, -0.43), 0.05, 'Eye Glow', 16, 8)
    sphere(body, (0.0, 1.40, -0.43), 0.05, 'Antenna Red', 16, 8)
    sphere(body, (0.14, 1.40, -0.43), 0.05, 'Ball Blue', 16, 8)
    for x in (-0.28, 0.28):                                    # legs and feet
        cylinder(body, (x, 0.30, 0), (x, 0.80, 0), 0.12, 'Robot White')
        sphere(body, (x, 0.78, 0), 0.15, 'Joint Metal')
        rounded_box(body, (x, 0.13, -0.07), (0.34, 0.26, 0.52), 0.08, 'Robot Orange')

    head = Layer('Head', pivot=(0.0, 1.78, 0.0), parent='Body')
    cylinder(head, (0, 1.72, 0), (0, 1.88, 0), 0.12, 'Joint Metal')
    rounded_box(head, (0, 2.13, 0), (0.86, 0.62, 0.70), 0.2, 'Robot White')
    rounded_box(head, (0, 2.15, -0.32), (0.64, 0.27, 0.1), 0.07, 'Robot Dark')
    for x in (-0.15, 0.15):
        sphere(head, (x, 2.15, -0.38), 0.065, 'Eye Glow', 20, 10)
    cylinder(head, (0.22, 2.40, 0.05), (0.22, 2.72, 0.05), 0.025, 'Joint Metal', 12)
    cage_cube(head, (0.22, 2.78, 0.05), 0.075, 'Antenna Red')

    layers = [body, head]
    for side, x in (('L', -1), ('R', 1)):
        sx = 0.70 * x
        arm = Layer(f'Arm {side}', pivot=(sx, 1.55, 0.0), parent='Body')
        sphere(arm, (sx, 1.55, 0), 0.15, 'Joint Metal')
        cylinder(arm, (sx, 1.08, 0), (sx, 1.50, 0), 0.10, 'Robot White')
        fore = Layer(f'Forearm {side}', pivot=(sx, 1.05, 0.0), parent=f'Arm {side}')
        sphere(fore, (sx, 1.05, 0), 0.11, 'Joint Metal')
        cylinder(fore, (sx, 0.70, 0), (sx, 1.02, 0), 0.09, 'Robot Orange')
        rounded_box(fore, (sx, 0.58, 0), (0.2, 0.2, 0.2), 0.06, 'Robot Dark')
        layers += [arm, fore]
    return layers


def props_layers():
    floor = Layer('Floor')
    m = 2.6                                      # tiled mat
    floor.poly([(-m, 0.004, -m), (m, 0.004, -m), (m, 0.004, m), (-m, 0.004, m)], 'Floor',
               (0, -1, 0))
    studio = Layer('Studio')                     # floor sweeping up into a wall
    w, z0, R, top, seg = 14.0, 2.5, 3.0, 9.0, 12
    prof = [(-12.0, 0.0), (z0, 0.0)]
    prof += [(z0 + R * math.sin(math.pi / 2 * k / seg), R - R * math.cos(math.pi / 2 * k / seg))
             for k in range(1, seg + 1)]
    prof += [(z0 + R, top)]
    for (za, ya), (zb, yb) in zip(prof, prof[1:]):
        studio.poly([(-w, ya, za), (w, ya, za), (w, yb, zb), (-w, yb, zb)], 'Studio',
                    lambda c: (0.0, R - c[1] if c[2] > z0 else 1.0,
                               -(c[2] - z0) if c[2] > z0 else 0.0))
    ball = Layer('Ball', pivot=(-1.55, 0.38, -0.45))
    sphere(ball, (-1.55, 0.38, -0.45), 0.38, 'Ball Blue', 48, 24)
    block = Layer('Block', pivot=(1.55, 0.0, 0.55))
    rounded_box(block, (1.55, 0.3, 0.55), (0.6, 0.6, 0.6), 0.07, 'Block Yellow')
    ring = Layer('Ring', pivot=(1.15, 0.0, -0.95))
    cage_torus(ring, (1.15, 0.13, -0.95), 0.32, 0.12, 'Ring Teal')
    return [studio, floor, ball, block, ring]


# ------------------------------------------------------------------ LWO2

def _surf(name, clip=None):
    col, diff, spec, glos, lumi = SURFACES[name]
    s = _s0(name) + _s0('')
    s += _sub(b'COLR', struct.pack('>fff', *_lin(col)) + _vx(0))
    s += _sub(b'DIFF', struct.pack('>f', diff) + _vx(0))
    s += _sub(b'LUMI', struct.pack('>f', lumi) + _vx(0))
    s += _sub(b'SPEC', struct.pack('>f', spec) + _vx(0))
    s += _sub(b'GLOS', struct.pack('>f', glos) + _vx(0))
    s += _sub(b'SMAN', struct.pack('>f', math.radians(89)))
    if clip is not None:
        hdr = _s0('\x80') + _sub(b'CHAN', b'COLR')
        hdr += _sub(b'OPAC', struct.pack('>Hf', 0, 1.0) + _vx(0))
        hdr += _sub(b'ENAB', struct.pack('>H', 1))
        hdr += _sub(b'NEGA', struct.pack('>H', 0))
        tm = _sub(b'CNTR', struct.pack('>fff', 0, 0, 0) + _vx(0))
        tm += _sub(b'SIZE', struct.pack('>fff', 2, 2, 2) + _vx(0))
        tm += _sub(b'ROTA', struct.pack('>fff', 0, 0, 0) + _vx(0))
        tm += _sub(b'FALL', struct.pack('>H', 0) + struct.pack('>fff', 0, 0, 0) + _vx(0))
        tm += _sub(b'OREF', _s0('(none)'))
        tm += _sub(b'CSYS', struct.pack('>H', 0))
        blk = _sub(b'IMAP', hdr) + _sub(b'TMAP', tm)
        blk += _sub(b'PROJ', struct.pack('>H', 0))            # planar
        blk += _sub(b'AXIS', struct.pack('>H', 1))            # Y
        blk += _sub(b'IMAG', _vx(clip))
        blk += _sub(b'WRAP', struct.pack('>HH', 1, 1))        # repeat
        blk += _sub(b'WRPW', struct.pack('>f', 1) + _vx(0))
        blk += _sub(b'WRPH', struct.pack('>f', 1) + _vx(0))
        blk += _sub(b'AAST', struct.pack('>Hf', 1, 1.0))
        blk += _sub(b'PIXB', struct.pack('>H', 1))
        s += _sub(b'BLOK', blk)
    return _ch(b'SURF', s)


def write_lwo(path, layers, image=None):
    names = sorted({s for L in layers for _, s in L.faces + L.subd})
    body = _ch(b'TAGS', b''.join(_s0(n) for n in names))
    if image:
        stil = _sub(b'STIL', _s0(image))
        body += _ch(b'CLIP', struct.pack('>I', 1) + stil)
    for n, L in enumerate(layers):
        parent = [k for k, P in enumerate(layers) if P.name == L.parent]
        lay = struct.pack('>HH', n, 0) + struct.pack('>fff', *L.pivot) + _s0(L.name)
        if parent:
            lay += struct.pack('>H', parent[0])
        body += _ch(b'LAYR', lay)
        body += _ch(b'PNTS', b''.join(struct.pack('>fff', *p) for p in L.pts))
        for kind, polys in ((b'FACE', L.faces), (b'SUBD', L.subd)):
            if not polys:
                continue
            body += _ch(b'POLS', kind + b''.join(
                struct.pack('>H', len(q)) + b''.join(_vx(i) for i in q) for q, _ in polys))
            body += _ch(b'PTAG', b'SURF' + b''.join(
                _vx(i) + struct.pack('>H', names.index(s)) for i, (_, s) in enumerate(polys)))
    for name in names:
        body += _surf(name, 1 if (image and name == 'Floor') else None)
    data = b'LWO2' + body
    with open(path, 'wb') as f:
        f.write(b'FORM' + struct.pack('>I', len(data)) + data)


def write_tiles(path, n=512, cells=8):
    from PIL import Image, ImageDraw
    im = Image.new('RGB', (n, n))
    d = ImageDraw.Draw(im)
    c = n // cells
    for i in range(cells):
        for j in range(cells):
            col = (200, 196, 188) if (i + j) % 2 else (150, 146, 140)
            d.rectangle([i * c, j * c, (i + 1) * c - 1, (j + 1) * c - 1], fill=col)
    for k in range(cells + 1):                      # grout lines
        d.line([(k * c, 0), (k * c, n)], fill=(110, 106, 100), width=3)
        d.line([(0, k * c), (n, k * c)], fill=(110, 106, 100), width=3)
    im.save(path)


# ------------------------------------------------------------------ LWS

def _env(vals, keys=None):
    """keys: {channel: [(frame, value)]} for animated channels (TCB)."""
    out = []
    for c, v in enumerate(vals):
        ks = (keys or {}).get(c) or [(0, v)]
        body = '\n'.join(f'  Key {val} {fr / 30:.6f} 0 0 0 0 0 0 0' for fr, val in ks)
        out.append(f'Channel {c}\n{{ Envelope\n  {len(ks)}\n{body}\n  Behaviors 1 1\n}}')
    return '\n'.join(out)


def _look(frm, at):
    dx, dy, dz = (at[k] - frm[k] for k in range(3))
    h = math.atan2(dx, dz)
    p = math.atan2(-dy, math.hypot(dx, dz))
    return h, p


def _item(kind, idx, path, layer_no, name, pivot, parent_id, keys=None, rot=(0, 0, 0)):
    lines = [f'LoadObjectLayer {layer_no} {idx} {path}', 'ShowObject 6 7', 'ObjectMotion',
             'NumChannels 9', _env([pivot[0], pivot[1], pivot[2], *rot, 1, 1, 1], keys),
             f'PivotPosition {pivot[0]} {pivot[1]} {pivot[2]}']
    if parent_id:
        lines.append(f'ParentItem {parent_id}')
    lines += ['SubPatchLevel 3 3', 'ShadowOptions 7', '']
    return '\n'.join(lines)


def scene(robot, props):
    r = math.radians
    wave = {5: [(0, r(125)), (12, r(145)), (24, r(125)), (36, r(145)), (48, r(125)), (60, r(145))]}
    fore = {5: [(0, r(15)), (12, r(-15)), (24, r(15)), (36, r(-15)), (48, r(15)), (60, r(-15))]}
    head = {3: [(0, r(0)), (24, r(-18)), (60, r(-10))], 4: [(0, 0.0), (24, r(-6)), (60, r(-4))]}
    anim = {'Arm R': wave, 'Forearm R': fore, 'Head': head}
    rest = {'Arm L': (0, 0, r(-10)), 'Forearm L': (0, r(-25), 0)}

    items, ids = [], {}
    n = 0
    for path, layers in (('Objects/demo_robot.lwo', robot), ('Objects/demo_props.lwo', props)):
        for k, L in enumerate(layers):
            ids[L.name] = f'1{n:07X}'
            rot = rest.get(L.name, (r(28), 0, 0) if L.name == 'Block' else (0, 0, 0))
            items.append(_item('obj', ids[L.name], path, k + 1, L.name, L.pivot,
                               ids.get(L.parent), anim.get(L.name), rot))
            n += 1

    def light(i, name, typ, pos, at, inten, col, shadow, cone=None):
        h, p = _look(pos, at)
        s = [f'AddLight 2{i:07X}', f'LightName {name}', 'ShowLight 1 -1 1 1 1', 'LightMotion',
             'NumChannels 9', _env([*pos, h, p, 0, 1, 1, 1]),
             f'LightColor {" ".join(str(x) for x in _lin(col))}', f'LightIntensity {inten}',
             f'LightType {typ}', 'LightFalloffType 0']
        if cone:
            s += [f'LightConeAngle {cone}', 'LightEdgeAngle 8']
        s += [f'ShadowType {1 if shadow else 0}', '']
        return '\n'.join(s)

    lights = [
        light(0, 'Key', 2, (-4.0, 6.0, -4.5), (0, 1.0, 0), 1.1, (1.0, 0.96, 0.9), True, 30),
        light(1, 'Fill', 0, (5.0, 2.5, -3.0), (0, 1.0, 0), 0.35, (0.8, 0.88, 1.0), False),
        light(2, 'Rim', 0, (2.0, 4.5, 5.0), (0, 1.2, 0), 0.9, (1.0, 1.0, 1.0), True),
    ]
    cam = (1.7, 2.0, -6.0)
    ch, cp = _look(cam, (-0.05, 1.05, 0))
    cs = '\n'.join(f'ColorSpace{k} "Linear" "none"' for k in (
        'Viewer', 'SurfaceColor', 'LightColor', 'PaletteFiles', '8BitFiles',
        'FloatFiles', 'Alpha', 'Output', 'OutputAlpha'))
    return f"""LWSC
5

FirstFrame 0
LastFrame 60
FrameStep 1
PreviewFirstFrame 0
PreviewLastFrame 60
PreviewFrameStep 1
CurrentFrame 24
FramesPerSecond 30

{chr(10).join(items)}
AmbientColor 1 1 1
AmbientIntensity 0

{chr(10).join(lights)}
AddCamera 30000000
CameraName Camera
ShowCamera 1 7
CameraMotion
NumChannels 9
{_env([*cam, ch, cp, 0, 1, 1, 1])}
ZoomFactor 3.2
FrameSize 1920 1080
PixelAspect 1
ApertureHeight 0.015

EnableRadiosity 1
RadiosityType 1
RadiosityInterpolated 0
RadiosityIntensity 1
DiffuseBounces 1
RadiosityDirectionalRays 0
RadiosityUseGradients 0
RadiosityUseBehindTest 1
RadiosityRays 128
SolidBackdrop 1
BackdropColor {" ".join(str(x) for x in _lin((0.20, 0.23, 0.30)))}
{cs}
"""


def main():
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'demo')
    for d in ('Objects', 'Scenes', 'Images'):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    robot, props = robot_layers(), props_layers()
    write_lwo(os.path.join(root, 'Objects', 'demo_robot.lwo'), robot)
    write_lwo(os.path.join(root, 'Objects', 'demo_props.lwo'), props, FLOOR_IMAGE)
    write_tiles(os.path.join(root, 'Images', 'demo_tiles.png'))
    with open(os.path.join(root, 'Scenes', 'demo_robot.lws'), 'w', newline='\r\n') as f:
        f.write(scene(robot, props))
    print(root)


if __name__ == '__main__':
    main()
