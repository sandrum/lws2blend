"""LightWave object (item) IK, solved at import time.

LightWave lets any item chase a goal: the item with a GoalObject is pulled
toward that goal by changing the rotation channels whose controller is set
to Inverse Kinematics (HController / PController / BController 3) on the
item and its parents, within their HLimits / PLimits / BLimits. Blender's
IK only works on bones, so the solved angles are computed here and written
back as ordinary channel values, frame by frame. Everything downstream
(posing, baking keys) then sees plain rotations.

The solver is damped least squares over every IK-controlled channel at
once, which handles goals that share joints (fingers on one hand, wings on
one backpack). Positions use the importer's own transform rules, so a
solved pose lands exactly where the Blender objects will be.
"""
import math

import numpy as np

from .lws import item_ref

_IK = '3'
_ROT_KEYS = (('HController', 'HLimits', 3),
             ('PController', 'PLimits', 4),
             ('BController', 'BLimits', 5))


def _rot_matrix(h, p, b):
    """LightWave heading/pitch/bank as the importer's Blender Euler 'YXZ'
    (-P, -B, -H): R = Rz(-h) @ Rx(-p) @ Ry(-b)."""
    ch, sh = math.cos(-h), math.sin(-h)
    cp, sp = math.cos(-p), math.sin(-p)
    cb, sb = math.cos(-b), math.sin(-b)
    rz = np.array([[ch, -sh, 0], [sh, ch, 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    ry = np.array([[cb, 0, sb], [0, 1, 0], [-sb, 0, cb]])
    return rz @ rx @ ry


class _Pose:
    """Local matrices of every item at one time, with overridable angles."""

    def __init__(self, sc, t):
        self.sc = sc
        self.base = {}
        for it in sc.items:
            if it.kind == 'bone':
                continue
            (x, y, z), hpb, (sx, sy, sz) = it.local_motion(t)
            prh, prp, prb = (math.radians(a) for a in it.pivot_rot)
            self.base[it.id] = dict(
                loc=np.array((x, z, y)), hpb=list(hpb),
                prot=_rot_matrix(prh, prp, prb), scl=np.array((sx, sz, sy)))
        self._world = {}

    def local(self, iid, hpb=None):
        d = self.base[iid]
        m = np.eye(4)
        r = d['prot'] @ _rot_matrix(*(hpb or d['hpb']))
        m[:3, :3] = r * d['scl']
        m[:3, 3] = d['loc']
        return m

    def world(self, iid):
        w = self._world.get(iid)
        if w is not None:
            return w
        it = self.sc.by_id[iid]
        m = self.local(iid)
        par = it.parent if it.parent in self.base else None
        if par:
            pp = self.sc.by_id[par].pivot
            off = np.eye(4)
            off[:3, 3] = (-pp[0], -pp[2], -pp[1])
            m = self.world(par) @ off @ m
        self._world[iid] = m
        return m

    def parent_frame(self, iid):
        """World matrix the item's local matrix is applied in."""
        it = self.sc.by_id[iid]
        par = it.parent if it.parent in self.base else None
        if not par:
            return np.eye(4)
        pp = self.sc.by_id[par].pivot
        off = np.eye(4)
        off[:3, 3] = (-pp[0], -pp[2], -pp[1])
        return self.world(par) @ off

    def invalidate(self):
        self._world.clear()


def _is_ik(it, key):
    v = it.props.get(key)
    return bool(v) and v[0] and v[0][0] == _IK


def _limits(it, key):
    v = it.props.get(key)
    try:
        lo, hi = (math.radians(float(x)) for x in v[0][:2])
        return (min(lo, hi), max(lo, hi))
    except (TypeError, ValueError, IndexError):
        return None


def find_goals(sc):
    """[(effector id, goal id, strength, [(item id, channel, limits)])]."""
    goals = []
    for it in sc.items:
        if it.kind == 'bone':
            continue
        gid = item_ref((it.props.get('GoalObject') or [[None]])[0][0])
        if not gid or gid not in sc.by_id:
            continue
        try:
            strength = float((it.props.get('GoalStrength') or [['1']])[0][0])
        except ValueError:
            strength = 1.0
        dofs = []
        cur, seen = it, set()
        while cur is not None and cur.id not in seen:
            seen.add(cur.id)
            for ckey, lkey, ch in _ROT_KEYS:
                if _is_ik(cur, ckey):
                    dofs.append((cur.id, ch, _limits(cur, lkey)))
            # an IK anchor ends the chain (the anchor itself does not move)
            if cur is not it and 'IKAnchor' in cur.props:
                dofs = [d for d in dofs if d[0] != cur.id]
                break
            cur = sc.by_id.get(cur.parent) if cur.parent else None
        if dofs:
            goals.append((it.id, gid, max(strength, 0.0), dofs))
    return goals


def solve_pose(sc, goals, t, iters=200, tol=1e-5):
    """Solve every goal at time t; returns {(item id, channel): angle}."""
    pose = _Pose(sc, t)
    dofs = []
    for _, _, _, ds in goals:
        for d in ds:
            if (d[0], d[1]) not in [(x[0], x[1]) for x in dofs]:
                dofs.append(d)
    if not dofs:
        return {}
    col = {(d[0], d[1]): i for i, d in enumerate(dofs)}
    theta = np.array([pose.base[i]['hpb'][ch - 3] for i, ch, _ in dofs])
    lo = np.array([lim[0] if lim else -np.inf for _, _, lim in dofs])
    hi = np.array([lim[1] if lim else np.inf for _, _, lim in dofs])
    theta = np.clip(theta, lo, hi)

    def apply(th):
        for (iid, ch, _), v in zip(dofs, th):
            pose.base[iid]['hpb'][ch - 3] = float(v)
        pose.invalidate()

    def residual():
        rows = []
        for eff, gid, w, _ in goals:
            rows.append(w * (pose.world(gid)[:3, 3] - pose.world(eff)[:3, 3]))
        return np.concatenate(rows)

    apply(theta)
    err = residual()
    lam = 1e-2
    eps = 1e-4
    for _ in range(iters):
        jac = np.zeros((3 * len(goals), len(dofs)))
        for gi, (eff, gid, w, ds) in enumerate(goals):
            p_eff = np.append(pose.world(eff)[:3, 3], 1.0)
            for iid, ch, _ in ds:
                j = col[(iid, ch)]
                wj = pose.world(iid)
                pf = pose.parent_frame(iid)
                local_pt = np.linalg.solve(wj, p_eff)
                hpb = list(pose.base[iid]['hpb'])
                hpb[ch - 3] += eps
                moved = pf @ pose.local(iid, hpb) @ local_pt
                # residual is goal - effector, so d(res) = -d(effector)
                jac[3 * gi:3 * gi + 3, j] = -w * (moved[:3] - p_eff[:3]) / eps
        # damped least squares step, then clamp to the joint limits
        jt = jac.T
        step = -np.linalg.solve(jt @ jac + lam * np.eye(len(dofs)), jt @ err)
        trial = np.clip(theta + step, lo, hi)
        apply(trial)
        new_err = residual()
        if new_err @ new_err < err @ err:
            improvement = err @ err - new_err @ new_err
            theta, err = trial, new_err
            lam = max(lam * 0.5, 1e-6)
            if improvement < tol * tol:
                break
        else:
            apply(theta)
            lam *= 4.0
            if lam > 1e6:
                break
    apply(theta)
    return {(iid, ch): float(v) for (iid, ch, _), v in zip(dofs, theta)}


class _Sampled:
    """A channel of solved values, one per frame, read like an Envelope."""

    class _K:
        def __init__(self, t, v):
            self.time, self.value = t, v

    def __init__(self, times, values):
        self.times = np.asarray(times, float)
        self.values = np.asarray(values, float)
        self.keys = [self._K(t, v) for t, v in zip(times, values)]

    def evaluate(self, t):
        return float(np.interp(t, self.times, self.values))


def apply_object_ik(sc, fps, frames, log=print):
    """Solve object IK at each frame and replace the controlled rotation
    channels with the solved values. Returns the number of goals."""
    goals = find_goals(sc)
    if not goals:
        return 0
    involved = {g for e, g, _, ds in goals for g in (e, g)} | {
        d[0] for _, _, _, ds in goals for d in ds}

    def ancestry_animated():
        seen = set()
        for iid in involved:
            cur = sc.by_id.get(iid)
            while cur is not None and cur.id not in seen:
                seen.add(cur.id)
                if any(len(e.keys) > 1 for e in cur.channels.values()):
                    return True
                cur = sc.by_id.get(cur.parent) if cur.parent else None
        return False

    frames = sorted(set(frames))
    if not ancestry_animated():
        frames = frames[:1]
    solved = {}
    worst = 0.0
    for f in frames:
        res = solve_pose(sc, goals, f / fps)
        for k, v in res.items():
            solved.setdefault(k, []).append(v)
        pose = _Pose(sc, f / fps)
        for (iid, ch), v in res.items():
            pose.base[iid]['hpb'][ch - 3] = v
        for eff, gid, _, _ in goals:
            worst = max(worst, float(np.linalg.norm(
                pose.world(gid)[:3, 3] - pose.world(eff)[:3, 3])))
    times = [f / fps for f in frames]
    for (iid, ch), vals in solved.items():
        it = sc.by_id[iid]
        if len(times) == 1:
            times_, vals_ = [times[0]], [vals[0]]
        else:
            times_, vals_ = times, vals
        it.channels[ch] = _Sampled(times_, vals_)
    log(f'  object IK: {len(goals)} goals, {len(solved)} channels solved '
        f'over {len(frames)} frame(s); largest miss {worst:.4f} m')
    return len(goals)
