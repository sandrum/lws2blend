"""Reader for LightWave scene (.lws) files: version 3+ (LW 6 and later),
and LightWave 5 scenes through lwsc1.py.

Produces Item records with motion envelopes and a few type-specific
properties. Envelopes are evaluated with LightWave's own interpolation
rules (TCB / Hermite / Bezier / Linear / Stepped) so a pose at any frame
can be reproduced exactly.
"""
import math

# ---------------------------------------------------------------- envelopes

SHAPE_TCB, SHAPE_HERM, SHAPE_BEZI, SHAPE_LINE, SHAPE_STEP, SHAPE_BEZ2 = range(6)


class Key:
    __slots__ = ('value', 'time', 'shape', 'tension', 'continuity', 'bias',
                 'p4', 'p5', 'p6')

    def __init__(self, vals):
        v = [float(x) for x in vals] + [0.0] * 9
        self.value, self.time = v[0], v[1]
        self.shape = int(v[2])
        self.tension, self.continuity, self.bias = v[3], v[4], v[5]
        self.p4, self.p5, self.p6 = v[6], v[7], v[8]


class Envelope:
    def __init__(self):
        self.keys = []
        self.pre = 1
        self.post = 1

    # Port of the LW SDK reference evaluator (envelope.c by Ernie Wright).
    def _outgoing(self, i):
        k0 = self.keys[i]
        k1 = self.keys[i + 1]
        d = k1.value - k0.value
        if k0.shape == SHAPE_TCB:
            a = (1 - k0.tension) * (1 + k0.continuity) * (1 + k0.bias)
            b = (1 - k0.tension) * (1 - k0.continuity) * (1 - k0.bias)
            if i > 0:
                kp = self.keys[i - 1]
                t = (k1.time - k0.time) / (k1.time - kp.time)
                return t * (a * (k0.value - kp.value) + b * d)
            return b * d
        if k0.shape == SHAPE_LINE:
            if i > 0:
                kp = self.keys[i - 1]
                t = (k1.time - k0.time) / (k1.time - kp.time)
                return t * (k0.value - kp.value + d)
            return d
        if k0.shape in (SHAPE_BEZI, SHAPE_HERM):
            out = k0.continuity  # Hermite/Bezier: p2 = outgoing tangent
            if i > 0:
                kp = self.keys[i - 1]
                out *= (k1.time - k0.time) / (k1.time - kp.time)
            return out
        if k0.shape == SHAPE_BEZ2:
            # slope of the outgoing handle (p3 = time, p4 = value offset)
            out = k0.p4 * (k1.time - k0.time)
            return out / k0.bias if abs(k0.bias) > 1e-5 else out * 1e5
        return 0.0

    def _incoming(self, i):
        k0 = self.keys[i - 1]
        k1 = self.keys[i]
        d = k1.value - k0.value
        if k1.shape == SHAPE_TCB:
            a = (1 - k1.tension) * (1 - k1.continuity) * (1 + k1.bias)
            b = (1 - k1.tension) * (1 + k1.continuity) * (1 - k1.bias)
            if i + 1 < len(self.keys):
                kn = self.keys[i + 1]
                t = (k1.time - k0.time) / (kn.time - k0.time)
                return t * (b * (kn.value - k1.value) + a * d)
            return a * d
        if k1.shape == SHAPE_LINE:
            if i + 1 < len(self.keys):
                kn = self.keys[i + 1]
                t = (k1.time - k0.time) / (kn.time - k0.time)
                return t * (kn.value - k1.value + d)
            return d
        if k1.shape in (SHAPE_BEZI, SHAPE_HERM):
            inc = k1.tension     # Hermite/Bezier: p1 = incoming tangent
            if i + 1 < len(self.keys):
                kn = self.keys[i + 1]
                inc *= (k1.time - k0.time) / (kn.time - k0.time)
            return inc
        if k1.shape == SHAPE_BEZ2:
            # slope of the incoming handle (p1 = time, p2 = value offset)
            inc = k1.continuity * (k1.time - k0.time)
            return inc / k1.tension if abs(k1.tension) > 1e-5 else inc * 1e5
        return 0.0

    @staticmethod
    def _bez2(k0, k1, time):
        """A 2D Bezier span: the handles move in time as well as value, so
        find the curve parameter whose time is `time`, then its value."""
        if k0.shape == SHAPE_BEZ2:
            x1, y1 = k0.time + k0.bias, k0.value + k0.p4
        else:   # the SDK's stand-in handle for a non-BEZ2 key0
            x1, y1 = k0.time + (k1.time - k0.time) / 3.0, k0.value + k0.continuity / 3.0
        x2, y2 = k1.time + k1.tension, k1.value + k1.continuity
        lo, hi = 0.0, 1.0
        for _ in range(64):                     # bisection, as the SDK does
            u = (lo + hi) * 0.5
            v = _bezier(k0.time, x1, x2, k1.time, u)
            if abs(time - v) <= 1e-4:
                break
            if v > time:
                hi = u
            else:
                lo = u
        return _bezier(k0.value, y1, y2, k1.value, u)

    def _wrap(self, time, behavior):
        """Map a time outside the keys back into them for the repeat (2),
        oscillate (3) and offset (4) behaviours, as the SDK's range() does.
        Returns (time, value offset)."""
        first, last = self.keys[0], self.keys[-1]
        span = last.time - first.time
        n = math.floor((time - first.time) / span)     # cycle, < 0 before the keys
        time -= n * span
        offset = 0.0
        if behavior == 3 and n % 2:                    # oscillate: odd cycles run backwards
            time = last.time - time + first.time
        elif behavior == 4:
            offset = n * (last.value - first.value)
        return time, offset

    def evaluate(self, time):
        keys = self.keys
        if not keys:
            return 0.0
        if len(keys) == 1:
            return keys[0].value
        first, last = keys[0], keys[-1]
        span = last.time - first.time
        offset = 0.0
        if time < first.time:
            if self.pre in (0,):                  # reset
                return 0.0
            if self.pre == 1 or span <= 0:        # constant
                return first.value
            if self.pre == 5:                     # linear
                out = self._outgoing(0) / (keys[1].time - first.time)
                return out * (time - first.time) + first.value
            time, offset = self._wrap(time, self.pre)
        elif time > last.time:
            if self.post == 0:
                return 0.0
            if self.post == 1 or span <= 0:
                return last.value
            if self.post == 5:
                inc = self._incoming(len(keys) - 1) / (last.time - keys[-2].time)
                return inc * (time - last.time) + last.value
            time, offset = self._wrap(time, self.post)

        if time <= first.time:
            return first.value + offset
        if time >= last.time:
            return last.value + offset
        i = 1
        while keys[i].time < time:
            i += 1
        k0, k1 = keys[i - 1], keys[i]
        if time == k1.time:
            return k1.value + offset
        t = (time - k0.time) / (k1.time - k0.time)
        shape = k1.shape
        if shape == SHAPE_STEP:
            return k0.value + offset
        if shape == SHAPE_LINE:
            return k0.value + t * (k1.value - k0.value) + offset
        if shape == SHAPE_BEZ2:
            return self._bez2(k0, k1, time) + offset
        out = self._outgoing(i - 1)
        inc = self._incoming(i)
        t2 = t * t
        t3 = t * t2
        h2 = 3.0 * t2 - t3 - t3
        h1 = 1.0 - h2
        h4 = t3 - t2
        h3 = h4 - t2 + t
        return h1 * k0.value + h2 * k1.value + h3 * out + h4 * inc + offset


def _bezier(x0, x1, x2, x3, t):
    s = 1.0 - t
    return s * s * s * x0 + 3 * s * s * t * x1 + 3 * s * t * t * x2 + t * t * t * x3


# ---------------------------------------------------------------- items

class Item:
    def __init__(self, kind, item_id):
        self.kind = kind            # 'object', 'null', 'bone', 'light', 'camera'
        self.id = item_id           # hex string as in the file, e.g. '10000001'
        self.name = ''
        self.path = None            # object file (objects only)
        self.layer = None           # 1-based layer number (objects only)
        self.parent = None          # parent item id
        self.pivot = (0.0, 0.0, 0.0)
        self.pivot_rot = (0.0, 0.0, 0.0)
        self.channels = {}          # channel index -> Envelope
        self.props = {}             # remaining keyword -> list of raw values
        self.prop_envs = {}         # keyword -> [Envelope, ...] for '(envelope)' values
        self.owner = None           # bones: owning object id

    def channel_value(self, ch, time, default=0.0):
        env = self.channels.get(ch)
        return env.evaluate(time) if env else default

    def value(self, key, time=0.0, default=0.0, index=0):
        """A numeric property at a time: its envelope when animated
        ('ZoomFactor (envelope)' followed by an Envelope block), else the
        static value. Never raises on unexpected text."""
        raw = self.props.get(key)
        envs = self.prop_envs.get(key, [])
        if not raw or index >= len(raw[0]):
            return default
        tokens = raw[0]
        if tokens[index] == '(envelope)':
            # the n-th '(envelope)' token uses the n-th Envelope block
            k = tokens[:index].count('(envelope)')
            return envs[k].evaluate(time) if k < len(envs) else default
        try:
            return float(tokens[index])
        except ValueError:
            return default

    def is_animated(self, key):
        return any(len(e.keys) > 1 for e in self.prop_envs.get(key, []))

    def local_motion(self, time):
        """(pos, hpb radians, scale) in LightWave space at the given time."""
        pos = tuple(self.channel_value(c, time) for c in (0, 1, 2))
        rot = tuple(self.channel_value(c, time) for c in (3, 4, 5))
        scl = tuple(self.channel_value(c, time, 1.0) for c in (6, 7, 8))
        return pos, rot, scl


def item_ref(value):
    """Normalize an item reference (TargetItem, GoalObject, ...) to an ID."""
    if value is None:
        return None
    v = str(value).strip()
    if len(v) == 8 and all(c in '0123456789abcdefABCDEF' for c in v):
        return v.lower()
    try:
        return '1%07x' % int(v)          # older scenes: object index
    except ValueError:
        return None


def bone_limit(item):
    """How many bones may move one point of this object; 0 for no limit.
    LightWave 2019 writes NumLimitedBones whatever the bone mode is, but only
    uses it in Limited Bones mode (BoneMode 0 full, 1 full with morphed
    positions, 2 faster, 3 limited)."""
    if item.value('BoneMode', default=3) != 3:
        return 0
    return int(item.value('NumLimitedBones'))


def _modern_falloff(sc):
    """Scene version 8 (LightWave 2019) has only two light falloffs: off (0)
    and on, which is inverse distance squared. Write it as the older code for
    that, 3; in older scenes 1 is linear. Older scenes leave the line out
    for a light that does not fade (measured), so write the 0."""
    if sc.version < 8:
        for it in sc.items:
            if it.kind == 'light':
                it.props.setdefault('LightFalloffType', [['0']])
        return
    for it in sc.items:
        if it.kind == 'light' and it.value('LightFalloffType') != 0:
            it.props['LightFalloffType'] = [['3']]


class Scene:
    def __init__(self):
        self.items = []
        self.by_id = {}
        self.settings = {}          # scene-level keyword -> raw values
        self.fps = 30.0
        self.current_camera = 0
        self.cameras = []
        self.clips = []
        self.prop_envs = {}
        self.missing_objects = {}   # set by the importer: path -> reason

    def item(self, item_id):
        return self.by_id.get(item_id)


_BONE_KEY_PREFIXES = (
    'Bone', 'ShowBone', 'IK', 'Goal', 'Ctrl', 'PathAlign', 'Pivot', 'ParentItem',
    'Spline', 'UseIK', 'HController', 'PController', 'BController', 'HLimits',
    'PLimits', 'BLimits', 'HJoint', 'PJoint', 'BJoint', 'FullTimeIK', 'KeepGoal',
    'NumChannels', 'Channel', 'Muscle', 'JointComp', 'Twist', 'LockedChannels',
    'SchematicPosition', 'ItemActive', 'HStiffness', 'PStiffness', 'BStiffness',
    'ItemColor', 'ItemExpand', 'Group', 'Hide', 'BoneWeight', 'BoneNormal',
    'ScaleBoneStrength', 'Motion', 'BoneMotion', 'UseMorphedPositions')

_ITEM_STARTS = ('LoadObjectLayer', 'LoadObject', 'AddNullObject', 'AddBone',
                'AddLight', 'AddCamera')


def read_lws(path):
    with open(path, 'r', encoding='latin-1') as f:
        lines = [l.rstrip('\r\n') for l in f]
    if not lines or lines[0].strip() != 'LWSC':
        raise ValueError(f'{path}: not a LightWave scene')
    try:
        version = int(lines[1].strip())
    except (IndexError, ValueError):
        version = 0
    if version < 3:                     # LightWave 5 and earlier
        from .lwsc1 import upgrade
        lines = upgrade(lines)
    sc = Scene()
    sc.version = version
    cur = None
    last_object = None
    obj_index = 0
    pending_channel = None
    pending_prop = None             # (item or scene, keyword) awaiting Envelope blocks
    i = 2
    n = len(lines)
    while i < n:
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        parts = line.split()
        kw = parts[0]

        if kw == '{' and len(parts) > 1 and parts[1] == 'Envelope':
            env, i = _read_envelope(lines, i)
            if cur is not None and pending_channel is not None:
                cur.channels[pending_channel] = env
            elif pending_prop is not None:
                owner, key = pending_prop
                owner.prop_envs.setdefault(key, []).append(env)
            pending_channel = None
            continue
        if kw == '{':                       # some other block: skip balanced
            depth = 1
            if lines[i - 2].strip() == 'BGImage':
                # the compositing background picture, kept as raw lines
                body = sc.settings['BGImage'] = []
            else:
                body = None
            while i < n and depth:
                s = lines[i].strip()
                if body is not None:
                    body.append(s)
                if s.startswith('{'):
                    depth += 1
                elif s.startswith('}'):
                    depth -= 1
                i += 1
            continue
        if kw == 'Plugin':
            # keep plugin bodies as raw lines (lights, environments, ...)
            body = []
            while i < n and lines[i].strip() != 'EndPlugin':
                body.append(lines[i].strip())
                i += 1
            i += 1
            enabled = True
            if i < n and lines[i].strip().startswith('PluginEnabled'):
                enabled = lines[i].strip().split()[-1] != '0'
                i += 1
            pclass = parts[1] if len(parts) > 1 else ''
            pname = parts[3] if len(parts) > 3 else ''
            owner = cur
            if owner is not None and owner.kind == 'bone' and pclass not in ('ItemMotionHandler',):
                owner = sc.by_id.get(owner.owner, owner)
            # environment/image filters etc. are scene-level even though they
            # appear after the last item in the file
            if pclass in ('EnvironmentHandler', 'ImageFilterHandler', 'PixelFilterHandler',
                          'VolumetricHandler', 'MasterHandler', 'GlobalIlluminationHandler',
                          'VolumeIntegratorHandler', 'ExtRendererHandler', 'VirtualStudio'):
                owner = None
            store = owner.props if owner is not None else sc.settings
            store.setdefault('Plugin', []).append((pclass, pname, body))
            if not enabled:
                store.setdefault('PluginDisabled', []).append((pclass, pname))
            continue

        if kw in _ITEM_STARTS:
            # LightWave 9.6+ writes an item ID after the keyword; older
            # scenes don't, and IDs are implied by item order.
            def has_id(tok):
                return len(tok) == 8 and all(c in '0123456789abcdefABCDEF' for c in tok)
            if kw == 'LoadObjectLayer':
                rest = line.split(' ', 3)
                if len(rest) >= 4 and has_id(rest[2]):
                    cur = Item('object', rest[2].lower())
                    cur.path = rest[3]
                else:
                    cur = Item('object', '1%07x' % obj_index)
                    cur.path = line.split(' ', 2)[2]
                cur.layer = int(rest[1])
            elif kw == 'LoadObject':
                cur = Item('object', '1%07x' % obj_index)
                cur.layer = 1
                cur.path = line.split(' ', 1)[1]
            elif kw == 'AddNullObject':
                rest = line.split(' ', 2)
                if len(rest) >= 2 and has_id(rest[1]):
                    cur = Item('null', rest[1].lower())
                    cur.name = rest[2] if len(rest) > 2 else 'Null'
                else:
                    cur = Item('null', '1%07x' % obj_index)
                    cur.name = line.split(' ', 1)[1] if len(rest) > 1 else 'Null'
            elif kw == 'AddBone':
                owner_idx = int(last_object[1:], 16) if last_object else 0
                bone_idx = sum(1 for it in sc.items if it.kind == 'bone' and it.owner == last_object)
                bid = parts[1].lower() if len(parts) > 1 and has_id(parts[1]) else \
                    '4%03x%04x' % (bone_idx, owner_idx)
                cur = Item('bone', bid)
                cur.owner = last_object
            elif kw == 'AddLight':
                lid = parts[1].lower() if len(parts) > 1 and has_id(parts[1]) else \
                    '2%07x' % sum(1 for it in sc.items if it.kind == 'light')
                cur = Item('light', lid)
            elif kw == 'AddCamera':
                cid = parts[1].lower() if len(parts) > 1 and has_id(parts[1]) else \
                    '3%07x' % len(sc.cameras)
                cur = Item('camera', cid)
                sc.cameras.append(cur)
            if cur.kind in ('object', 'null'):
                last_object = cur.id
                obj_index += 1
            sc.items.append(cur)
            sc.by_id[cur.id] = cur
            continue

        if kw == 'BGImage':                 # its clip block follows
            continue
        if kw == 'Channel' and cur is not None:
            pending_channel = int(parts[1])
            continue
        pending_prop = None

        # After an object's bones, LightWave resumes the object's own settings;
        # anything that is not a bone keyword belongs to the owning object.
        if cur is not None and cur.kind == 'bone' and not kw.startswith(_BONE_KEY_PREFIXES):
            cur = sc.by_id.get(cur.owner, cur)
        target = cur.props if cur is not None else sc.settings
        if '(envelope)' in parts:
            pending_prop = (cur if cur is not None else sc, kw)
        if cur is not None:
            if kw == 'ParentItem':
                cur.parent = parts[1].lower()
                continue
            if kw == 'ParentObject':          # LightWave 5 style: 1-based object index
                cur.parent = '1%07x' % (int(parts[1]) - 1)
                continue
            if kw == 'PivotPosition':
                cur.pivot = tuple(float(x) for x in parts[1:4])
                continue
            if kw == 'PivotRotation':
                cur.pivot_rot = tuple(float(x) for x in parts[1:4])
                continue
            if kw in ('BoneName', 'LightName', 'CameraName'):
                cur.name = line.split(' ', 1)[1] if len(parts) > 1 else ''
                continue
        # scene-level keys that appear after items (render/camera globals)
        if kw in ('CurrentCamera',):
            sc.current_camera = int(parts[1])
        if kw == 'FramesPerSecond':
            sc.fps = float(parts[1])
        target.setdefault(kw, []).append(parts[1:])
        if cur is None:
            continue
    _modern_falloff(sc)
    return sc


def _read_envelope(lines, i):
    env = Envelope()
    count = int(lines[i].strip())
    i += 1
    for _ in range(count):
        p = lines[i].split()
        i += 1
        env.keys.append(Key(p[1:]))
    while i < len(lines):
        s = lines[i].strip()
        i += 1
        if s.startswith('Behaviors'):
            p = s.split()
            env.pre, env.post = int(p[1]), int(p[2])
        elif s.startswith('}'):
            break
    return env, i
