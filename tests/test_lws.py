import math

from conftest import load

content = load('content')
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


LW5 = """LWSC
1

FirstFrame 1
LastFrame 50
FrameStep 1
FramesPerSecond 25.000000

AddNullObject Root
ShowObject 7 7
ObjectMotion (unnamed)
  9
  2
  0 1 0 90 0 0 1 1 1
  0 0 0 0 0
  0 1 0 180 0 0 1 1 1
  25 1 0 0 0
EndBehavior 2
PivotPoint 0 0.5 0

LoadObject 3d:Ship/Objects/Hull
ShowObject 7 7
ObjectMotion (unnamed)
  9
  1
  1 2 3 0 45 0 1 1 1
  0 0 0 0 0
EndBehavior 1
ParentObject 1
ObjDissolve 0.250000

AddLight
LightName Spot
ShowLight 0 7
LightMotion (unnamed)
  9
  1
  0 5 0 0 90 0 1 1 1
  0 0 0 0 0
EndBehavior 1
LightColor 255 128 0
LgtIntensity (envelope)
  1
  2
  0
  0 0 0 0 0
  2
  25 0 0 0 0
EndBehavior 1
LightType 2
ConeAngle 30.000000
EdgeAngle 5.000000
ShadowType 1

ShowCamera 1 7
CameraMotion (unnamed)
  9
  1
  0 0 -10 0 0 0 1 1 1
  0 0 0 0 0
EndBehavior 1
TargetObject 2
ZoomFactor 3.200000
Resolution 0
PixelAspectRatio 2

SolidBackdrop 1
BackdropColor 51 102 255
AmbientColor 255 255 255
AmbIntensity 0.250000
"""


def test_lightwave5_scene(tmp_path):
    sc = lws.read_lws(write(tmp_path, LW5))
    assert sc.version == 1 and sc.fps == 25.0
    kinds = [it.kind for it in sc.items]
    assert kinds == ['null', 'object', 'light', 'camera']
    root, hull, light, cam = sc.items
    # motion: degrees -> radians, frames -> seconds, linear second key
    assert math.isclose(root.channel_value(3, 0.0), math.pi / 2)
    assert math.isclose(root.channel_value(3, 1.0), math.pi)
    assert root.channels[3].keys[1].shape == 3
    assert root.channels[3].post == 2                     # repeat
    assert root.pivot == (0.0, 0.5, 0.0)
    pos, rot, _ = hull.local_motion(0.0)
    assert pos == (1.0, 2.0, 3.0) and math.isclose(rot[1], math.pi / 4)
    assert hull.parent == root.id
    assert hull.path == '3d:Ship/Objects/Hull'
    assert hull.value('ObjectDissolve') == 0.25
    # light: colours 0-255 -> 0-1, renamed and animated settings
    assert [round(float(v), 3) for v in light.props['LightColor'][0]] == [1.0, 0.502, 0.0]
    assert light.value('LightIntensity', 0.0) == 0.0
    assert math.isclose(light.value('LightIntensity', 1.0), 2.0)
    assert light.value('LightConeAngle') == 30.0
    assert light.value('LightFalloffType', default=-1) == 0
    # camera from the presets: Low resolution, square pixels
    assert cam.props['FrameSize'] == [['320', '240']]
    assert cam.value('ZoomFactor') == 3.2
    assert lws.item_ref(cam.props['TargetItem'][0][0]) == hull.id
    bd = [float(v) for v in (sc.settings.get('BackdropColor') or cam.props['BackdropColor'])[0]]
    assert [round(v, 2) for v in bd] == [0.2, 0.4, 1.0]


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


def _lights(version, *falloffs):
    out = f'LWSC\n{version}\n\n'
    for k, line in enumerate(falloffs):
        out += f'AddLight 2000000{k}\nLightName L{k}\nLightType 1\n{line}\nLightRange 2\n\n'
    return out


def test_light_falloff_codes_depend_on_scene_version(tmp_path):
    lines = [f'LightFalloffType {n}' for n in (0, 1, 2)] + ['']

    def codes(version):
        sc = lws.read_lws(write(tmp_path, _lights(version, *lines)))
        return [it.value('LightFalloffType', default=None) for it in sc.items]
    # LightWave 2019: off or on, and on is inverse distance squared (3)
    assert codes(8) == [0, 3, 3, None]
    # older: 1 linear, 2 inverse distance; a missing line is a light that
    # does not fade (measured in LightWave 2019)
    assert codes(5) == [0, 1, 2, 0]
    assert codes(3) == [0, 1, 2, 0]


def test_background_image(tmp_path):
    text = MODERN + """
BGImage
{ Clip
  { Still
    "Images/clouds.jpg"
  }
  Flags 80
}
SolidBackdrop 1
BackdropColor 0.5 0 0
"""
    sc = lws.read_lws(write(tmp_path, text))
    assert content.background_path(sc) == 'Images/clouds.jpg'
    bd = sc.settings.get('BackdropColor') or sc.items[-1].props['BackdropColor']
    assert bd == [['0.5', '0', '0']]            # reading goes on after the block
    none = lws.read_lws(write(tmp_path, MODERN + '\nBGImage\nSolidBackdrop 1\n'))
    assert content.background_path(none) is None


def test_bone_limit_only_in_limited_mode(tmp_path):
    def limit(mode):
        text = MODERN.replace('NumLimitedBones 4', mode + 'NumLimitedBones 4')
        return lws.bone_limit(lws.read_lws(write(tmp_path, text)).by_id['10000000'])
    assert [limit(f'BoneMode {n}\n') for n in range(4)] == [0, 0, 0, 4]
    assert limit('') == 4               # no mode given: keep the limit
