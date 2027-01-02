"""Build a Blender scene from a LightWave .lws scene.

LightWave is Y-up and left-handed; Blender is Z-up and right-handed.
Swapping Y and Z converts one to the other (it is a mirror, which is
exactly the handedness change), so:

    point (x, y, z)_LW            -> (x, z, y)_Blender
    heading/pitch/bank (H, P, B)  -> Euler 'YXZ' (-P, -B, -H)
    scale (sx, sy, sz)            -> (sx, sz, sy)

Item pivots become Blender object origins: mesh data is stored relative
to the pivot, and the object's local transform is LightWave's
T(position) * R(HPB) * S(scale). Children are parented directly, so the
hierarchy and channels in Blender read the same as in LightWave.
"""
import math
import os
import time

import bpy
import numpy as np
from mathutils import Matrix, Euler, Vector

from .lwo3 import read_lwo
from .lws import read_lws, item_ref
from .content import ContentResolver, guess_content_dir
from .bones import build_armature
from .layers import POSITION_ATTR, WEIGHT_ATTR
from .ik import apply_object_ik, find_goals
from .materials import MaterialBuilder, read_surfaces
from .lights import legacy_gain, make_light, setup_world, setup_render, uses_radiosity


def lw_to_bl(v):
    return (v[0], v[2], v[1])


def _log(msg):
    print(f'[lws2blend] {msg}', flush=True)


# ------------------------------------------------------------- meshes

def _build_mesh(name, layer, polys_idx, pivot, tags, uv_names):
    pts = layer.points
    if len(polys_idx) == 0:
        return None
    # keep only the points this subset uses
    used = np.unique(np.concatenate([np.asarray(layer.polys[i], dtype=np.int64)
                                     for i in polys_idx]))
    remap = np.full(len(pts), -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    v = pts[used].astype(np.float64) - np.asarray(pivot, dtype=np.float64)
    verts = v[:, [0, 2, 1]]                       # LW -> Blender axes

    loop_vert_lw = []
    loop_poly_lw = []
    counts = []
    for pi in polys_idx:
        # The Y/Z swap is a mirror, so keep faces pointing outward by
        # reversing the winding (first vertex kept in place).
        p = layer.polys[pi]
        poly = (p[0],) + tuple(reversed(p[1:]))
        loop_vert_lw.extend(poly)
        loop_poly_lw.extend([pi] * len(poly))
        counts.append(len(poly))
    loop_vert_lw = np.asarray(loop_vert_lw, dtype=np.int64)
    counts = np.asarray(counts, dtype=np.int64)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])

    me = bpy.data.meshes.new(name)
    me.vertices.add(len(verts))
    me.vertices.foreach_set('co', verts.astype(np.float32).ravel())
    me.loops.add(len(loop_vert_lw))
    me.loops.foreach_set('vertex_index', remap[loop_vert_lw].astype(np.int32))
    me.polygons.add(len(counts))
    me.polygons.foreach_set('loop_start', starts.astype(np.int32))
    # material index per polygon = surface slot
    if layer.surf_tag is not None:
        st = layer.surf_tag[np.asarray(polys_idx)]
        slot = np.array([tags.get(int(t), 0) for t in st], dtype=np.int32)
        me.polygons.foreach_set('material_index', slot)

    # UVs: discontinuous (VMAD) values override per-vertex (VMAP) values
    for uvname in uv_names:
        cont = layer.uv_maps.get(uvname, {})
        disc = layer.uv_discont.get(uvname, {})
        if not cont and not disc:
            continue
        uvs = np.zeros((len(loop_vert_lw), 2), dtype=np.float32)
        for li, (vi, pi) in enumerate(zip(loop_vert_lw.tolist(), loop_poly_lw)):
            uv = disc.get((vi, pi))
            if uv is None:
                uv = cont.get(vi)
            if uv is not None:
                uvs[li] = uv
        lay = me.uv_layers.new(name=uvname)
        if lay is None:                     # Blender has room for 8
            _log(f'  {me.name}: UV map {uvname!r} left out (Blender holds 8 per mesh)')
            continue
        lay.data.foreach_set('uv', uvs.ravel())

    # custom normals (LightWave NORM vertex maps)
    if layer.normal_disc or layer.normal_map:
        nrm = np.zeros((len(loop_vert_lw), 3), dtype=np.float32)
        nd, nm = layer.normal_disc, layer.normal_map
        for li, (vi, pi) in enumerate(zip(loop_vert_lw.tolist(), loop_poly_lw)):
            n = nd.get((vi, pi)) or nm.get(vi)
            if n is not None:
                nrm[li] = (n[0], n[2], n[1])
        me.update(calc_edges=True)
        try:
            me.normals_split_custom_set(nrm.tolist())
        except Exception as e:
            _log(f'custom normals skipped on {name}: {e}')

    # morph maps -> shape keys (relative MORF and absolute SPOT)
    if layer.morph_maps:
        ob_tmp = bpy.data.objects.new('_tmp_shape', me)
        ob_tmp.shape_key_add(name='Basis', from_mix=False)
        base = verts.astype(np.float32)
        for mname, (kind, vals) in sorted(layer.morph_maps.items()):
            sk = ob_tmp.shape_key_add(name=mname, from_mix=False)
            co = base.copy()
            for vi, d in vals.items():
                k = remap[vi] if vi < len(remap) else -1
                if k < 0:
                    continue
                if kind == 'MORF':
                    co[k] += (d[0], d[2], d[1])
                else:
                    co[k] = (d[0] - pivot[0], d[2] - pivot[2], d[1] - pivot[1])
            sk.data.foreach_set('co', co.ravel())
        bpy.data.objects.remove(ob_tmp)

    # remember each vertex's LightWave point index (bones, morphs, weights)
    att = me.attributes.new('lw_point', 'INT', 'POINT')
    att.data.foreach_set('value', used.astype(np.int32))

    me.update(calc_edges=True)
    me.validate(clean_customdata=False)
    return me


def _apply_smoothing(me):
    """LightWave smooths each surface up to its smoothing angle (SMAN)."""
    angles = [m.get('lw_smoothing', 0.0) if m else 0.0 for m in me.materials]
    if not angles or not len(me.polygons):
        return
    ang = np.array(angles, dtype=np.float32)
    mi = np.zeros(len(me.polygons), dtype=np.int32)
    me.polygons.foreach_get('material_index', mi)
    mi = np.clip(mi, 0, len(ang) - 1)
    smooth = ang[mi] > 0
    me.polygons.foreach_set('use_smooth', smooth)
    if smooth.any():
        a = float(ang[ang > 0].max())
        try:
            me.set_sharp_from_angle(angle=min(a, math.pi))
        except Exception:
            pass


def _add_lw_position(me, layer, polys_idx):
    """Original LightWave object-space point positions (Blender axis
    order), for projected and procedural textures."""
    used = np.unique(np.concatenate([np.asarray(layer.polys[i], dtype=np.int64)
                                     for i in polys_idx]))
    pos = layer.points[used].astype(np.float32)[:, [0, 2, 1]]
    attr = me.attributes.new(POSITION_ATTR, 'FLOAT_VECTOR', 'POINT')
    attr.data.foreach_set('vector', pos.ravel())


def _add_weight_maps(me, layer, polys_idx, names):
    """LightWave weight maps as point attributes, for gradient layers."""
    used = np.unique(np.concatenate([np.asarray(layer.polys[i], dtype=np.int64)
                                     for i in polys_idx]))
    where = {int(p): k for k, p in enumerate(used)}
    for name in names:
        w = np.zeros(len(used), np.float32)
        for p, v in layer.weight_maps.get(name, {}).items():
            k = where.get(int(p))
            if k is not None:
                w[k] = v
        attr = me.attributes.new(WEIGHT_ATTR + name, 'FLOAT', 'POINT')
        attr.data.foreach_set('value', w)


def _uv_size(obj, surf, uvname, sample=2000):
    """Metres one UV tile covers on a surface: the median over its polygons
    (a sample of them on big meshes), or 1.0 if it has no such UVs."""
    sizes = []
    for layer in obj.layers:
        cont = layer.uv_maps.get(uvname, {})
        disc = layer.uv_discont.get(uvname, {})
        if layer.surf_tag is None or not (cont or disc) or surf not in obj.tags:
            continue
        polys = np.flatnonzero(layer.surf_tag == obj.tags.index(surf))
        for pi in polys[::max(1, len(polys) // sample)].tolist():
            vs = layer.polys[pi]
            uv = [disc.get((v, pi)) or cont.get(v) for v in vs]
            if len(vs) < 3 or None in uv:
                continue
            p = layer.points[list(vs)].astype(float)
            uv = np.array(uv, dtype=float)
            area = np.linalg.norm(np.cross(p[1:-1] - p[0], p[2:] - p[0]).sum(axis=0))
            a, b = uv[1:-1] - uv[0], uv[2:] - uv[0]
            uv_area = abs((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum())
            if area > 0 and uv_area > 1e-12:
                sizes.append((area / uv_area) ** 0.5)
    return float(np.median(sizes)) if sizes else 1.0


class MeshCache:
    def __init__(self, resolver, matbuilder=None):
        self.resolver = resolver
        self.matbuilder = matbuilder
        self.surfaces = {}          # path -> {name: LWSurface}
        self.objects = {}           # path -> LWObject
        self.meshes = {}            # (path, layer, pivot) -> (face_mesh, patch_mesh)
        self.materials = {}         # (path, surface) -> material
        self.missing = {}           # path -> reason the object couldn't be read

    def lwo(self, path):
        if path not in self.objects:
            full = self.resolver.resolve(path)
            if full is None:
                raise FileNotFoundError(path)
            t = time.time()
            self.objects[path] = read_lwo(full)
            self.objects[path]._full = full
            _log(f'read {path} ({time.time() - t:.1f}s)')
        return self.objects[path]

    def surface_slots(self, path, layer):
        obj = self.lwo(path)
        if layer.surf_tag is None:
            return [], {}
        used = sorted(set(int(t) for t in np.unique(layer.surf_tag) if t >= 0))
        names = [obj.tags[t] if t < len(obj.tags) else f'tag{t}' for t in used]
        return names, {t: k for k, t in enumerate(used)}

    def surface(self, path, name):
        if path not in self.surfaces:
            full = self.lwo(path)._full
            try:
                self.surfaces[path] = read_surfaces(full)
            except Exception as e:                      # keep importing
                _log(f'surface read failed for {path}: {e}')
                self.surfaces[path] = {}
        return self.surfaces[path].get(name)

    def material(self, path, surf):
        key = (path, surf)
        if key not in self.materials:
            m = bpy.data.materials.new(surf)
            m['lw_object'] = path
            m['lw_surface'] = surf
            lws = self.surface(path, surf)
            if self.matbuilder is not None:
                try:
                    obj = self.lwo(path)
                    self.matbuilder.build(m, lws, os.path.dirname(obj._full),
                                          lambda uv: _uv_size(obj, surf, uv))
                except Exception as e:
                    _log(f'material {surf} ({path}) failed: {e}')
            if lws is not None:
                m['lw_smoothing'] = lws.smoothing or 0.0
                m.use_backface_culling = False
            self.materials[key] = m
        return self.materials[key]

    def get(self, path, layer_no, pivot):
        key = (path, layer_no, tuple(round(x, 6) for x in pivot))
        if key in self.meshes:
            return self.meshes[key]
        if path in self.missing:
            return (None, None, None)
        try:
            obj = self.lwo(path)
        except Exception as e:                  # missing or unreadable: skip it
            self.missing[path] = ('not found' if isinstance(e, FileNotFoundError)
                                  else f'{type(e).__name__}: {e}')
            _log(f'object {path} skipped ({self.missing[path]})')
            return (None, None, None)
        layer = next((l for l in obj.layers if l.number == layer_no - 1), None)
        if layer is None:
            self.meshes[key] = (None, None, None)
            return self.meshes[key]
        names, slot_of = self.surface_slots(path, layer)
        uv_names = sorted(set(layer.uv_maps) | set(layer.uv_discont))
        face_idx = [i for i, t in enumerate(layer.poly_type) if t in ('FACE',)]
        ptch_idx = [i for i, t in enumerate(layer.poly_type) if t in ('PTCH', 'SUBD')]
        base = os.path.splitext(os.path.basename(path))[0]
        lname = layer.name or f'Layer{layer_no}'
        fm = _build_mesh(f'{base}:{lname}', layer, face_idx, pivot, slot_of, uv_names)
        pm = _build_mesh(f'{base}:{lname}.subpatch', layer, ptch_idx, pivot, slot_of, uv_names)
        for me in (fm, pm):
            if me is not None:
                for s in names:
                    me.materials.append(self.material(path, s))
                _apply_smoothing(me)
                idx = face_idx if me is fm else ptch_idx
                if any(m.get('lw_uses_position') for m in me.materials if m):
                    _add_lw_position(me, layer, idx)
                wmaps = {w for m in me.materials if m for w in m.get('lw_weight_maps', [])}
                if wmaps:
                    _add_weight_maps(me, layer, idx, wmaps)
        self.meshes[key] = (fm, pm, layer)
        return self.meshes[key]


# ------------------------------------------------------------- transforms

def _apply_motion(bobj, item, frame_range, fps):
    """Set the pose at the current frame and bake LW envelopes to keys."""
    bobj.rotation_mode = 'YXZ'
    # LightWave pivot rotation (degrees): rotation channels are measured
    # relative to it, i.e. T * Rpivot * R * S. Blender's delta rotation is
    # applied after the regular rotation in exactly that order, so the
    # rotation channels keep LightWave's values.
    ph, pp, pb = (math.radians(a) for a in item.pivot_rot)
    if ph or pp or pb:
        bobj.delta_rotation_euler = (-pp, -pb, -ph)

    def setv(t):
        (x, y, z), (h, p, b), (sx, sy, sz) = item.local_motion(t)
        bobj.location = (x, z, y)
        bobj.rotation_euler = (-p, -b, -h)
        bobj.scale = (sx, sz, sy)

    animated = any(len(e.keys) > 1 for e in item.channels.values())
    if animated and frame_range:
        f0, f1 = frame_range
        frames = np.arange(f0, f1 + 1)
        vals = np.array([[c for grp in item.local_motion(f / fps) for c in grp]
                         for f in frames])
        # columns: x y z h p b sx sy sz  -> Blender paths
        mapping = [('location', 0, 0, 1), ('location', 1, 2, 1), ('location', 2, 1, 1),
                   ('rotation_euler', 0, 4, -1), ('rotation_euler', 1, 5, -1),
                   ('rotation_euler', 2, 3, -1),
                   ('scale', 0, 6, 1), ('scale', 1, 8, 1), ('scale', 2, 7, 1)]
        if bobj.animation_data is None:
            bobj.animation_data_create()
        act = bpy.data.actions.new(f'{bobj.name}Action')
        bobj.animation_data.action = act
        for path, idx, col, sign in mapping:
            lwch = col
            env = item.channels.get(lwch)
            if env is None or len(env.keys) < 2:
                continue
            fc = act.fcurve_ensure_for_datablock(bobj, path, index=idx)
            fc.keyframe_points.add(len(frames))
            co = np.empty(2 * len(frames), dtype=np.float32)
            co[0::2] = frames
            co[1::2] = sign * vals[:, col]
            fc.keyframe_points.foreach_set('co', co)
            fc.keyframe_points.foreach_set(
                'interpolation', [1] * len(frames))      # LINEAR between baked frames
            fc.update()
    return setv


# ------------------------------------------------------------- main

def import_lws(lws_path, content_dir=None, frame=None, subdiv_render=None,
               subdiv_view=1, bake_animation=True, collection_name=None,
               build_materials=True, match_color=True, import_lights=True,
               solve_object_ik=False):
    t0 = time.time()
    sc = read_lws(lws_path)
    if not content_dir:
        content_dir = guess_content_dir(lws_path, sc)
    resolver = ContentResolver(content_dir)
    # Scenes from before LightWave's colour management (no ColorSpace lines,
    # LightWave 11 and older) render without any colour conversion: 8-bit
    # images and the output are taken as they are, i.e. linear.
    cs_default = [['"sRGB"']] if _has_color_spaces(sc) else [['"Linear"']]
    cs8 = (sc.settings.get('ColorSpace8BitFiles') or _find_prop(sc, 'ColorSpace8BitFiles')
           or cs_default)[0][0].strip('"')
    ambient = _ambient_light(sc) if import_lights else None
    if ambient:
        _log(f'  ambient light {tuple(round(a, 3) for a in ambient)} added to surfaces')
    matb = MaterialBuilder(resolver, linear_8bit=(cs8.lower() == 'linear') and match_color,
                           log=_log, ambient=ambient,
                           classic_diffuse=match_color,
                           srgb_data=cs8.lower() != 'linear' and match_color,
                           radiosity=uses_radiosity(sc) or not match_color) if build_materials else None
    cache = MeshCache(resolver, matb)
    fps = sc.fps
    scene = bpy.context.scene
    scene.render.fps = int(round(fps))

    first = int(sc.settings.get('FirstFrame', [[1]])[0][0])
    last = int(sc.settings.get('LastFrame', [[first]])[0][0])
    cur_frame = int(sc.settings.get('CurrentFrame', [[first]])[0][0])
    if frame is None:
        # LightWave's "Render Current Frame" (F9) renders CurrentFrame, which
        # is what produced the reference images; use it as the posed frame.
        frame = cur_frame

    # animation range = span of all keys in the scene
    kt = [k.time for it in sc.items
          for e in list(it.channels.values()) + [x for v in it.prop_envs.values() for x in v]
          for k in e.keys]
    frame_range = None
    if bake_animation and kt:
        frame_range = (int(math.floor(min(kt) * fps + 1e-6)),
                       int(math.ceil(max(kt) * fps - 1e-6)))

    # object IK: solve the IK-controlled rotations before anything is posed
    if solve_object_ik:
        ik_frames = list(range(frame_range[0], frame_range[1] + 1)) if frame_range else []
        apply_object_ik(sc, fps, [frame] + ik_frames, log=_log)
    elif find_goals(sc):
        _log(f'  object IK: {len(find_goals(sc))} goals left at their keyframed '
             'angles (enable "Solve object IK" to pull chains onto their goals)')

    lo = min([first, frame] + ([frame_range[0]] if frame_range else []))
    hi = max([last, frame] + ([frame_range[1]] if frame_range else []))
    scene.frame_start, scene.frame_end = lo, hi

    coll = bpy.data.collections.new(collection_name or os.path.basename(lws_path))
    scene.collection.children.link(coll)

    bl_of = {}
    bone_posers = []
    setters = []
    sub_props = {}
    for it in sc.items:
        if it.kind == 'object':
            fm, pm, layer = cache.get(it.path, it.layer, it.pivot)
            lname = (layer.name if layer is not None and layer.name else
                     f'Layer{it.layer}')
            base = os.path.splitext(os.path.basename(it.path))[0]
            name = f'{base}:{lname}'
            data = fm if fm is not None else (pm if pm is not None else None)
            ob = bpy.data.objects.new(name, data)
            coll.objects.link(ob)
            if it.path in cache.missing:
                # keep a placeholder so children, targets and IK still work
                ob.empty_display_type = 'CUBE'
                ob['lw_missing_object'] = it.path
            if fm is not None and pm is not None:
                # patches live in a child object so only they get subdivided
                pob = bpy.data.objects.new(name + '.subpatch', pm)
                coll.objects.link(pob)
                pob.parent = ob
                if it.props.get('ItemActive', [['1']])[0][0] == '0':
                    pob.hide_render = True
                    pob.hide_set(True)
                sub_props[pob] = it
            elif data is pm and pm is not None:
                sub_props[ob] = it
        elif it.kind == 'null':
            ob = bpy.data.objects.new(it.name or 'Null', None)
            ob.empty_display_type = 'PLAIN_AXES'
            coll.objects.link(ob)
        elif it.kind == 'camera':
            cam = bpy.data.cameras.new(it.name or 'Camera')
            ob = bpy.data.objects.new(it.name or 'Camera', cam)
            coll.objects.link(ob)
            _setup_camera(cam, it, frame / fps, frame_range, fps)
        elif it.kind == 'light':
            if import_lights:
                ob = bpy.data.objects.new(it.name or 'Light', make_light(
                    it, log=_log, t=frame / fps, frame_range=frame_range, fps=fps,
                    gain=legacy_gain(sc) if match_color else 1.0))
            else:
                ob = bpy.data.objects.new(it.name or 'Light', None)
                ob.empty_display_type = 'SINGLE_ARROW'
            coll.objects.link(ob)
        elif it.kind == 'bone':
            continue                                              # bones: v2
        ob['lw_item_id'] = it.id
        if it.props.get('ItemActive', [['1']])[0][0] == '0':
            # inactive in LightWave: keep it in the scene, but don't render it
            ob.hide_render = True
            ob.hide_set(True)
        bl_of[it.id] = ob
        if it.kind in ('camera', 'light'):
            # cameras and lights look down +Z in LightWave, -Z in Blender
            setters.append((ob, _camera_motion(ob, it, frame_range, fps), it))
        else:
            setters.append((ob, _apply_motion(ob, it, frame_range, fps), it))

    # parenting (after all items exist)
    for it in sc.items:
        ob = bl_of.get(it.id)
        if ob is None or not it.parent:
            continue
        par = bl_of.get(it.parent)
        if par is not None:
            ob.parent = par
            # LightWave positions children relative to the parent's mesh
            # origin; the Blender parent's origin sits at its pivot, so shift
            # by -pivot. Channels then keep the exact LightWave values.
            pp = sc.by_id[it.parent].pivot
            ob.matrix_parent_inverse = Matrix.Translation(
                (-pp[0], -pp[2], -pp[1]))

    # targeting, render visibility and other per-item options
    for it in sc.items:
        ob = bl_of.get(it.id)
        if ob is None:
            continue
        tgt = item_ref((it.props.get('TargetItem') or [[None]])[0][0])
        if tgt and tgt in bl_of:
            con = ob.constraints.new('TRACK_TO')
            con.name = 'LW Target'
            con.target = bl_of[tgt]
            if it.kind in ('camera', 'light'):
                con.track_axis, con.up_axis = 'TRACK_NEGATIVE_Z', 'UP_Y'
            else:   # LightWave +Z/+Y are Blender +Y/+Z
                con.track_axis, con.up_axis = 'TRACK_Y', 'UP_Z'
        if it.kind != 'object':
            continue
        targets = [ob] + [c for c in ob.children if c.name.endswith('.subpatch')]
        so = it.props.get('ShadowOptions')
        if so:
            bits = int(so[0][0])        # 1 self, 2 cast, 4 receive
            for t in targets:
                t.visible_shadow = bool(bits & 2)
        if it.props.get('UnseenByCamera', [['0']])[0][0] == '1':
            for t in targets:
                t.visible_camera = False
        if it.props.get('UnseenByRays', [['0']])[0][0] == '1':
            for t in targets:
                t.visible_glossy = t.visible_transmission = t.visible_diffuse = False
        if 'ObjectDissolve' in it.props:
            d = it.value('ObjectDissolve', frame / fps, 0.0)
            if it.is_animated('ObjectDissolve'):
                _log(f'  {ob.name}: animated dissolve not converted (value at frame {frame} used)')
            if d >= 1.0:
                for t in targets:
                    t.hide_render = True
            elif d > 0:
                for t in targets:
                    t['lw_dissolve'] = d
                _log(f'  {ob.name}: {d:.0%} dissolve not converted (shown fully)')

    # bones: one armature per LightWave object that owns bones
    bone_groups = {}
    for it in sc.items:
        if it.kind == 'bone' and it.owner:
            bone_groups.setdefault(it.owner, []).append(it)
    for owner_id, bitems in bone_groups.items():
        owner = sc.by_id.get(owner_id)
        mob = bl_of.get(owner_id)
        if owner is None or mob is None or owner.kind != 'object':
            continue
        _, _, layer = cache.get(owner.path, owner.layer, owner.pivot)
        if layer is None:
            continue
        if mob.data is None:
            continue
        # a shared mesh must not get another instance's vertex groups baked
        # into it; give the boned object its own copy
        if mob.data.users > 1:
            mob.data = mob.data.copy()
        aob, pose_at = build_armature(owner, bitems, mob, layer, sc, coll,
                                      frame_range, fps, bl_of, log=_log)
        bone_posers.append(pose_at)

    # subdivision for LightWave subpatches
    for ob, it in sub_props.items():
        lvl = it.props.get('SubPatchLevel', [['3', '3']])[0]   # LightWave default
        mod = ob.modifiers.new('Subpatch', 'SUBSURF')
        mod.levels = min(int(lvl[0]), subdiv_view) if subdiv_view is not None else int(lvl[0])
        mod.render_levels = min(int(lvl[1]), subdiv_render) if subdiv_render is not None else int(lvl[1])
        mod.boundary_smooth = 'ALL'

    # pose at the requested frame
    scene.frame_set(frame)
    for pose_at in bone_posers:
        pose_at(frame / fps)
    # every channel gets its value at the pose frame: animated channels are
    # then driven by their keys, static ones keep the value set here
    for ob, setv, it in setters:
        setv(frame / fps)
    scene.frame_set(frame)
    if import_lights:
        setup_world(scene, sc, resolver, log=_log,
                    linear_8bit=bool(matb and matb.linear_8bit))
        setup_render(scene, sc, log=_log)
    link_references(cache.materials.values(), sc, bl_of, _log)
    if matb and matb.classic_diffuse:
        _classic_glossy_visibility(scene, coll, _log)

    cams = [bl_of[c.id] for c in sc.cameras if c.id in bl_of]
    if cams:
        scene.camera = cams[min(sc.current_camera, len(cams) - 1)]
        cam_item = sc.cameras[min(sc.current_camera, len(sc.cameras) - 1)]
        if 'FrameSize' in cam_item.props:
            scene.render.resolution_x = int(cam_item.value('FrameSize', 0, 640, 0))
            scene.render.resolution_y = int(cam_item.value('FrameSize', 0, 480, 1))
            scene.render.resolution_percentage = 100
        if 'PixelAspect' in cam_item.props:
            # LightWave pixel aspect = pixel width / height. Blender keeps
            # both of its values >= 1, so put the larger side on that axis.
            pa = max(cam_item.value('PixelAspect', 0, 1.0), 1e-6)
            scene.render.pixel_aspect_x = pa if pa >= 1.0 else 1.0
            scene.render.pixel_aspect_y = 1.0 if pa >= 1.0 else 1.0 / pa

    if match_color:
        out_cs = (sc.settings.get('ColorSpaceOutput') or _find_prop(sc, 'ColorSpaceOutput')
                  or ([['"sRGB"']] if _has_color_spaces(sc) else [['"Linear"']]))[0][0].strip('"')
        try:
            scene.view_settings.view_transform = 'Raw' if out_cs.lower() == 'linear' else 'Standard'
            scene.view_settings.look = 'None'
        except TypeError:
            pass
    if cache.missing:
        _log(f'{len(cache.missing)} object file(s) could not be loaded '
             '(placeholder empties created):')
        for path, why in sorted(cache.missing.items()):
            _log(f'  {path}: {why}')
    sc.missing_objects = dict(cache.missing)
    if matb is not None and matb.unsupported:
        _log('approximated/unsupported: ' + ', '.join(sorted(matb.unsupported)))
    _log(f'built {len(bl_of)} items in {time.time() - t0:.1f}s')
    return sc, bl_of


def _classic_glossy_visibility(scene, coll, log):
    """LightWave's classic specular shows lights only. When every surface is
    classic/Standard, hide objects from glossy rays so the highlights see
    the lights alone (other objects then don't appear in reflections), and
    hide the backdrop too when no surface uses Reflection."""
    mats = {m for ob in coll.all_objects if ob.type == 'MESH'
            for m in ob.data.materials if m and m.node_tree}
    classic = reflects = False
    for m in mats:
        for n in m.node_tree.nodes:
            if n.bl_idname != 'ShaderNodeBsdfPrincipled':
                continue
            if not n.get('lw_classic_diffuse'):
                return                      # physically based surfaces: keep reflections
            met = n.inputs['Metallic']
            reflects |= bool(met.links) or met.default_value > 0.0
            classic = True
    if not classic:
        return
    for ob in coll.all_objects:
        if ob.type == 'MESH':
            ob.visible_glossy = False
    w = scene.world
    # LightWave's specular highlight sees lights only. Cycles' glossy lobe
    # would also pick up the backdrop, which washes out dark and shiny
    # surfaces (a black, 100% specular part came out mid grey). Reflections
    # of a plain backdrop are faint, so hide it from glossy rays unless the
    # surfaces reflect an image environment, where the reflection matters.
    image_env = bool(w and w.node_tree and any(
        n.bl_idname == 'ShaderNodeTexEnvironment' and n.image for n in w.node_tree.nodes))
    hide_backdrop = not (reflects and image_env)
    if hide_backdrop and w and w.node_tree:
        nt = w.node_tree
        out = next((n for n in nt.nodes if n.bl_idname == 'ShaderNodeOutputWorld'), None)
        if out and out.inputs['Surface'].links:
            src = out.inputs['Surface'].links[0].from_socket
            lp = nt.nodes.new('ShaderNodeLightPath')
            mix = nt.nodes.new('ShaderNodeMixShader')
            nt.links.new(lp.outputs['Is Glossy Ray'], mix.inputs['Fac'])
            nt.links.new(src, mix.inputs[1])
            nt.links.new(mix.outputs[0], out.inputs['Surface'])
    log('  classic surfaces: highlights see lights only'
        + (' (backdrop hidden from them too)' if hide_backdrop else ''))


def link_references(mats, sc, bl_of, log):
    """Fill in the textures projected from a reference item, as it is at the
    imported frame. Measured in LightWave 2019: with the item at T, turned R
    and scaled S, a texture centred at C is centred at T + R^-1 (S C) in the
    surface's own object, and turned by R^-1 and multiplied by S after its
    own size. Without the item the texture's own placement stands."""
    items = {}

    def lw_name(it):
        if it.kind != 'object' or it.name or not it.path:
            return it.name or ''
        stem = os.path.splitext(os.path.basename(it.path.replace('\\', '/')))[0]
        return f'{stem}:Layer{it.layer}'
    names = [lw_name(it) for it in sc.items]
    for it, name in zip(sc.items, names):
        if it.id in bl_of:
            # LightWave leaves the layer out of the name of a one-layer object
            base, colon, layer = name.rpartition(':Layer')
            if colon and layer == '1' and not any(
                    n and n != name and n.startswith(base + ':Layer') for n in names):
                name = base
            items.setdefault(name, bl_of[it.id])
            if ':Layer' not in bl_of[it.id].name:       # a layer with a name
                items.setdefault(bl_of[it.id].name, bl_of[it.id])
    moving = set()
    bpy.context.view_layer.update()
    for m in mats:
        for n in m.node_tree.nodes if m and m.node_tree else ():
            name = n.get('lw_reference')
            if not name or name not in items:
                continue
            ob = items[name]
            loc, rot, size = ob.matrix_world.decompose()
            back = rot.inverted()
            if n.bl_idname == 'ShaderNodeMapping':
                n.inputs['Rotation'].default_value = back.to_euler('XYZ')
            elif n.operation == 'MULTIPLY':
                n.inputs[1].default_value = size
            else:
                n.inputs[1].default_value = loc + back @ (
                    size * Vector(n.inputs[1].default_value))
            if ob.animation_data and ob.animation_data.action:
                moving.add(name)
    for name in sorted(moving):
        log(f'  textures projected from {name!r} stay where they are at the imported frame')


def _ambient_light(sc):
    """AmbientColor * AmbientIntensity at the scene start, or None."""
    def first(key, n, default):
        v = sc.settings.get(key) or _find_prop(sc, key)
        try:
            vals = [float(x) for x in v[0][:n]]
            return vals if len(vals) == n else default
        except (TypeError, ValueError, IndexError):
            return default
    inten = first('AmbientIntensity', 1, [0.0])[0]
    col = first('AmbientColor', 3, [1.0, 1.0, 1.0])
    if inten <= 0:
        return None
    if col and max(col) > 1.0:                  # LW 5 style 0-255 colours
        col = [c / 255.0 for c in col]
    return tuple(c * inten for c in col)


def _has_color_spaces(sc):
    """True if the scene stores colour space settings (LightWave 2015+)."""
    if any(k.startswith('ColorSpace') for k in sc.settings):
        return True
    return any(k.startswith('ColorSpace') for it in sc.items for k in it.props)


def _find_prop(sc, key):
    for it in sc.items[::-1]:
        if key in it.props:
            return it.props[key]
    return None


def _setup_camera(cam, it, t=0.0, frame_range=None, fps=30.0):
    ah = it.value('ApertureHeight', t, 0.015) * 1000.0          # mm
    w = it.value('FrameSize', t, 640, 0)
    h = it.value('FrameSize', t, 480, 1) or 1
    # LightWave: tan(vertical_fov / 2) = 1 / zoom_factor, with the film
    # aperture height as the vertical film size.
    cam.sensor_fit = 'VERTICAL'
    cam.sensor_height = ah
    cam.sensor_width = ah * w / h
    cam.clip_start = 0.01
    cam.clip_end = 100000.0
    dof = it.value('DepthOfField', t, 0) != 0
    cam.dof.use_dof = dof
    cam.dof.aperture_blades = int(it.value('DiaphragmSides', t, 0))
    cam.dof.aperture_rotation = math.radians(it.value('DiaphragmRotation', t, 0))

    def at(tt):
        cam.lens = it.value('ZoomFactor', tt, 3.2) * ah / 2.0
        if dof:
            cam.dof.focus_distance = it.value('FocalDistance', tt, 10.0)
            cam.dof.aperture_fstop = it.value('LensFStop', tt, 2.8)

    animated = [k for k in ('ZoomFactor', 'FocalDistance', 'LensFStop') if it.is_animated(k)]
    if animated and frame_range:
        for f in range(frame_range[0], frame_range[1] + 1):
            at(f / fps)
            if 'ZoomFactor' in animated:
                cam.keyframe_insert('lens', frame=f)
            if dof and 'FocalDistance' in animated:
                cam.dof.keyframe_insert('focus_distance', frame=f)
            if dof and 'LensFStop' in animated:
                cam.dof.keyframe_insert('aperture_fstop', frame=f)
    at(t)
    cam['lw_zoom_factor'] = it.value('ZoomFactor', t, 3.2)


_CAM_FIX = Matrix.Rotation(math.pi / 2, 4, 'X')   # Blender cam looks -Z; LW looks +Z


def _lw_matrix(item, t):
    (x, y, z), (h, p, b), (sx, sy, sz) = item.local_motion(t)
    rot = Euler((-p, -b, -h), 'YXZ').to_matrix().to_4x4()
    ph, pp, pb = (math.radians(a) for a in item.pivot_rot)
    prot = Euler((-pp, -pb, -ph), 'YXZ').to_matrix().to_4x4()
    return (Matrix.Translation((x, z, y)) @ prot @ rot
            @ Matrix.Diagonal((sx, sz, sy, 1.0)))


def _camera_motion(ob, item, frame_range, fps):
    ob.rotation_mode = 'YXZ'

    def setv(t):
        ob.matrix_basis = _lw_matrix(item, t) @ _CAM_FIX

    animated = any(len(e.keys) > 1 for e in item.channels.values())
    if animated and frame_range:
        for f in range(frame_range[0], frame_range[1] + 1):
            setv(f / fps)
            ob.keyframe_insert('location', frame=f)
            ob.keyframe_insert('rotation_euler', frame=f)
    return setv
