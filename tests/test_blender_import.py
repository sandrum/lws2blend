"""End-to-end import in Blender. Runs when the bpy module is installed
(pip install bpy) or under `blender -b --python-expr`."""
import math
import os
import sys

import pytest

bpy = pytest.importorskip('bpy')
if not hasattr(bpy, 'ops'):
    pytest.skip('real bpy not available', allow_module_level=True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_legacy_scene_import(legacy_dir):
    from mathutils import Vector
    from lightwave_scene_importer import build_blender
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(legacy_dir / 'Scenes' / 'old.lws'))
    bpy.context.view_layer.update()
    ob = bpy.data.objects
    expect = {'Rig': (0, 5, 0), 'test:Cube': (2, 5, 0), 'Cam': (0, -12, 3), 'Key': (5, -5, 8)}
    for name, pos in expect.items():
        got = ob[name].matrix_world.translation
        assert (got - Vector(pos)).length < 1e-4, name
    cube = ob['test:Cube']
    # faces point outward after the axis-swap winding fix
    c = sum((v.co for v in cube.data.vertices), Vector()) / len(cube.data.vertices)
    assert all((p.center - c).dot(p.normal) > 0 for p in cube.data.polygons)
    assert [m.type for m in ob['test:Top'].modifiers] == ['SUBSURF']
    assert ob['Cam'].constraints[0].target == ob['Rig']
    mat = cube.data.materials[0]
    assert any(n.type == 'TEX_IMAGE' and n.image for n in mat.node_tree.nodes)
    assert [b.name for b in bpy.data.armatures[0].bones] == ['Spine']


ANIMATED = """LWSC
5

FirstFrame 0
LastFrame 10
CurrentFrame 5
FramesPerSecond 10

AddNullObject 10000000 Holder
ObjectMotion
NumChannels 6
Channel 0
{ Envelope
  1
  Key 1 0 0 0 0 0 0 0 0
  Behaviors 1 1
}
Channel 3
{ Envelope
  1
  Key 0.5 0 0 0 0 0 0 0 0
  Behaviors 1 1
}
PivotRotation 0 -40 0

AddLight 20000000
LightName Lamp
LightMotion
NumChannels 6
LightColor (envelope) 0.5 0.25
{ Envelope
  2
  Key 0 0 3 0 0 0 0 0 0
  Key 1 1 3 0 0 0 0 0 0
  Behaviors 1 1
}
LightIntensity (envelope)
{ Envelope
  2
  Key 1 0 3 0 0 0 0 0 0
  Key 3 1 3 0 0 0 0 0 0
  Behaviors 1 1
}
LightType 2
LightConeAngle 30
LightFalloffType 0

AddCamera 30000000
CameraName Cam
CameraMotion
NumChannels 6
ZoomFactor (envelope)
{ Envelope
  2
  Key 2 0 3 0 0 0 0 0 0
  Key 4 1 3 0 0 0 0 0 0
  Behaviors 1 1
}
ApertureHeight 0.015
FrameSize 640 480
"""


def test_animated_properties_and_pivot_rotation(tmp_path):
    import math
    from mathutils import Euler, Matrix
    from lightwave_scene_importer import build_blender
    p = tmp_path / 'anim.lws'
    p.write_text(ANIMATED)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(p))
    sc = bpy.context.scene
    cam = bpy.data.objects['Cam'].data
    lamp = bpy.data.objects['Lamp'].data
    # zoom 2 -> 4 linearly over 1 s; lens = zoom * 15mm / 2
    for f, zoom in ((0, 2.0), (5, 3.0), (10, 4.0)):
        sc.frame_set(f)
        assert abs(cam.lens - zoom * 7.5) < 1e-4
        # an old scene: LightWave makes its lights pi times stronger
        assert abs(lamp.energy - 4 * math.pi ** 2 * (1 + 2 * f / 10)) < 1e-3
        assert abs(lamp.color[0] - f / 10) < 1e-4 and abs(lamp.color[1] - 0.5) < 1e-6
    # pivot rotation: world rotation = Rpivot @ R (LightWave T * Rp * R * S)
    sc.frame_set(5)
    bpy.context.view_layer.update()
    holder = bpy.data.objects['Holder']
    expect = (Euler((math.radians(40), 0, 0), 'YXZ').to_matrix()
              @ Euler((0, 0, -0.5), 'YXZ').to_matrix())
    got = holder.matrix_world.to_3x3()
    assert max(abs(a - b) for ra, rb in zip(got, expect) for a, b in zip(ra, rb)) < 1e-5
    assert tuple(round(v, 6) for v in holder.rotation_euler) == (0, 0, -0.5)


def test_ambient_light_adds_flat_surface_term(legacy_dir, tmp_path):
    from lightwave_scene_importer import build_blender
    src = (legacy_dir / 'Scenes' / 'old.lws').read_text()
    scenes = legacy_dir / 'Scenes'
    amb = scenes / 'ambient.lws'
    amb.write_text(src.rstrip('\n') + '\nAmbientColor 1 0.5 1\nAmbientIntensity 0.2\n')
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        build_blender.import_lws(str(amb))
    finally:
        amb.unlink()
    emits = [n for m in bpy.data.materials if m.node_tree
             for n in m.node_tree.nodes if n.label == 'LW ambient']
    assert emits
    nt = emits[0].id_data
    out = next(n for n in nt.nodes if n.bl_idname == 'ShaderNodeOutputMaterial')
    assert out.inputs['Surface'].links[0].from_node.bl_idname == 'ShaderNodeAddShader'
    bsdf = next(n for n in nt.nodes if n.bl_idname == 'ShaderNodeBsdfPrincipled')
    if not bsdf.inputs['Base Color'].links:
        base = bsdf.inputs['Base Color'].default_value
        got = emits[0].inputs['Color'].default_value
        assert abs(got[0] - base[0] * 0.2) < 1e-5 and abs(got[1] - base[1] * 0.1) < 1e-5
    assert build_blender._ambient_light(build_blender.read_lws(str(legacy_dir / 'Scenes' / 'old.lws'))) is None


def test_object_ik_reaches_goal_within_limits():
    """Two-joint arm (pitch-controlled, limited) pulled onto a goal null."""
    import math
    import numpy as np
    from lightwave_scene_importer.lws import Scene, Item, Envelope, Key
    from lightwave_scene_importer import ik

    def item(kind, iid, name, parent=None, pos=(0, 0, 0)):
        it = Item(kind, iid)
        it.name, it.parent = name, parent
        for ch, v in enumerate(list(pos) + [0, 0, 0, 1, 1, 1]):
            e = Envelope()
            e.keys.append(Key([v, 0.0]))
            it.channels[ch] = e
        return it

    sc = Scene()
    upper = item('null', '10000000', 'upper')
    lower = item('null', '10000001', 'lower', '10000000', (0, -1, 0))
    tip = item('null', '10000002', 'tip', '10000001', (0, -1, 0))
    goal = item('null', '10000003', 'goal', None, (0, -1, 1))
    for it in (upper, lower):
        it.props['PController'] = [['3']]
        it.props['PLimits'] = [['-90', '90']]
    tip.props['GoalObject'] = [['10000003']]
    for it in (upper, lower, tip, goal):
        sc.items.append(it)
        sc.by_id[it.id] = it
    goals = ik.find_goals(sc)
    assert len(goals) == 1 and len(goals[0][3]) == 2
    res = ik.solve_pose(sc, goals, 0.0)
    pose = ik._Pose(sc, 0.0)
    for (iid, ch), v in res.items():
        pose.base[iid]['hpb'][ch - 3] = v
        assert -math.pi / 2 - 1e-9 <= v <= math.pi / 2 + 1e-9
    miss = np.linalg.norm(pose.world('10000003')[:3, 3] - pose.world('10000002')[:3, 3])
    assert miss < 1e-3


def test_missing_and_unreadable_objects_become_placeholders(legacy_dir):
    """A missing or corrupt .lwo doesn't stop the import: its items become
    empties so children, the camera target and the rest still come through."""
    from lightwave_scene_importer import build_blender
    src = (legacy_dir / 'Scenes' / 'old.lws').read_text()
    # layer 1 (parent of layer 2, owner of the bone) from a missing file,
    # layer 2 from a file that isn't an LWO
    first = src.index('Objects/test.lwo')
    src = src[:first] + 'Objects/gone.lwo' + src[first + len('Objects/test.lwo'):]
    src = src.replace('Objects/test.lwo', 'Objects/bad.lwo')
    scene = legacy_dir / 'Scenes' / 'missing.lws'
    bad = legacy_dir / 'Objects' / 'bad.lwo'
    scene.write_text(src)
    bad.write_bytes(b'not a lightwave object')
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        sc, bl_of = build_blender.import_lws(str(scene))
    finally:
        scene.unlink()
        bad.unlink()
    assert set(sc.missing_objects) == {'Objects/gone.lwo', 'Objects/bad.lwo'}
    assert sc.missing_objects['Objects/gone.lwo'] == 'not found'
    ob = bpy.data.objects
    gone, broken = ob['gone:Layer1'], ob['bad:Layer2']
    assert gone.type == 'EMPTY' and gone['lw_missing_object'] == 'Objects/gone.lwo'
    assert broken.type == 'EMPTY' and broken.parent == gone
    assert gone.parent == ob['Rig']
    assert ob['Cam'].constraints[0].target == ob['Rig']
    assert not bpy.data.armatures


PARTLY_ANIMATED = """LWSC
5

FirstFrame 0
LastFrame 10
CurrentFrame 5
FramesPerSecond 10

AddNullObject 10000000 Mover
ObjectMotion
NumChannels 6
Channel 0
{ Envelope
  1
  Key 3 0 0 0 0 0 0 0 0
  Behaviors 1 1
}
Channel 1
{ Envelope
  1
  Key 2 0 0 0 0 0 0 0 0
  Behaviors 1 1
}
Channel 3
{ Envelope
  2
  Key 0 0 3 0 0 0 0 0 0
  Key 1 1 3 0 0 0 0 0 0
  Behaviors 1 1
}

AddCamera 30000000
CameraName Cam
CameraMotion
NumChannels 6
ZoomFactor 3.2
PixelAspect 1.0667
FrameSize 640 480
"""


def test_static_channels_of_partly_animated_items(tmp_path):
    """An item with some animated channels still gets its static ones
    (here: an unanimated position next to an animated heading)."""
    from lightwave_scene_importer import build_blender
    p = tmp_path / 'partly.lws'
    p.write_text(PARTLY_ANIMATED)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(p))
    sc = bpy.context.scene
    ob = bpy.data.objects['Mover']
    for f, h in ((0, 0.0), (5, 0.5), (10, 1.0)):
        sc.frame_set(f)
        assert tuple(round(v, 6) for v in ob.location) == (3.0, 0.0, 2.0)
        assert abs(ob.rotation_euler[2] + h) < 1e-5
    # LightWave pixel aspect is width / height; Blender keeps both >= 1
    assert abs(sc.render.pixel_aspect_x - 1.0667) < 1e-4
    assert sc.render.pixel_aspect_y == 1.0


def test_old_scenes_are_lightwave_bright(legacy_dir):
    """Old scenes have lights pi times stronger, except with colour matching
    off. The materials have no part in it."""
    from lightwave_scene_importer import build_blender
    scene = str(legacy_dir / 'Scenes' / 'old.lws')

    def imported(**kw):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        build_blender.import_lws(scene, **kw)
        lamps = [ob.data for ob in bpy.data.objects if ob.type == 'LIGHT']
        assert lamps
        return [l.energy / l['lw_intensity'] for l in lamps if l['lw_intensity']]

    physical, old = imported(match_color=False), imported()
    assert [a / b for a, b in zip(old, physical)] == pytest.approx([math.pi] * len(old))


@pytest.mark.parametrize('version, kind, per_intensity', [
    (5, 0, math.pi), (8, 0, 1.0), (5, 1, 4 * math.pi ** 2), (8, 1, 4 * math.pi),
    (8, 2, 4 * math.pi), (8, 4, math.pi), (5, 4, math.pi ** 2)])
def test_light_strength(tmp_path, version, kind, per_intensity):
    """Lights of scenes before LightWave 2018 are pi times stronger there,
    and an area light sends its power out of one side."""
    from lightwave_scene_importer import build_blender
    p = tmp_path / 'lit.lws'
    p.write_text(f'LWSC\n{version}\n\nAddLight 20000000\nLightName Lamp\nLightType {kind}\n'
                 'LightIntensity 2\n')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(p))
    assert bpy.data.objects['Lamp'].data.energy == pytest.approx(2 * per_intensity, rel=1e-5)


def test_lightwave5_amiga_scene(tmp_path):
    """A LightWave 5 scene with an LWOB object, an Amiga volume path and an
    IFF texture imports like any other."""
    import struct
    from mathutils import Vector
    from lightwave_scene_importer import build_blender
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from test_lwob import make_lwob, ilbm_file
    root = tmp_path / 'Ship'
    for d in ('Objects', 'Scenes', 'Images'):
        (root / d).mkdir(parents=True)
    (root / 'Objects' / 'Hull').write_bytes(make_lwob())
    cmap = [0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255]
    img = ilbm_file(4, 1, 2, bytes([0b01010000, 0, 0b00110000, 0]), cmap)
    for name in ('paint.iff', 'grid'):
        (root / 'Images' / name).write_bytes(img)
    scene = root / 'Scenes' / 'Flyby'
    scene.write_text("""LWSC
1

FirstFrame 1
LastFrame 25
FramesPerSecond 25

LoadObject Work:Ship/Objects/Hull
ShowObject 7 7
ObjectMotion (unnamed)
  9
  2
  0 0 0 0 0 0 1 1 1
  0 0 0 0 0
  10 0 0 90 0 0 1 1 1
  25 0 0 0 0
EndBehavior 1

AddLight
LightName Sun
LightMotion (unnamed)
  9
  1
  0 10 0 0 90 0 1 1 1
  0 0 0 0 0
EndBehavior 1
LightColor 255 255 255
LgtIntensity 1.000000
LightType 0

ShowCamera 1 7
CameraMotion (unnamed)
  9
  1
  0 0 -10 0 0 0 1 1 1
  0 0 0 0 0
EndBehavior 1
TargetObject 1
ZoomFactor 3.200000
Resolution 1
PixelAspectRatio 2
""")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(scene))
    sc = bpy.context.scene
    assert (sc.render.resolution_x, sc.render.resolution_y) == (640, 480)
    hull = next(o for o in bpy.data.objects if o.name.startswith('Hull'))
    assert len(hull.data.polygons) == 2
    sc.frame_set(25)
    bpy.context.view_layer.update()
    # LightWave x 10 -> Blender x 10; heading 90 degrees
    assert (hull.matrix_world.translation - Vector((10, 0, 0))).length < 1e-4
    paint = hull.data.materials[0]
    imgs = [n.image for n in paint.node_tree.nodes if n.type == 'TEX_IMAGE']
    assert imgs and all(i.packed_file for i in imgs)          # decoded IFF
    assert imgs[0].size[:] == (4, 1)
    # no radiosity: the glowing surface is seen but lights nothing
    decal = hull.data.materials[1]
    bsdf = next(n for n in decal.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    assert bsdf.inputs['Emission Strength'].is_linked
    assert any(n.type == 'LIGHT_PATH' for n in decal.node_tree.nodes)
    assert decal.cycles.emission_sampling == 'NONE'


@pytest.mark.parametrize('version, at_range_2, at_range_4',
                         [(8, 1.0, 0.25), (5, 0.0, 0.0)])
def test_light_falloff_on(tmp_path, version, at_range_2, at_range_4):
    """Falloff 1 with range 2 is inverse square in LightWave 2019 and linear
    before. Evaluates the light's nodes, then Cycles' own 1/d^2."""
    from lightwave_scene_importer import build_blender
    p = tmp_path / 'fall.lws'
    p.write_text(f'LWSC\n{version}\n\nAddLight 20000000\nLightName Lamp\nLightType 1\n'
                 'LightIntensity 1\nLightFalloffType 1\nLightRange 2\n')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build_blender.import_lws(str(p))
    strength = next(n for n in bpy.data.objects['Lamp'].data.node_tree.nodes
                    if n.type == 'EMISSION').inputs['Strength']

    def value(sock, d):
        if not sock.is_linked:
            return sock.default_value
        n = sock.links[0].from_node
        if n.type == 'LIGHT_PATH':
            return d
        a, b = (value(s, d) for s in n.inputs[:2])
        return {'MULTIPLY': lambda: a * b, 'DIVIDE': lambda: a / b,
                'SUBTRACT': lambda: a - b, 'MAXIMUM': lambda: max(a, b)}[n.operation]()
    for d, want in ((1, 4.0 if version == 8 else 0.5), (2, at_range_2), (4, at_range_4)):
        assert abs(value(strength, d) / d ** 2 - want) < 1e-6


@pytest.mark.parametrize('mode, bones_used', [(0, 6), (2, 6), (3, 4)])
def test_bone_weights_limited_only_in_limited_mode(mode, bones_used):
    import types
    import numpy as np
    from lightwave_scene_importer import bones
    from lightwave_scene_importer.lws import Item
    owner = Item('object', '10000000')
    owner.props = {'BoneMode': [[str(mode)]], 'NumLimitedBones': [['4']],
                   'BoneFalloffType': [['1']]}
    infos = []
    for k in range(6):
        it = Item('bone', f'400{k}0000')
        it.props = {'BoneRestPosition': [[str(k), '0', '0']], 'BoneRestLength': [['1']]}
        b = bones.BoneInfo(it)
        b.rest_obj = b.rest_local
        infos.append(b)
    layer = types.SimpleNamespace(points=np.array([[0.3, 1.0, 0.0]]), weight_maps={})
    w = bones.compute_weights(owner, infos, layer, (0, 0, 0))
    assert (w[:, 0] > 0).sum() == bones_used
    assert abs(w.sum() - 1) < 1e-9


def test_more_uv_maps_than_blender_holds(capsys):
    """The ninth UV map is left out; it stopped the whole import."""
    import types
    import numpy as np
    from lightwave_scene_importer import build_blender
    layer = types.SimpleNamespace(
        points=np.array([(0, 0, 0), (0, 1, 0), (1, 0, 0)], dtype=np.float32), polys=[[0, 1, 2]],
        surf_tag=None, morph_maps={}, normal_disc={}, normal_map={},
        uv_maps={f'map{i}': {0: (0.5, 0.5)} for i in range(9)}, uv_discont={})
    mesh = build_blender._build_mesh('many', layer, [0], (0, 0, 0), {}, sorted(layer.uv_maps))
    assert [u.name for u in mesh.uv_layers] == [f'map{i}' for i in range(8)]
    assert 'map8' in capsys.readouterr().out
