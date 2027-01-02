"""LWO3 node surfaces: combined materials, normal maps, bump, tile sets.

The objects come from dev/make_node_test.py, whose panels were rendered in
LightWave 2019; its brightness values are in LIGHTWAVE below."""
import importlib.util
import json
import os
import sys

import pytest
from conftest import ROOT, load

materials = load('materials')
content = load('content')

_spec = importlib.util.spec_from_file_location(
    'make_node_test', os.path.join(ROOT, 'dev', 'make_node_test.py'))
nt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nt)

SQUARE = [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)]


def write_object(root, nodes, links):
    for d in ('Objects', 'Images'):
        (root / d).mkdir(exist_ok=True)
    path = root / 'Objects' / 'one.lwo'
    nt.write_lwo(str(path), [('S', SQUARE)], [nt.surface('S', nodes, links)])
    return path


def write_tiles(folder, *numbers):
    folder.mkdir(parents=True, exist_ok=True)
    for n in numbers:
        nt.write_png(str(folder / f'arm_Color.{n}.png'), 4, 4, lambda x, y: (200, 100, 50))


TILED = [nt.pbr(), nt.node('Image', file='Images/arm_Color.1001.png', tiled=True)]
TILED_LINKS = [nt.SHADE, (nt.P, 'Color', nt.I, 'Color')]


# ------------------------------------------------- reading, without Blender

def test_reads_tile_set_and_normal_map(tmp_path):
    path = write_object(tmp_path, TILED + [nt.node(
        'NormalMap', file='Images/n.png', amplitude=0.5, flip=(0, 1, 0), uv='Hull')], TILED_LINKS)
    nodes = materials.read_surfaces(str(path))['S'].nodes
    assert nodes[nt.I].image['path'] == 'Images/arm_Color.<UDIM>.png'
    img = nodes[nt.N].image
    assert (img['path'], img['uv'], img['amplitude'], img['flip']) == (
        'Images/n.png', 'Hull', 0.5, (False, True, False))


def test_resolves_tiles(tmp_path):
    write_tiles(tmp_path / 'moved', 1002, 1011)
    (tmp_path / 'moved' / 'arm_Color.1003.png.bak').write_text('')
    r = content.ContentResolver(str(tmp_path))
    tiles = r.resolve_tiles('Images/arm_Color.<UDIM>.png')
    assert sorted(tiles) == [1002, 1011]
    assert r.resolve('Images/arm_Color.<UDIM>.png') == tiles[1002]
    assert r.resolve('Images/other.<UDIM>.png') is None


def test_checker_lists_tile_sets(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    import check_scene
    write_object(tmp_path, TILED, TILED_LINKS)
    (tmp_path / 'Scenes').mkdir()
    scene = tmp_path / 'Scenes' / 's.lws'
    scene.write_text('LWSC\n5\n\nLoadObjectLayer 1 10000000 Objects/one.lwo\n')

    def image():
        rep = check_scene.Checker().check(str(scene), str(tmp_path))
        return next(f for f in rep['files'] if f['kind'] == 'image')
    assert image()['problem'] == 'missing'
    write_tiles(tmp_path / 'Images', 1001)
    assert image()['problem'] is None


# ------------------------------------------------------------- in Blender

bpy = sys.modules.get('bpy')
needs_bpy = pytest.mark.skipif(not hasattr(bpy, 'ops'), reason='needs Blender')


@pytest.fixture(scope='module')
def panels(tmp_path_factory):
    """The panel scene imported: its folder."""
    sys.path.insert(0, ROOT)
    from lightwave_scene_importer import build_blender
    root = tmp_path_factory.mktemp('nodetest')
    nt.write(str(root))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(root / 'Scenes' / 'nodetest.lws'), content_dir=str(root))
    return root


def build(root, nodes, links, **kw):
    """Material and builder for one surface."""
    path = write_object(root, nodes, links)
    b = materials.MaterialBuilder(content.ContentResolver(str(root)), log=lambda *a: None, **kw)
    mat = bpy.data.materials.new('S')
    b.build(mat, materials.read_surfaces(str(path))['S'])
    return mat, b


def surface_input(mat):
    out = next(n for n in mat.node_tree.nodes if n.type == 'OUTPUT_MATERIAL')
    return out.inputs['Surface'].links[0].from_node


def of_type(mat, kind):
    return [n for n in mat.node_tree.nodes if n.type == kind]


@needs_bpy
def test_multiply_and_add_materials(panels):
    mix = surface_input(bpy.data.materials['multiply 40%'])
    assert mix.type == 'MIX_SHADER'
    assert mix.inputs[0].default_value == pytest.approx(0.4)
    assert not mix.inputs[1].links                            # black
    assert mix.inputs[2].links[0].from_node.type == 'BSDF_PRINCIPLED'
    add = surface_input(bpy.data.materials['add'])
    assert add.type == 'ADD_SHADER'
    assert all(i.links for i in add.inputs)


@needs_bpy
def test_multiply_by_unsupported_node_is_not_darkened(tmp_path):
    mat, b = build(tmp_path, [
        nt.pbr(), nt.node('Multiply Material', {'Color': (0.5, 0.5, 0.5)}), nt.node('Mystery')],
        [('Surface', 'Material', nt.M, 'Material'), (nt.M, 'Material', nt.P, 'Material'),
         (nt.M, 'Color', 'Mystery (1)', 'Out')])
    assert surface_input(mat).type == 'BSDF_PRINCIPLED'
    assert 'Mystery' in b.unsupported


@needs_bpy
def test_ambient_reaches_every_added_material(tmp_path):
    second = nt.node('Principled BSDF', {'Color': (1.0, 0.0, 0.0)}, name='P2')
    mat, _ = build(tmp_path, [nt.pbr(), second, nt.node('Add Materials')],
                   [('Surface', 'Material', nt.A, 'Material'), (nt.A, 'A', nt.P, 'Material'),
                    (nt.A, 'B', 'P2', 'Material')], ambient=(0.5, 0.5, 0.5))
    reds = sorted(round(n.inputs['Color'].default_value[0], 3) for n in of_type(mat, 'EMISSION'))
    assert reds == [0.15, 0.5]


@needs_bpy
def test_normal_map(panels):
    mat = bpy.data.materials['normal red 50%']
    nm, = of_type(mat, 'NORMAL_MAP')
    assert nm.uv_map == 'UV'
    assert nm.inputs['Strength'].default_value == pytest.approx(0.5)
    assert nm.outputs[0].links[0].to_node.type == 'BSDF_PRINCIPLED'
    assert of_type(mat, 'TEX_IMAGE')[0].image.colorspace_settings.name == 'Non-Color'


@needs_bpy
def test_missing_normal_map_leaves_the_surface_flat(tmp_path):
    mat, _ = build(tmp_path, [nt.pbr(), nt.node('NormalMap', file='Images/gone.png')],
                   [nt.SHADE, (nt.P, 'Normal', nt.N, 'Normal')])
    assert not of_type(mat, 'BSDF_PRINCIPLED')[0].inputs['Normal'].links


@needs_bpy
def test_bump_distance_follows_the_uv_tile(panels):
    def distance(name):
        bump, = of_type(bpy.data.materials[name], 'BUMP')
        return bump.inputs['Distance'].default_value
    assert distance('bump 2 m') / distance('bump') == pytest.approx(2 ** 0.5, rel=1e-3)
    assert distance('surface bump') == pytest.approx(distance('bump'))


@needs_bpy
def test_tile_set_image(tmp_path):
    write_tiles(tmp_path / 'Images', 1001, 1002, 1011)
    mat, _ = build(tmp_path, TILED, TILED_LINKS)
    image = of_type(mat, 'TEX_IMAGE')[0].image
    assert image.source == 'TILED'
    assert sorted(t.number for t in image.tiles) == [1001, 1002, 1011]
    assert os.path.basename(image.filepath) == 'arm_Color.<UDIM>.png'


@needs_bpy
def test_tile_set_without_its_first_tile(tmp_path):
    write_tiles(tmp_path / 'Images', 1002, 1003)
    mat, _ = build(tmp_path, TILED, TILED_LINKS)
    assert [t.number for t in of_type(mat, 'TEX_IMAGE')[0].image.tiles] == [1002, 1003]


# Brightness next to the plain panel, LightWave 2019.1.5, and how far Blender
# may be off: its diffuse is not LightWave's on surfaces leaning away from the
# light, and "bump 2 m" has one tile size for a 2:1 tile.
LIGHTWAVE = {
    'bump': (1.155, .02), 'bump 2 m': (1.156, .05), 'bump amplitude 2': (1.075, .02),
    'bump height 50%': (1.075, .02), 'bump half ramp': (1.031, .02), 'bump up': (.833, .02),
    'surface bump': (1.156, .02), 'normal red': (.411, .05), 'normal green': (1.140, .03),
    'normal green flipped': (.570, .03), 'normal red 50%': (.739, .03),
    'surface normal': (.411, .05), 'bump and normal': (.434, .1), 'multiply 40%': (.402, .02),
    'add': (2.009, .03), 'occlusion 0.2 m wall': (1.128, .02), 'occlusion wall': (.924, .05)}


def render(root, percent=50):
    """Render the current scene: pixel rows from the top."""
    import numpy as np
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 16
    scene.cycles.use_denoising = False
    scene.render.resolution_percentage = percent
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = str(root / 'blender.png')
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(root / 'blender.png'))
    img.colorspace_settings.name = 'Non-Color'
    w, h = img.size
    return np.array(img.pixels[:]).reshape(h, w, -1)[::-1, :, :3]


@needs_bpy
def test_panels_match_lightwave(panels):
    px = render(panels)
    got = {}
    for name, cx, cy, width, metre in json.loads((panels / 'rects.json').read_text()):
        cx, cy, width, metre = cx / 2, cy / 2, width / 2, metre / 2
        got[name] = px[int(cy - .3 * metre):int(cy + .3 * metre),
                       int(cx - .35 * width):int(cx + .35 * width)].mean()
    off = {n: round(float(got[n] / got['plain']), 3) for n, (want, tol) in LIGHTWAVE.items()
           if abs(got[n] / got['plain'] - want) > tol}
    assert not off


# LightWave 2019's renders of the other panel sets, read at five points each
with open(os.path.join(ROOT, 'tests', 'fixtures', 'lightwave_pictures.json')) as _f:
    PICTURES = json.load(_f)


@needs_bpy
@pytest.mark.parametrize('kind', PICTURES)
def test_pictures_match_lightwave(kind, tmp_path):
    """Opacity, backgrounds, blending, Vec Mul and every projection, for
    nodes and for the classic layers of LWO2 and LWOB objects."""
    from lightwave_scene_importer import build_blender
    make, version = nt.SETS[kind]
    nt.write(str(tmp_path), make(), version)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(tmp_path / 'Scenes' / 'nodetest.lws'), content_dir=str(tmp_path))
    got = nt.read_panels(render(tmp_path, 100), json.loads((tmp_path / 'rects.json').read_text()))
    off = {name: round(worst, 3) for name, spots in PICTURES[kind].items()
           if (worst := max(abs(a - b) for p, q in zip(spots, got[name])
                            for a, b in zip(p, q))) > 0.035}
    assert not off


@needs_bpy
def test_vec_mul_by_unsupported_node_keeps_the_picture(tmp_path):
    mat, b = build(tmp_path, [nt.pbr(), nt.node('Vec Mul'), nt.node('Mystery'),
                              nt.node('Image', file='Images/c.png')],
                   [nt.SHADE, (nt.P, 'Color', 'Vec Mul (1)', 'Result'),
                    ('Vec Mul (1)', 'A', nt.I, 'Color'), ('Vec Mul (1)', 'B', 'Mystery (1)', 'Out')])
    mul = next(n for n in of_type(mat, 'VECT_MATH') if n.operation == 'MULTIPLY')
    assert mul.inputs[0].links and tuple(mul.inputs[1].default_value) == (1, 1, 1)
    assert 'Mystery' in b.unsupported


@needs_bpy
def test_background_of_a_data_picture_is_data(tmp_path):
    (tmp_path / 'Images').mkdir()
    for name in 'ab':
        nt.write_png(str(tmp_path / 'Images' / f'{name}.png'), 2, 2, lambda x, y: (9, 9, 9))
    mat, _ = build(tmp_path, [nt.pbr(), nt.node('Image', file='Images/a.png', opacity=0.5),
                              nt.node('Image', file='Images/b.png', name='B')],
                   [nt.SHADE, (nt.P, 'Roughness', nt.I, 'Luma'), (nt.I, 'Bg Color', 'B', 'Color')],
                   linear_8bit=False)
    assert [n.image.colorspace_settings.name for n in of_type(mat, 'TEX_IMAGE')] == ['Non-Color'] * 2
