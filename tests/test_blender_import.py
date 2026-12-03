"""End-to-end import in Blender. Runs when the bpy module is installed
(pip install bpy) or under `blender -b --python-expr`."""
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
        assert abs(lamp.energy - 4 * math.pi * (1 + 2 * f / 10)) < 1e-3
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
