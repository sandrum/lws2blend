"""LightWave lights and environment -> Blender.

Light intensity follows LightWave 2018+ units: distant lights are irradiance
(W/m^2) and map 1:1 to a Sun's strength. For point/spot/area lights, the
LightWave falloff mode is reproduced with a Cycles light node tree, so a
LightWave intensity of I gives irradiance I at:
  - any distance          (Falloff Off)
  - falling linearly to 0 at Range                (Linear)
  - I * Range / d         (Inverse Distance)
  - I * Range^2 / d^2     (Inverse Distance Squared, and LightWave 2019's On)
Scenes from before LightWave 2018 get pi times that (see legacy_gain).
EEVEE ignores light node trees; those lights then fall off physically.
"""
import math
import os

import bpy

from .content import still_path

LIGHT_TYPES = {0: 'SUN', 1: 'POINT', 2: 'SPOT', 3: 'AREA', 4: 'AREA', 5: 'AREA'}


_T = [0.0]       # time the static values are read at (set by make_light)


def _f(item, key, default):
    return item.value(key, _T[0], default)


def _vec(item, key, default):
    return tuple(item.value(key, _T[0], default[k], k) for k in range(3))


def _animate(idblock, item, frame_range, fps, setters):
    """Keyframe light data properties whose LightWave values are animated."""
    if not frame_range:
        return
    keys = [k for k, _ in setters if item.is_animated(k)]
    if not keys:
        return
    for f in range(frame_range[0], frame_range[1] + 1):
        t = f / fps
        for key, fn in setters:
            if key in keys:
                prop = fn(t)
                idblock.keyframe_insert(prop, frame=f)


def _plugin(item, pclass):
    for c, name, body in item.props.get('Plugin', []):
        if c == pclass:
            return name, body
    return None, []


def _block_param(body, block):
    """First ParameterValue inside '{ <block>' of a LightWave plugin body."""
    inside = False
    for ln in body:
        if ln.startswith('{ ' + block) or ln == '{ ' + block:
            inside = True
            continue
        if inside and ln.startswith('{ ParameterValue'):
            idx = body.index(ln)
            try:
                return float(body[idx + 1])
            except (ValueError, IndexError):
                return None
    return None


def legacy_gain(sc):
    """LightWave 2018+ shades physically (1/pi), and makes the lights of
    scenes from earlier versions pi times stronger to keep their look
    ("Adjusting Legacy Lights", measured for every light type)."""
    return math.pi if getattr(sc, 'version', 0) < 7 else 1.0


def make_light(item, log=print, t=0.0, frame_range=None, fps=30.0, gain=1.0):
    _T[0] = t
    ltype = int(_f(item, 'LightType', 1))
    handler, body = _plugin(item, 'LightHandler')
    if handler:
        ltype = {'DistantLight': 0, 'PointLight': 1, 'SpotLight': 2,
                 'LinearLight': 3, 'AreaLight': 4, 'DomeLight': 5}.get(handler, ltype)
    btype = LIGHT_TYPES.get(ltype, 'POINT')
    name = item.name or 'Light'
    if ltype == 5:
        log(f'  {name}: dome light approximated as area light')
    ld = bpy.data.lights.new(name, btype)
    col = _vec(item, 'LightColor', (1, 1, 1))
    inten = _f(item, 'LightIntensity', 1.0)     # as in LightWave, without gain
    ld.color = col
    ld['lw_intensity'] = inten
    ld['lw_type'] = ltype
    if _f(item, 'AffectDiffuse', 1) == 0:
        ld.diffuse_factor = 0.0
    if _f(item, 'AffectSpecular', 1) == 0:
        ld.specular_factor = 0.0
    shadows = int(_f(item, 'ShadowType', 1)) != 0
    try:
        ld.use_shadow = shadows
    except AttributeError:
        pass
    if hasattr(ld, 'cycles'):
        try:
            ld.cycles.cast_shadow = shadows
        except AttributeError:
            pass

    def set_color(tt):
        ld.color = tuple(item.value('LightColor', tt, 1.0, k) for k in range(3))
        return 'color'

    if btype == 'SUN':
        ld.energy = inten * gain
        ang = _block_param(body, 'Angle')
        if ang:
            ld.angle = ang

        def set_energy(tt):
            ld.energy = gain * item.value('LightIntensity', tt, 1.0)
            return 'energy'
        _animate(ld, item, frame_range, fps, [('LightIntensity', set_energy),
                                              ('LightColor', set_color)])
        set_energy(t)
        set_color(t)
        return ld

    size = _block_param(body, 'Size') or 0.0
    if btype == 'AREA':
        ld.shape = 'RECTANGLE' if ltype != 3 else 'RECTANGLE'
        ld.size = max(size, 0.01)
        ld.size_y = 0.01 if ltype == 3 else max(size, 0.01)
    else:
        ld.shadow_soft_size = size
    if btype == 'SPOT':
        cone = math.radians(_f(item, 'LightConeAngle', 30.0))   # center to edge
        edge = math.radians(_f(item, 'LightEdgeAngle', 5.0))
        ld.spot_size = min(math.pi, 2 * cone)
        ld.spot_blend = max(0.0, min(1.0, edge / cone if cone else 0.0))

    # Power 4*pi*I W: before falloff the light delivers I W/m^2 (intensity
    # lives in the power so it can be animated); the node tree then
    # applies LightWave's falloff. An area light sends its power out of one
    # side, strongest straight ahead: pi*I W there.
    watts = (math.pi if btype == 'AREA' else 4 * math.pi) * gain

    def set_energy(tt):
        ld.energy = watts * item.value('LightIntensity', tt, 1.0)
        return 'energy'

    def set_cone(tt):
        c = math.radians(item.value('LightConeAngle', tt, 30.0))
        ld.spot_size = min(math.pi, 2 * c)
        return 'spot_size'
    anim = [('LightIntensity', set_energy), ('LightColor', set_color)]
    if btype == 'SPOT':
        anim.append(('LightConeAngle', set_cone))
    _animate(ld, item, frame_range, fps, anim)
    set_energy(t)
    set_color(t)
    inten = 1.0                 # already in the power
    falloff = int(_f(item, 'LightFalloffType', 3))
    rng = max(_f(item, 'LightRange', 1.0), 1e-6)
    ld['lw_falloff'] = falloff
    ld.use_nodes = True
    nt = ld.node_tree
    em = next((n for n in nt.nodes if n.type == 'EMISSION'), None)
    if em is None:
        return ld
    lp = nt.nodes.new('ShaderNodeLightPath')
    lp.location = (-700, 0)
    d = lp.outputs['Ray Length']

    def math_node(op, a, b, loc):
        m = nt.nodes.new('ShaderNodeMath')
        m.operation = op
        m.location = loc
        for k, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                m.inputs[k].default_value = v
            else:
                nt.links.new(v, m.inputs[k])
        return m.outputs[0]

    if falloff == 0:            # off: cancel Cycles' 1/d^2
        s = math_node('MULTIPLY', math_node('MULTIPLY', d, d, (-500, 0)), inten, (-300, 0))
    elif falloff == 1:          # linear to zero at range
        lin = math_node('MAXIMUM', math_node('SUBTRACT', 1.0,
                                             math_node('DIVIDE', d, rng, (-500, 100)),
                                             (-350, 100)), 0.0, (-200, 100))
        s = math_node('MULTIPLY', math_node('MULTIPLY', d, d, (-500, -100)),
                      math_node('MULTIPLY', lin, inten, (-100, 100)), (-50, 0))
    elif falloff == 2:          # inverse distance, nominal at range
        s = math_node('MULTIPLY', d, inten * rng, (-300, 0))
    else:                       # inverse distance squared, nominal at range
        s = None
        em.inputs['Strength'].default_value = inten * rng * rng
    if s is not None:
        nt.links.new(s, em.inputs['Strength'])
    return ld


def uses_radiosity(sc):
    """True if the LightWave scene renders with radiosity."""
    v = sc.settings.get('EnableRadiosity') or _find_any(sc, 'EnableRadiosity')
    try:
        return float(v[0][0]) != 0
    except (TypeError, ValueError, IndexError):
        return False


def setup_world(scene, sc, resolver, log=print, linear_8bit=False):
    world = scene.world or bpy.data.worlds.new('World')
    scene.world = world
    bd = sc.settings.get('BackdropColor') or _find_any(sc, 'BackdropColor')
    try:
        color = tuple(float(x) for x in bd[0][:3]) if bd else (0.0, 0.0, 0.0)
    except ValueError:              # animated backdrop: use black, report it
        color = (0.0, 0.0, 0.0)
        log('  animated backdrop colour not converted')
    if bpy.app.version < (5, 0, 0):          # always on from Blender 5
        world.use_nodes = True
    nt = world.node_tree
    bg = next((n for n in nt.nodes if n.type == 'BACKGROUND'), None)
    if bg is None:
        return
    bg.inputs['Color'].default_value = (*color, 1.0)
    disabled = set(sc.settings.get('PluginDisabled', []))
    for pclass, pname, body in sc.settings.get('Plugin', []):
        if pclass != 'EnvironmentHandler' or (pclass, pname) in disabled:
            continue
        if pname == 'LW_ImageWorld':
            path = still_path(body)
            vals = []
            for ln in body:
                try:
                    vals.append(float(ln))
                except ValueError:
                    if ln.startswith('{'):
                        break
            heading = vals[2] if len(vals) > 2 else 0.0
            pitch = vals[3] if len(vals) > 3 else 0.0
            bright = vals[4] if len(vals) > 4 else 1.0
            full = resolver.resolve(path) if path else None
            if full is None:
                log(f'  Image World: image {path!r} not found; using backdrop colour')
                continue
            env = nt.nodes.new('ShaderNodeTexEnvironment')
            env.image = bpy.data.images.load(full, check_existing=True)
            if linear_8bit and env.image.depth <= 32:
                # LightWave reads 8-bit images as linear in this scene
                env.image.colorspace_settings.name = 'Non-Color'
            mp = nt.nodes.new('ShaderNodeMapping')
            tc = nt.nodes.new('ShaderNodeTexCoord')
            # LightWave's image centre faces +Z (Blender +Y); Blender's
            # equirect centre faces -X, hence the extra quarter turn.
            # Verified against a LightWave render.
            mp.inputs['Rotation'].default_value = (pitch, 0.0, math.pi / 2 + heading)
            nt.links.new(tc.outputs['Generated'], mp.inputs['Vector'])
            nt.links.new(mp.outputs['Vector'], env.inputs['Vector'])
            nt.links.new(env.outputs['Color'], bg.inputs['Color'])
            bg.inputs['Strength'].default_value = bright
            log(f'  Image World: {os.path.basename(full)}')
        elif pname == 'SkyTracer2':
            log('  SkyTracer2 sky is not converted (procedural); using backdrop colour')


def setup_render(scene, sc, log=print):
    """LightWave global illumination and ray limits -> Cycles light paths."""
    def get(key, default):
        v = sc.settings.get(key) or _find_any(sc, key)
        try:
            return float(v[0][0]) if v else default
        except (ValueError, IndexError):
            return default
    scene.render.engine = 'CYCLES'          # light falloff nodes need Cycles
    cy = scene.cycles
    gi = uses_radiosity(sc)
    diffuse = int(get('DiffuseBounces', 1)) if gi else 0
    refl = int(get('ReflectionLimit', 8))
    refr = int(get('RefractionLimit', 8))
    cy.diffuse_bounces = diffuse
    cy.glossy_bounces = refl
    cy.transmission_bounces = refr
    cy.transparent_max_bounces = max(cy.transparent_max_bounces, refr)
    cy.max_bounces = max(diffuse, refl, refr, 1)
    if not gi and scene.world is not None:
        # Without radiosity LightWave's backdrop lights nothing (ambient
        # light stands in for it); Cycles would still light surfaces with
        # the world directly, even with no diffuse bounces.
        scene.world.cycles_visibility.diffuse = False
    if gi and get('RadiosityIntensity', 1.0) != 1.0:
        log(f"  radiosity intensity {get('RadiosityIntensity', 1.0)} not converted")
    log(f'  Cycles light paths: diffuse {diffuse}, glossy {refl}, transmission {refr}'
        + ('' if gi else ' (radiosity off in LightWave: no bounced diffuse light)'))


def _find_any(sc, key):
    for it in sc.items[::-1]:
        if key in it.props:
            return it.props[key]
    return None
