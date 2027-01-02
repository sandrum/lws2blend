"""Image World, the background picture and what classic highlights see.
Runs in Blender."""
import math
import os
import sys

import pytest

bpy = pytest.importorskip('bpy')
if not hasattr(bpy, 'ops'):
    pytest.skip('real bpy not available', allow_module_level=True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CLIP = '{ Clip\n  { Still\n    "ramp.png"\n  }\n  Flags 80\n}\n'


def scene(version=8, heading=0, pitch=0, camera=0, world=True, background=False):
    out = (f'LWSC\n{version}\n\nFirstFrame 1\nLastFrame 1\nCurrentFrame 1\n'
           'FramesPerSecond 30\n\nAddCamera 30000000\nCameraName Camera\n'
           'CameraMotion\nNumChannels 6\n')
    for c, v in enumerate((0, 0, 0, camera, 0, 0)):
        out += (f'Channel {c}\n{{ Envelope\n  1\n  Key {v} 0 0 0 0 0 0 0 0\n'
                '  Behaviors 1 1\n}\n')
    out += '\nZoomFactor 2\nFrameSize 160 100\nPixelAspect 1\n\n'
    if background:
        out += 'BGImage\n' + CLIP
    out += 'SolidBackdrop 1\nBackdropColor 0 0 0\n'
    if world:
        out += (f'Plugin EnvironmentHandler 1 LW_ImageWorld\n1\n0\n{heading}\n{pitch}\n1\n'
                '0.0002\n' + CLIP + 'EndPlugin\n')
    return out


def ramp(path, w=360, h=180):
    """Red is the position across the picture, green the position down it."""
    im = bpy.data.images.new('ramp', w, h)
    im.colorspace_settings.name = 'Non-Color'
    px = []
    for y in range(h):
        for x in range(w):
            px += [(x + .5) / w, 1 - (y + .5) / h, 0.5, 1.0]
    im.pixels = px
    im.filepath_raw = str(path)
    im.file_format = 'PNG'
    im.save()


def imported(tmp_path, **kw):
    from lightwave_scene_importer import build_blender
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ramp(tmp_path / 'ramp.png')
    (tmp_path / 'sky.lws').write_text(scene(**kw))
    build_blender.import_lws(str(tmp_path / 'sky.lws'), content_dir=str(tmp_path))
    return bpy.context.scene


def rendered(sc, tmp_path):
    """Red and green at the centre, left, right and top of the frame."""
    sc.cycles.samples = 1
    sc.cycles.use_denoising = False
    sc.render.image_settings.file_format = 'PNG'
    sc.render.filepath = str(tmp_path / 'out.png')
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(str(tmp_path / 'out.png'))
    im.colorspace_settings.name = 'Non-Color'
    w, h = im.size
    px = im.pixels[:]
    return [tuple(px[((h - 1 - y) * w + x) * 4 + k] for k in (0, 1))
            for x, y in ((80, 50), (20, 50), (140, 50), (80, 10))]


# the same scenes rendered in LightWave 2019
LIGHTWAVE = [
    (dict(version=3), [(.500, .500), (.412, .500), (.584, .500), (.500, .436)]),
    (dict(version=3, camera=1.0), [(.660, .500), (.572, .500), (.744, .500), (.648, .424)]),
    (dict(heading=0.5), [(.580, .500), (.492, .500), (.664, .500), (.576, .436)]),
    (dict(pitch=0.3), [(.500, .548), (.416, .548), (.580, .548), (.500, .488)]),
    (dict(version=3, background=True), [(.500, .500), (.124, .500), (.872, .500), (.500, .100)]),
    (dict(background=True, world=False),
     [(.500, .500), (.124, .500), (.872, .500), (.500, .100)]),
]


@pytest.mark.parametrize('kw, want', LIGHTWAVE)
def test_sky_is_where_lightwave_shows_it(tmp_path, kw, want):
    got = rendered(imported(tmp_path, **kw), tmp_path)
    for g, w in zip(got, want):
        assert g == pytest.approx(w, abs=0.015)


def test_light_without_falloff_line(tmp_path):
    """Old scenes leave the line out for a light that does not fade."""
    from lightwave_scene_importer import build_blender
    bpy.ops.wm.read_factory_settings(use_empty=True)
    p = tmp_path / 'lamp.lws'
    p.write_text('LWSC\n3\n\nAddLight\nLightName Lamp\nLightType 1\nLightIntensity 1\n')
    build_blender.import_lws(str(p))
    assert bpy.data.objects['Lamp'].data['lw_falloff'] == 0


def surface(name, classic, **values):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    n = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    if classic:
        n['lw_classic_diffuse'] = True
    for key, v in values.items():
        n.inputs[key.replace('_', ' ')].default_value = v
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-9, 3, -9), (9, 3, -9), (9, 3, 9), (-9, 3, 9)], [], [(0, 1, 2, 3)])
    me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


@pytest.mark.parametrize('values, hidden', [
    ({}, True), ({'Metallic': 1.0}, False), ({'Transmission_Weight': 1.0}, False),
    ({'Coat_Weight': 0.5}, False)])
def test_highlights_see_lights_only(tmp_path, values, hidden):
    """A physically based surface keeps the reflections of the whole scene
    only when it needs them."""
    from lightwave_scene_importer import build_blender
    sc = imported(tmp_path)
    obs = [surface('classic', True), surface('physical', False, **values)]
    build_blender._classic_glossy_visibility(sc, sc.collection, print)
    assert all(ob.visible_glossy is not hidden for ob in obs)
    assert sc.world.cycles_visibility.glossy is not hidden


def test_reflecting_classic_surface_still_shows_the_sky(tmp_path):
    """A classic mirror facing the camera shows what is behind the camera,
    with the sky hidden from every highlight."""
    from lightwave_scene_importer import build_blender
    sc = imported(tmp_path)
    surface('plain', True).location.y = 5
    surface('mirror', True, Metallic=1.0, Base_Color=(1, 1, 1, 1))
    build_blender._classic_glossy_visibility(sc, sc.collection, print)
    assert sc.world.cycles_visibility.glossy is False
    (_, _), left, right, top = rendered(sc, tmp_path)
    # 31 degrees either side of straight back, which is the picture's edge
    a = math.atan(0.6) / (2 * math.pi)
    assert left == pytest.approx((a, 0.5), abs=0.015)
    assert right == pytest.approx((1 - a, 0.5), abs=0.015)
    # 22 degrees up from straight back is that far short of its top edge
    assert top == pytest.approx((0.5, math.atan(0.4) / (2 * math.pi)), abs=0.015)
