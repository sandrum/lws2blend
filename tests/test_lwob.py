"""LightWave 5 objects (LWOB), Amiga IFF images and Amiga paths."""
import math
import struct

from conftest import load

lwob = load('lwob')
lwo3 = load('lwo3')
ilbm = load('ilbm')
content = load('content')


def chunk(cid, data, size=4):
    fmt = '>I' if size == 4 else '>H'
    out = cid + struct.pack(fmt, len(data)) + data
    return out + (b'\0' if len(data) & 1 else b'')


def s0(text):
    b = text.encode() + b'\0'
    return b + (b'\0' if len(b) & 1 else b'')


def form(kind, body):
    data = kind + body
    return b'FORM' + struct.pack('>I', len(data)) + data


def make_lwob():
    pts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.5, 0.5, 0)]
    pnts = b''.join(struct.pack('>fff', *p) for p in pts)
    srfs = s0('Paint') + s0('Decal')
    # a quad on surface 1 carrying one detail triangle on surface 2
    pols = struct.pack('>H4Hh', 4, 0, 1, 2, 3, -1) + struct.pack('>h', 1) \
        + struct.pack('>H3Hh', 3, 0, 1, 4, 2)
    pchs = struct.pack('>H3Hh', 3, 1, 2, 4, 1)
    paint = s0('Paint') + chunk(b'COLR', bytes([255, 128, 0, 0]), 2) \
        + chunk(b'FLAG', struct.pack('>H', 4 | 256), 2) \
        + chunk(b'DIFF', struct.pack('>H', 128), 2) \
        + chunk(b'VDIF', struct.pack('>f', 0.75), 2) \
        + chunk(b'SPEC', struct.pack('>H', 64), 2) \
        + chunk(b'GLOS', struct.pack('>H', 256), 2) \
        + chunk(b'SMAN', struct.pack('>f', 0.5), 2) \
        + chunk(b'CTEX', s0('Planar Image Map'), 2) \
        + chunk(b'TFLG', struct.pack('>H', 2), 2) \
        + chunk(b'TSIZ', struct.pack('>fff', 2, 2, 2), 2) \
        + chunk(b'TCTR', struct.pack('>fff', 0, 1, 0), 2) \
        + chunk(b'TIMG', s0('Work:Ship/Images/paint.iff'), 2) \
        + chunk(b'CTEX', s0('Spherical Image Map'), 2) \
        + chunk(b'TIMG', s0('Work:Ship/Images/grid'), 2) \
        + chunk(b'TFP0', struct.pack('>f', 32), 2) \
        + chunk(b'TFP1', struct.pack('>f', 16), 2)
    decal = s0('Decal') + chunk(b'COLR', bytes([0, 0, 0, 0]), 2) \
        + chunk(b'FLAG', struct.pack('>H', 1), 2)
    return form(b'LWOB', chunk(b'PNTS', pnts) + chunk(b'SRFS', srfs) + chunk(b'POLS', pols)
                + chunk(b'PCHS', pchs) + chunk(b'SURF', paint) + chunk(b'SURF', decal))


def test_lwob_geometry(tmp_path):
    p = tmp_path / 'Hull'                      # Amiga objects often have no extension
    p.write_bytes(make_lwob())
    obj = lwo3.read_lwo(str(p))
    assert obj.version == 'LWOB' and obj.tags == ['Paint', 'Decal']
    layer = obj.layers[0]
    assert len(layer.points) == 5
    assert layer.polys == [(0, 1, 2, 3), (0, 1, 4), (1, 2, 4)]
    assert layer.poly_type == ['FACE', 'FACE', 'SUBD']
    assert list(layer.surf_tag) == [0, 1, 0]


def test_lwob_surfaces(tmp_path):
    p = tmp_path / 'hull.lwo'
    p.write_bytes(make_lwob())
    surfs = lwob.read_lwob_surfaces(str(p))
    paint, decal = surfs['Paint'], surfs['Decal']
    assert paint.legacy['COLR'] == (1.0, 128 / 255, 0.0)
    assert paint.legacy['DIFF'] == 0.75                   # VDIF wins over DIFF
    assert paint.legacy['SPEC'] == 0.25
    assert math.isclose(paint.legacy['GLOS'], 0.6)        # 256 = high
    assert paint.smoothing == 0.5 and paint.double_sided
    tex, grid = paint.blocks
    assert grid['projection'] == 2 and grid['repeat'] == (32.0, 16.0)
    assert tex['type'] == 'IMAP' and tex['channel'] == 'Color'
    assert tex['axis'] == 1 and tex['center'] == (0.0, 1.0, 0.0)
    assert tex['image'] == 'Work:Ship/Images/paint.iff'
    assert decal.legacy['LUMI'] == 1.0 and decal.smoothing == 0.0
    assert decal.legacy['DIFF'] == 0.0                    # left out means 0


def ilbm_file(w, h, planes, body, cmap=None, comp=0, camg=None):
    bmhd = struct.pack('>HHhhBBBxHBBhh', w, h, 0, 0, planes, 0, comp, 0, 1, 1, w, h)
    data = chunk(b'BMHD', bmhd)
    if cmap is not None:
        data += chunk(b'CMAP', bytes(cmap))
    if camg is not None:
        data += chunk(b'CAMG', struct.pack('>I', camg))
    return form(b'ILBM', data + chunk(b'BODY', body))


def test_ilbm_indexed():
    # 4 x 1 pixels, 2 planes: colour indices 0, 1, 2, 3
    plane0 = bytes([0b01010000, 0])
    plane1 = bytes([0b00110000, 0])
    cmap = [0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]
    w, h, px = ilbm.decode(ilbm_file(4, 1, 2, plane0 + plane1, cmap))
    assert (w, h) == (4, 1)
    assert px[0, :, :3].tolist() == [[0, 0, 0], [255, 0, 0], [0, 255, 0], [0, 0, 255]]


def test_ilbm_24bit_compressed():
    # 1 x 1 pixel, colour (16, 32, 64): one row of 24 planes, 2 bytes each
    rows = b''
    for p in range(24):
        bit = ((16 | 32 << 8 | 64 << 16) >> p) & 1
        rows += bytes([bit << 7, 0])
    # ByteRun1: literal runs of 2 bytes
    body = b''.join(b'\x01' + rows[i:i + 2] for i in range(0, len(rows), 2))
    w, h, px = ilbm.decode(ilbm_file(1, 1, 24, body, comp=1))
    assert px[0, 0].tolist() == [16, 32, 64, 255]


def test_amiga_paths():
    assert content.is_abs_lw_path('3D:Ship/Objects/Hull')
    assert content.is_abs_lw_path('C:Documents and Settings/x.lwo')
    assert not content.is_abs_lw_path('Objects/x.lwo')
    assert content.path_tails('Work:Ship/Objects/Hull') == \
        ['Ship/Objects/Hull', 'Objects/Hull', 'Hull']


def test_amiga_scene_content_dir(tmp_path):
    lws = load('lws')
    (tmp_path / 'Ship' / 'Objects').mkdir(parents=True)
    (tmp_path / 'Ship' / 'Scenes').mkdir()
    (tmp_path / 'Ship' / 'Objects' / 'Hull').write_bytes(make_lwob())
    scene = tmp_path / 'Ship' / 'Scenes' / 'Flyby'
    scene.write_text('LWSC\n1\n\nLoadObject 3D:Ship/Objects/Hull\nObjectMotion (unnamed)\n'
                     '  9\n  1\n  0 0 0 0 0 0 1 1 1\n  0 0 0 0 0\nEndBehavior 1\n')
    sc = lws.read_lws(str(scene))
    root = content.guess_content_dir(str(scene), sc)
    found = content.ContentResolver(root).resolve(sc.items[0].path)
    assert found == str(tmp_path / 'Ship' / 'Objects' / 'Hull')
