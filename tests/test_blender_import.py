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
