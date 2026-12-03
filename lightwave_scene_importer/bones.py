"""LightWave bones -> Blender armature, weights and IK.

LightWave bones point down their local +Z; Blender bones point down +Y.
Converting a LightWave frame with the usual Y/Z swap (M -> C M C) maps the
LightWave bone axis onto Blender's bone axis, so rest and pose matrices
convert with the same rule as everything else in the scene.
"""
import math

import bpy

from .lws import item_ref
import numpy as np
from mathutils import Matrix

C4 = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)


def _rot_hpb(h, p, b):
    ch, sh, cp, sp, cb, sb = (math.cos(h), math.sin(h), math.cos(p),
                              math.sin(p), math.cos(b), math.sin(b))
    ry = np.array([[ch, 0, sh], [0, 1, 0], [-sh, 0, ch]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    rz = np.array([[cb, -sb, 0], [sb, cb, 0], [0, 0, 1]])
    return ry @ rx @ rz


def _trs(pos, hpb, scl=(1, 1, 1)):
    m = np.eye(4)
    m[:3, :3] = _rot_hpb(*hpb) @ np.diag(scl)
    m[:3, 3] = pos
    return m


def _conv(m):
    return C4 @ m @ C4


def _f(item, key, default):
    v = item.props.get(key)
    return float(v[0][0]) if v else default


def _vec(item, key, default=(0.0, 0.0, 0.0)):
    v = item.props.get(key)
    return tuple(float(x) for x in v[0][:3]) if v else default


class BoneInfo:
    def __init__(self, item):
        self.item = item
        self.rest_local = _trs(_vec(item, 'BoneRestPosition'),
                               [math.radians(a) for a in _vec(item, 'BoneRestDirection')])
        self.length = _f(item, 'BoneRestLength', 1.0)
        self.strength = _f(item, 'BoneStrength', 1.0)
        self.scale_strength = _f(item, 'ScaleBoneStrength', 1.0) != 0
        self.active = item.props.get('BoneActive', [['1']])[0][0] != '0'
        self.weight_map = (item.props.get('BoneWeightMapName') or [[None]])[0]
        self.weight_map = ' '.join(self.weight_map) if self.weight_map[0] else None
        self.weight_only = _f(item, 'BoneWeightMapOnly', 0) != 0
        self.ik_rot = any(item.props.get(k, [['0']])[0][0] == '3'
                          for k in ('HController', 'PController', 'BController'))
        self.anchor = item.props.get('IKAnchor', [['0']])[0][0] == '1'
        self.goal = item_ref((item.props.get('GoalObject') or item.props.get('GoalItem') or [[None]])[0][0])
        self.rest_obj = None      # rest matrix in object (mesh) coordinates
        self.name = None


def _rest_in_object(binfo, by_id):
    if binfo.rest_obj is None:
        par = by_id.get(binfo.item.parent)
        if par is not None:
            binfo.rest_obj = _rest_in_object(par, by_id) @ binfo.rest_local
        else:
            binfo.rest_obj = binfo.rest_local
    return binfo.rest_obj


def _segment_distance(points, a, b):
    ab = b - a
    denom = float(ab @ ab) or 1e-12
    t = np.clip(((points - a) @ ab) / denom, 0.0, 1.0)
    proj = a + t[:, None] * ab
    return np.linalg.norm(points - proj, axis=1)


# LightWave Bone Falloff Type: Inverse Distance ^1, ^2, ^4 ... ^128
def _falloff_exponent(kind):
    return 2.0 ** int(kind)


def compute_weights(owner_item, bones, layer, pivot):
    """Vertex weights per bone using LightWave's rules: weight-map bones use
    their map, other bones use strength / distance^falloff, limited to the N
    strongest bones, normalized."""
    pts = layer.points.astype(np.float64)
    n = len(pts)
    exp = _falloff_exponent(int(_f(owner_item, 'BoneFalloffType', 1)))
    limit = int(_f(owner_item, 'NumLimitedBones', 0))
    logw = np.full((len(bones), n), -np.inf)
    for k, b in enumerate(bones):
        if not b.active:
            continue
        rest = b.rest_obj
        a = rest[:3, 3]
        tip = (rest @ np.array([0, 0, b.length, 1.0]))[:3]
        s = b.strength * (b.length if b.scale_strength else 1.0)
        if s <= 0:
            continue
        if b.weight_map and b.weight_map in layer.weight_maps:
            wm = layer.weight_maps[b.weight_map]
            w = np.zeros(n)
            idx = np.fromiter(wm.keys(), dtype=np.int64, count=len(wm))
            w[idx] = np.fromiter(wm.values(), dtype=np.float64, count=len(wm))
            if not b.weight_only:
                d = np.maximum(_segment_distance(pts, a, tip), 1e-6)
                w = w * s / d ** min(exp, 2.0)   # weight map scaled by distance
            with np.errstate(divide='ignore'):
                logw[k] = np.log(np.maximum(w, 0.0))
        else:
            d = np.maximum(_segment_distance(pts, a, tip), 1e-6)
            logw[k] = math.log(s) - exp * np.log(d)
    if limit > 0 and limit < len(bones):
        cut = np.partition(logw, -limit, axis=0)[-limit]
        logw[logw < cut[None, :]] = -np.inf
    mx = logw.max(axis=0)
    mx[~np.isfinite(mx)] = 0.0
    w = np.exp(logw - mx[None, :])
    tot = w.sum(axis=0)
    tot[tot == 0] = 1.0
    return w / tot[None, :]


def build_armature(owner_item, bone_items, mesh_ob, layer, sc, coll, frame_range,
                   fps, bl_of, log=print):
    """Create an armature for one LightWave object and bind its mesh(es)."""
    by_id = {b.id: BoneInfo(b) for b in bone_items}
    order = list(by_id.values())
    for b in order:
        _rest_in_object(b, by_id)
    pivot = np.asarray(owner_item.pivot, dtype=float)
    to_pivot = np.eye(4)
    to_pivot[:3, 3] = -pivot

    name = (mesh_ob.name if mesh_ob else owner_item.id) + '.Bones'
    arm = bpy.data.armatures.new(name)
    aob = bpy.data.objects.new(name, arm)
    coll.objects.link(aob)
    aob.show_in_front = True
    owner_ob = bl_of.get(owner_item.id)
    aob.parent = owner_ob                     # bones are children of the object
    aob.matrix_parent_inverse = Matrix.Identity(4)

    # ---- edit bones (rest pose), in armature space = object space - pivot
    view_layer = bpy.context.view_layer
    for o in view_layer.objects:
        o.select_set(False)
    view_layer.objects.active = aob
    aob.hide_set(False)
    bpy.ops.object.mode_set(mode='EDIT')
    used = set()
    for k, b in enumerate(order):
        base = b.item.name or 'Bone'
        nm = base if base not in used else f'{base}.{k:03d}'
        used.add(nm)
        b.name = nm
        eb = arm.edit_bones.new(nm)
        m = _conv(to_pivot @ b.rest_obj)
        eb.head = (0, 0, 0)
        eb.tail = (0, max(b.length, 1e-4), 0)
        eb.matrix = Matrix(m.tolist())
        eb.use_deform = b.active
    for b in order:
        par = by_id.get(b.item.parent)
        if par is not None:
            arm.edit_bones[b.name].parent = arm.edit_bones[par.name]
    bpy.ops.object.mode_set(mode='OBJECT')

    # ---- pose: basis = rest_local^-1 * current_local (both LightWave space)
    def pose_at(t):
        for b in order:
            pos, rot, scl = b.item.local_motion(t)
            cur = _trs(pos, rot, scl)
            basis = _conv(np.linalg.inv(b.rest_local) @ cur)
            pb = aob.pose.bones[b.name]
            pb.matrix_basis = Matrix(basis.tolist())

    for b in order:
        aob.pose.bones[b.name].rotation_mode = 'QUATERNION'
    animated = any(len(e.keys) > 1 for b in order for e in b.item.channels.values())
    if animated and frame_range:
        for f in range(frame_range[0], frame_range[1] + 1):
            pose_at(f / fps)
            for b in order:
                if not any(len(e.keys) > 1 for e in b.item.channels.values()):
                    continue
                pb = aob.pose.bones[b.name]
                pb.keyframe_insert('location', frame=f, group=b.name)
                pb.keyframe_insert('rotation_quaternion', frame=f, group=b.name)
                pb.keyframe_insert('scale', frame=f, group=b.name)

    # ---- IK: LightWave goal -> Blender IK constraint
    # Verified against a LightWave render: the goaled bone's tip reaches the
    # goal, the chain runs up through parents and includes the first IK
    # anchor it meets, and every bone in that chain is solved.
    for b in order:
        if not b.goal:
            continue
        target = bl_of.get(b.goal)
        if target is None:
            continue
        chain = 0
        cur = b
        while cur is not None:
            chain += 1
            if cur.anchor:
                break
            cur = by_id.get(cur.item.parent)
        pb = aob.pose.bones[b.name]
        con = pb.constraints.new('IK')
        con.name = 'LW IK'
        con.target = target
        con.chain_count = chain
        con.use_tail = True
        con.use_stretch = False
        con.iterations = 500
        strength = _f(b.item, 'GoalStrength', 1.0)
        con.influence = max(0.0, min(1.0, strength)) if strength <= 1 else 1.0
        log(f'IK: {name} {b.name} -> {target.name}, chain {chain} bones')

    # ---- bind meshes with LightWave-style weights
    weights = compute_weights(owner_item, order, layer, pivot)
    for ob in [mesh_ob] + [c for c in (mesh_ob.children if mesh_ob else [])
                            if c.type == 'MESH' and c.name.endswith('.subpatch')]:
        if ob is None or ob.type != 'MESH':
            continue
        me = ob.data
        lw_index = me.attributes.get('lw_point')
        if lw_index is None:
            continue
        idx = np.empty(len(me.vertices), dtype=np.int32)
        lw_index.data.foreach_get('value', idx)
        for k, b in enumerate(order):
            w = weights[k, idx]
            nz = np.nonzero(w > 1e-4)[0]
            if not len(nz):
                continue
            vg = ob.vertex_groups.new(name=b.name)
            q = np.round(w[nz], 3)
            for wv in np.unique(q):
                vg.add(nz[q == wv].tolist(), float(wv), 'REPLACE')
        # added before any Subdivision modifier, so bones deform the cage
        # first, like LightWave
        mod = ob.modifiers.new('LW Bones', 'ARMATURE')
        mod.object = aob
        mod.use_vertex_groups = True
    return aob, pose_at
