"""LightWave 5 scenes (LWSC version 1, and the unreleased version 2).

Rather than a second parser, the old text is rewritten as an equivalent
version 3 scene and handed to the normal reader. The differences that
matter:

* Motions list keys as a row of all channel values plus a row of
  "frame linear tension continuity bias"; version 3 has one envelope per
  channel with times in seconds. Rotations are degrees, not radians.
* Animated settings ("LgtIntensity (envelope)") use the same row layout.
* Colours are 0-255 integers; a few keywords were renamed
  (LgtIntensity, AmbIntensity, ObjDissolve, ConeAngle, EdgeAngle).
* Lights fall off linearly when LightFalloff is on, and not at all
  otherwise; version 3 names the falloff type explicitly.
* The frame size comes from presets (Resolution and PixelAspectRatio)
  unless a custom size is given.
"""
import math

_MOTIONS = ('ObjectMotion', 'LightMotion', 'CameraMotion', 'BoneMotion')
_RENAME = {'LgtIntensity': 'LightIntensity', 'AmbIntensity': 'AmbientIntensity',
           'ObjDissolve': 'ObjectDissolve', 'ConeAngle': 'LightConeAngle',
           'EdgeAngle': 'LightEdgeAngle', 'PivotPoint': 'PivotPosition',
           'TargetObject': 'TargetItem', 'GoalObject': 'GoalItem'}
_COLORS = ('LightColor', 'AmbientColor', 'BackdropColor', 'ZenithColor', 'SkyColor',
           'GroundColor', 'NadirColor', 'FogColor')
_ROTATION = (3, 4, 5)
# Resolution preset -> size multiplier; Medium (1) is 640 x 480
_RES_SCALE = {-1: 0.25, 0: 0.5, 1: 1.0, 2: 2.0, 3: 4.0}
# PixelAspectRatio preset -> (width, height, pixel aspect) at Medium
_FORMATS = {0: (752, 480, 0.86), 1: (720, 486, 0.9), 2: (640, 480, 1.0),
            3: (720, 576, 1.0667), 4: (768, 576, 1.0)}

# LightWave 5 end behaviour (0 reset, 1 stop, 2 repeat) -> version 3
_BEHAVIOR = {0: 0, 1: 1, 2: 2}


def _nums(line):
    out = []
    for tok in line.split():
        try:
            out.append(float(tok))
        except ValueError:
            break
    return out


def _read_rows(lines, i):
    """Channel count, key count, then per key a value row and a key row.
    Returns (n_channels, [(values, frame, linear, t, c, b)], next index)."""
    try:
        nch = int(_nums(lines[i])[0])
        nkeys = int(_nums(lines[i + 1])[0])
    except (IndexError, ValueError):
        return 0, [], i
    i += 2
    keys = []
    for _ in range(nkeys):
        if i + 1 >= len(lines):
            break
        vals = _nums(lines[i])
        spec = _nums(lines[i + 1]) + [0.0] * 5
        i += 2
        vals = (vals + [0.0] * nch)[:nch]
        keys.append((vals, spec[0], spec[1], spec[2], spec[3], spec[4]))
    return nch, keys, i


def _end_behavior(lines, i):
    if i < len(lines) and lines[i].strip().startswith('EndBehavior'):
        v = _nums(lines[i].split(None, 1)[1] if len(lines[i].split()) > 1 else '1')
        return _BEHAVIOR.get(int(v[0]) if v else 1, 1), i + 1
    return 1, i


def _envelope(keys, ch, fps, post, scale=1.0, rotation=False):
    out = ['{ Envelope', f'  {len(keys)}']
    for vals, frame, linear, t, c, b in keys:
        v = vals[ch] * scale
        if rotation:
            v = math.radians(v)
        shape = 3 if linear else 0
        out.append(f'  Key {v!r} {frame / fps!r} {shape} {t!r} {c!r} {b!r} 0 0 0')
    out += [f'  Behaviors 1 {post}', '}']
    return out


def _frame_size(settings):
    if 'CustomSize' in settings:
        return settings['CustomSize'][:2], 1.0
    try:
        fmt = int(settings.get('PixelAspectRatio', [2])[0])
        res = int(settings.get('Resolution', [1])[0])
    except ValueError:
        fmt, res = 2, 1
    w, h, pa = _FORMATS.get(fmt, _FORMATS[2])
    s = _RES_SCALE.get(res, 1.0)
    return (round(w * s), round(h * s)), pa


def upgrade(lines):
    """LWSC 1/2 lines (without line ends) -> equivalent LWSC 3 lines."""
    fps = 30.0
    for ln in lines[:20]:
        if ln.strip().startswith('FramesPerSecond'):
            v = _nums(ln.split(None, 1)[1])
            fps = v[0] if v and v[0] > 0 else 30.0
    out = ['LWSC', '3']
    settings = {}                       # camera keywords for the frame size
    kind = None                         # 'object' | 'light' | 'camera'
    light_falloff = None
    i = 2
    n = len(lines)

    def close_light():
        if kind == 'light' and not light_falloff:
            out.append('LightFalloffType 0')

    while i < n:
        raw = lines[i]
        s = raw.strip()
        i += 1
        if not s:
            out.append('')
            continue
        parts = s.split()
        kw = parts[0]
        if kw in ('LoadObject', 'AddNullObject', 'AddLight', 'AddCamera', 'AddBone'):
            close_light()
            kind = {'AddLight': 'light', 'AddCamera': 'camera'}.get(kw, 'object')
            light_falloff = None
            out.append(s)
            continue
        if kw in ('ShowCamera', 'CameraMotion') and kind != 'camera':
            close_light()                   # LightWave 5 has no AddCamera
            kind = 'camera'
            out.append('AddCamera')
        if kw in _MOTIONS:
            nch, keys, i = _read_rows(lines, i)
            post, i = _end_behavior(lines, i)
            out += [kw, f'NumChannels {nch}']
            for ch in range(nch):
                out.append(f'Channel {ch}')
                out += _envelope(keys, ch, fps, post, rotation=ch in _ROTATION)
            continue
        new_kw = _RENAME.get(kw, kw)
        scale = 1.0 / 255.0 if kw in _COLORS else 1.0
        if '(envelope)' in parts:
            nch, keys, i = _read_rows(lines, i)
            post, i = _end_behavior(lines, i)
            # LightWave 6 keeps a colour envelope as one block per component
            out.append(' '.join([new_kw] + ['(envelope)'] * max(nch, 1)))
            for ch in range(nch):
                out += _envelope(keys, ch, fps, post, scale=scale)
            continue
        if kw in _COLORS:
            vals = _nums(s.split(None, 1)[1] if len(parts) > 1 else '')
            out.append(new_kw + ' ' + ' '.join(f'{v * scale:.6g}' for v in vals))
            continue
        if kw == 'LightFalloff':
            light_falloff = bool(_nums(parts[1])[0]) if len(parts) > 1 else False
            out.append(f'LightFalloffType {1 if light_falloff else 0}')
            continue
        if kw in ('Resolution', 'PixelAspectRatio', 'CustomSize'):
            settings[kw] = [int(v) for v in _nums(' '.join(parts[1:]))] or [0]
            continue
        if kw in ('TargetObject', 'GoalObject') and len(parts) > 1:
            # 1-based object numbers -> version 3 item IDs
            try:
                out.append(f'{new_kw} 1{int(parts[1]) - 1:07x}')
            except ValueError:
                pass
            continue
        if kw == 'EndBehavior':             # stray (motion already consumed it)
            continue
        out.append(new_kw + ('' if len(parts) == 1 else ' ' + s.split(None, 1)[1]))
    close_light()
    (w, h), pa = _frame_size(settings)
    # the camera's frame settings are read from the camera item; append them
    # to the last camera block
    for k in range(len(out) - 1, -1, -1):
        if out[k].startswith('AddCamera'):
            out[k + 1:k + 1] = [f'FrameSize {w} {h}', f'PixelAspect {pa:g}']
            break
    return out
