import math

from conftest import load

lws = load('lws')

MODERN = """LWSC
5

FirstFrame 1
LastFrame 10
CurrentFrame 4
FramesPerSecond 30

LoadObjectLayer 1 10000000 Objects/a.lwo
ObjectMotion
NumChannels 9
Channel 3
{ Envelope
  1
  Key 1.5 0 0 0 0 0 0 0 0
  Behaviors 1 1
}
PivotPosition 0 1 0
BoneFalloffType 5
NumLimitedBones 4
AddBone 40000000
BoneName Root
BoneRestPosition 0 0 0
BoneRestDirection 0 0 0
BoneRestLength 1
ScaleBoneStrength 1
ParentItem 10000000
IKAnchor 1
ShadowOptions 7
ItemActive 0

AddNullObject 10000001 Ctrl
ParentItem 10000000

AddCamera 30000000
CameraName Cam
TargetItem 10000001
ZoomFactor 3.2
"""


def write(tmp_path, text, name='s.lws'):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def test_modern_ids_and_bone_owner_props(tmp_path):
    sc = lws.read_lws(write(tmp_path, MODERN))
    kinds = [i.kind for i in sc.items]
    assert kinds == ['object', 'bone', 'null', 'camera']
    obj = sc.by_id['10000000']
    bone = sc.by_id['40000000']
    # keys after the bone block that are not bone keys belong to the object
    assert 'ShadowOptions' in obj.props and 'ShadowOptions' not in bone.props
    assert obj.props['ItemActive'][0][0] == '0'
    assert 'ScaleBoneStrength' in bone.props and bone.owner == '10000000'
    assert obj.pivot == (0.0, 1.0, 0.0)
    assert abs(obj.local_motion(0)[1][0] - 1.5) < 1e-12
    assert lws.item_ref(sc.cameras[0].props['TargetItem'][0][0]) == '10000001'
    assert sc.settings['CurrentFrame'][0][0] == '4'


def test_legacy_scene_without_ids(legacy_dir):
    sc = lws.read_lws(str(legacy_dir / 'Scenes' / 'old.lws'))
    ids = {i.id: i.kind for i in sc.items}
    assert ids == {'10000000': 'object', '40000000': 'bone', '10000001': 'object',
                   '10000002': 'null', '20000000': 'light', '30000000': 'camera'}
    assert sc.by_id['10000000'].parent == '10000002'
    assert sc.by_id['10000001'].parent == '10000000'
    assert sc.fps == 24


def test_rejects_lightwave5(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        lws.read_lws(write(tmp_path, 'LWSC\n1\n'))


def test_plugin_enabled_flags(tmp_path):
    text = MODERN + """
Plugin EnvironmentHandler 1 SkyTracer2
4
EndPlugin
PluginEnabled 0
Plugin EnvironmentHandler 2 LW_ImageWorld
1
EndPlugin
"""
    sc = lws.read_lws(write(tmp_path, text))
    assert ('EnvironmentHandler', 'SkyTracer2') in sc.settings['PluginDisabled']
    assert ('EnvironmentHandler', 'LW_ImageWorld') not in sc.settings['PluginDisabled']
