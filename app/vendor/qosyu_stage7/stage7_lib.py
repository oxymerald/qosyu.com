"""QOSYU Stage 7 library: fast exact P construction, fast local search (relocate/swap[/2-opt]),
Ruin & Recreate repair for a stuck construction.

Nothing in the frozen Stage 4 code is modified; it is imported read-only. Every complete plan goes
through the frozen ``Context.solution`` (RouteEvaluator + DirectValidator).

Why the frozen construction is slow (profile, N=100): ~80% of the time is spent in
``RouteEvaluator.check``: each of ~72 000 trial insertions rebuilds a Route object and re-evaluates the
whole route (two forward passes, a backward pass, generator expressions, Issue/RouteEvaluation objects).
``P_constr_fast`` evaluates a trial insertion in O(1) from per-route prefix/suffix arrays and does it
for all (request, position) pairs of a route at once with NumPy. The selection rule is reproduced with
exact integer arithmetic (cross-multiplication) instead of Fractions.

Exact O(1) insertion test (u inserted between P=a_p and X=a_{p+1} of a feasible route a_1..a_n):
  first pass from departure 0 (prefix unchanged):  t_u = max(r_u, Tprev_p + tt(P,u)), t_u + s_u <= dl_u
  push-forward on the suffix (requires tt(P,u)+s_u+tt(u,X) >= tt(P,X), checked per instance):
      PF = max(r_X, t_u+s_u+tt(u,X)) - t_X,  PF_k = max(0, PF - waits),  feasible iff PF <= slack_p,
      slack_p = min_{k>p}(dl_k - s_k - t_k + CW_k) - CW_{p+1},  F0' = F0 + max(0, PF - (CW_n - CW_{p+1}))
  backward latest starts (suffix unchanged): latest_u = min(dl_u-s_u, latest_X - s_u - tt(u,X)),
      prefix condition x - S_p >= max_{k<=p}(r_k - S_k) with x = latest_u - s_p - tt(a_p,u),
      S_max' = min(min_{k<=p}(dl_k-s_k-S_k), x - S_p) - tt(0,a_1)
  S_min' = max(0, F0' - L), feasible iff S_min' <= S_max', Omega' = S_max' - S_min'.
The canonical-schedule checks of the evaluator are implied by these (ASAP schedule from S <= S_max
never passes a latest start). Equivalence with the frozen code is proved empirically by stage7.py
(trace and routes byte-identical on every Stage 4 instance).
"""
from dataclasses import replace
from fractions import Fraction
from itertools import combinations

import numpy as np

from qosyu_research.algorithms.common import CriticalAlgorithmError, T
from qosyu_research.algorithms.config import rational
from qosyu_research.algorithms.insertion import lower_median_distance

BIG = np.int64(1) << np.int64(60)


class Fallback(Exception):
    """Instance outside the assumptions of the fast path (never silently approximated)."""


# ============================================================================ instance data

class FastData:
    def __init__(self, ctx):
        inst = ctx.instance
        meta = inst.metadata
        self.ctx = ctx
        self.D = np.array(inst.distance_matrix, dtype=np.int64)
        self.TT = np.array(inst.time_matrix, dtype=np.int64)
        req = ctx.evaluator.requests
        rows = inst.row_order
        self.rows = rows
        self.N1 = len(rows)
        self.r = np.zeros(self.N1, np.int64)
        self.dl = np.zeros(self.N1, np.int64)
        self.s = np.zeros(self.N1, np.int64)
        self.w = np.zeros(self.N1, np.int64)
        for i, rid in enumerate(rows[1:], 1):
            q = req[rid]
            self.r[i], self.dl[i], self.s[i], self.w[i] = q.ready_time, q.deadline, q.service_time_s, q.weight_g
        vehicles = {(v.capacity_g, v.H_s, v.L_s, v.supported_materials) for v in inst.vehicles}
        if len(vehicles) != 1:
            raise Fallback("heterogeneous fleet")
        self.Qv, self.Hv, self.Lv, materials = next(iter(vehicles))
        if any(req[rid].material_type not in materials for rid in rows[1:]):
            raise Fallback("material")
        if self.D[0, 0] != 0 or self.TT[0, 0] != 0 or (self.D < 0).any() or (self.TT < 0).any():
            raise Fallback("matrix diagonal/sign")
        for u in range(1, self.N1):       # push-forward monotonicity: tt(P,u)+s_u+tt(u,X) >= tt(P,X)
            if (self.TT[:, u][:, None] + self.s[u] + self.TT[u, :][None, :] < self.TT).any():
                raise Fallback("time triangle")
        self.unload = meta.unload_s
        self.H_meta = meta.H_s
        self.Q_meta = meta.capacity_g
        self.row_of = {rid: i for i, rid in enumerate(rows)}
        order = sorted(rows[1:])
        self.rank = np.zeros(self.N1, np.int64)
        for k, rid in enumerate(order):
            self.rank[self.row_of[rid]] = k
        self.vids = ctx.vehicle_ids                # sorted
        self.request_rows = np.arange(1, self.N1, dtype=np.int64)


# ============================================================================ exact route check

def check_seq(fd, seq):
    """Plain-integer replica of RouteEvaluator.check for one vehicle: (feasible, distance, omega)."""
    if not seq:
        return True, 0, fd.H_meta
    D, TT, r, dl, s = fd.D, fd.TT, fd.r, fd.dl, fd.s
    load = int(fd.w[list(seq)].sum())
    if load > fd.Qv:
        return False, None, None
    prev = 0
    dist = 0
    pure = fd.unload
    t = 0
    starts = []
    for a in seq:
        dist += int(D[prev, a])
        pure += int(TT[prev, a]) + int(s[a])
        t = max(int(r[a]), t + int(TT[prev, a]))
        if t + int(s[a]) > int(dl[a]):
            return False, None, None       # (evaluator checks pure first; verdict is the same)
        starts.append(t)
        t += int(s[a])
        prev = a
    dist += int(D[prev, 0])
    pure += int(TT[prev, 0])
    if pure > fd.Lv:
        return False, None, None
    finish0 = t + int(TT[prev, 0]) + fd.unload
    n = len(seq)
    latest = min(int(dl[seq[-1]]) - int(s[seq[-1]]), fd.Hv - fd.unload - int(TT[seq[-1], 0]) - int(s[seq[-1]]))
    if latest < int(r[seq[-1]]):
        return False, None, None
    for j in range(n - 2, -1, -1):
        a = seq[j]
        latest = min(int(dl[a]) - int(s[a]), latest - int(s[a]) - int(TT[a, seq[j + 1]]))
        if latest < int(r[a]):
            return False, None, None
    smax = latest - int(TT[0, seq[0]])
    smin = max(0, finish0 - fd.Lv)
    if smin > smax:
        return False, None, None
    return True, dist, smax - smin


# ============================================================================ per-route arrays

class RouteArrays:
    """Prefix/suffix data of a feasible route for O(1) insertion tests at positions p = 0..n."""
    __slots__ = ("n", "P", "X", "Tprev", "has_next", "slack", "tnext", "rnext", "restW", "latnext",
                 "Sp", "Rp", "Gp", "sp", "first", "F0", "pure", "load", "dist", "omega", "pos")

    def __init__(self, fd, seq):
        D, TT, r, dl, s = fd.D, fd.TT, fd.r, fd.dl, fd.s
        n = len(seq)
        self.n = n
        a = np.array(seq, dtype=np.int64)
        self.pos = np.arange(n + 1, dtype=np.int64)
        self.P = np.concatenate(([0], a)).astype(np.int64)
        self.X = np.concatenate((a, [0])).astype(np.int64)
        self.has_next = self.pos < n
        if n == 0:
            self.Tprev = np.zeros(1, np.int64)
            z = np.zeros(1, np.int64)
            self.slack = self.tnext = self.rnext = self.restW = self.latnext = z
            self.Sp = self.Rp = self.Gp = self.sp = z
            self.first = 0
            self.F0 = 0
            self.pure = fd.unload
            self.load = 0
            self.dist = 0
            self.omega = fd.H_meta
            return
        t = np.zeros(n, np.int64)
        wait = np.zeros(n, np.int64)
        prev, time = 0, 0
        for k in range(n):
            arr = time + int(TT[prev, a[k]])
            tk = max(int(r[a[k]]), arr)
            t[k], wait[k] = tk, tk - arr
            time = tk + int(s[a[k]])
            prev = int(a[k])
        self.F0 = time + int(TT[prev, 0]) + fd.unload
        latest = np.zeros(n, np.int64)
        latest[n - 1] = min(int(dl[a[-1]]) - int(s[a[-1]]), fd.Hv - fd.unload - int(TT[a[-1], 0]) - int(s[a[-1]]))
        for k in range(n - 2, -1, -1):
            latest[k] = min(int(dl[a[k]]) - int(s[a[k]]), int(latest[k + 1]) - int(s[a[k]]) - int(TT[a[k], a[k + 1]]))
        S = np.zeros(n, np.int64)
        for k in range(1, n):
            S[k] = S[k - 1] + s[a[k - 1]] + TT[a[k - 1], a[k]]
        g = dl[a] - s[a] - S
        Gpre = np.minimum.accumulate(g)
        Rmax = np.maximum.accumulate(r[a] - S)
        CW = np.cumsum(wait)
        M = np.minimum.accumulate((dl[a] - s[a] - t + CW)[::-1])[::-1]
        self.Tprev = np.concatenate(([0], t + s[a])).astype(np.int64)
        # quantities for p < n refer to node a_{p+1} (index p); for p = n they are unused (dummy 0)
        pad = lambda v: np.concatenate((v, [0])).astype(np.int64)
        self.slack = pad(M - CW)                      # M_{p+1} - CW_{p+1}
        self.tnext = pad(t)
        self.rnext = pad(r[a])
        self.restW = pad(CW[-1] - CW)
        self.latnext = pad(latest)
        # quantities for p >= 1 refer to node a_p (index p-1); p = 0 dummy
        lead = lambda v: np.concatenate(([0], v)).astype(np.int64)
        self.Sp = lead(S)
        self.Rp = lead(Rmax)
        self.Gp = lead(Gpre)
        self.sp = lead(s[a])
        self.first = int(a[0])
        self.pure = fd.unload + int(TT[np.concatenate(([0], a)), np.concatenate((a, [0]))].sum()) + int(s[a].sum())
        self.load = int(fd.w[a].sum())
        self.dist = int(D[np.concatenate(([0], a)), np.concatenate((a, [0]))].sum())
        smax = int(latest[0]) - int(TT[0, a[0]])
        self.omega = smax - max(0, self.F0 - fd.Lv)

    def insertion(self, fd, u):
        """Feasibility, distance delta and new Omega for requests u (1-D rows) at every position."""
        TT, D = fd.TT, fd.D
        U = u[:, None]
        P, X = self.P[None, :], self.X[None, :]
        su, ru, dlu, wu = fd.s[U], fd.r[U], fd.dl[U], fd.w[U]
        tPu, tuX, tPX = TT[P, U], TT[U, X], TT[P, X]
        tu = np.maximum(ru, self.Tprev[None, :] + tPu)
        ok = (tu + su <= dlu) & (self.load + wu <= fd.Qv)
        ok &= self.pure + tPu + tuX - tPX + su <= fd.Lv
        hn = self.has_next[None, :]
        PF = np.maximum(self.rnext[None, :], tu + su + tuX) - self.tnext[None, :]
        ok &= ~hn | (PF <= self.slack[None, :])
        F = np.where(hn, self.F0 + np.maximum(0, PF - self.restW[None, :]), tu + su + TT[U, 0] + fd.unload)
        lat_u = np.minimum(dlu - su, np.where(hn, self.latnext[None, :] - su - tuX,
                                              fd.Hv - fd.unload - TT[U, 0] - su))
        ok &= lat_u >= ru
        hp = (self.pos >= 1)[None, :]
        x = lat_u - self.sp[None, :] - TT[P, U]
        ok &= ~hp | (x - self.Sp[None, :] >= self.Rp[None, :])
        smax = np.where(hp, np.minimum(self.Gp[None, :], x - self.Sp[None, :]) - TT[0, self.first],
                        lat_u - TT[0, U])
        smin = np.maximum(0, F - fd.Lv)
        ok &= smin <= smax
        omega = smax - smin
        delta = D[P, U] + D[U, X] - D[P, X]
        return ok, delta, omega


# ============================================================================ fast construction

class Construction:
    """Exact replica of insertion.construct for method P (use_mass, use_time, epsilon)."""

    def __init__(self, ctx, fd):
        cfg = ctx.config
        if not (cfg.use_mass and cfg.use_time and cfg.epsilon is not None):
            raise Fallback("fast construction implements method P only")
        self.ctx, self.fd = ctx, fd
        self.eps_num, self.eps_den = cfg.epsilon.numerator, cfg.epsilon.denominator
        self.d_ref = lower_median_distance(ctx)
        ctx.diagnostics["d_ref_m"] = self.d_ref
        self.seqs = {v: [] for v in fd.vids}
        self.vindex = {v: k for k, v in enumerate(fd.vids)}
        self.assigned = np.zeros(fd.N1, bool)
        self.assigned[0] = True
        self.blocks = {}
        self.arrays = {}

    # -- candidate blocks ------------------------------------------------------------------
    def active(self):
        nonempty = [v for v in self.fd.vids if self.seqs[v]]
        empty = [v for v in self.fd.vids if not self.seqs[v]]
        return sorted(nonempty + ([min(empty)] if empty else []))

    def block(self, v):
        if v not in self.blocks:
            fd = self.fd
            ra = RouteArrays(fd, self.seqs[v])
            check = self.ctx.evaluator.check(self._route(v))
            if not check.feasible or check.distance_m != ra.dist or check.omega_s != ra.omega:
                raise CriticalAlgorithmError("fast route arrays disagree with the frozen evaluator")
            u = fd.request_rows[~self.assigned[1:]]
            ok, delta, omega = ra.insertion(fd, u)
            loss = ra.omega - omega
            if ok.any():
                bad = ok & ((delta < 0) | (loss < 0) | (loss > fd.H_meta))
                if bad.any():   # frozen code raises on these (mass_score / temporal_loss)
                    raise CriticalAlgorithmError("negative insertion cost or increased flexibility")
            ii, pp = np.nonzero(ok)
            self.blocks[v] = (u[ii], pp.astype(np.int64), delta[ii, pp], loss[ii, pp], omega[ii, pp])
            self.arrays[v] = ra
        return self.blocks[v]

    def _route(self, v):
        from qosyu_research.models import Route
        depot = self.ctx.instance.depot.depot_id
        return Route(v, tuple(self.fd.rows[i] for i in self.seqs[v]), depot, depot)

    def routes(self):
        return tuple(self._route(v) for v in self.fd.vids)

    # -- exact selection -------------------------------------------------------------------
    def gather(self, only=None):
        parts = []
        for v in self.active():
            u, p, d, l, om = self.block(v)
            keep = ~self.assigned[u]
            if only is not None:
                keep &= u == only
            if keep.any():
                parts.append((u[keep], p[keep], d[keep], l[keep], om[keep],
                              np.full(int(keep.sum()), self.vindex[v], np.int64)))
        if not parts:
            return None
        return [np.concatenate(x) for x in zip(*parts)]

    @staticmethod
    def _exact_min_ratio(d, w, idx):
        f = d[idx] / w[idx]
        fmin = f.min()
        near = idx[f <= fmin * (1 + 1e-9)] if fmin > 0 else idx[f == 0]
        best = min(near, key=lambda i: Fraction(int(d[i]), int(w[i])))
        return int(d[best]), int(w[best])

    def select(self, cand):
        u, p, d, loss, om, vk = cand
        fd = self.fd
        w = fd.w[u]
        allidx = np.arange(len(u))
        dmin, wmin = self._exact_min_ratio(d, w, allidx)
        short = self.eps_den * d * wmin <= (self.eps_den + self.eps_num) * dmin * w
        sidx = allidx[short]
        lmin = loss[sidx].min()
        sidx2 = sidx[loss[sidx] == lmin]
        de, we = self._exact_min_ratio(d, w, sidx2)
        sidx3 = sidx2[d[sidx2] * we == de * w[sidx2]]
        sidx4 = sidx3[d[sidx3] == d[sidx3].min()]
        order = np.lexsort((p[sidx4], vk[sidx4], fd.rank[u[sidx4]]))
        k = int(sidx4[order[0]])
        return k, (dmin, wmin), int(short.sum())

    def apply(self, cand, k, emin, size):
        u, p, d, loss, om, vk = cand
        fd, ctx = self.fd, self.ctx
        row, pos, v = int(u[k]), int(p[k]), fd.vids[int(vk[k])]
        ra = self.arrays[v]
        weight = int(fd.w[row])
        Q, dref = fd.Q_meta, self.d_ref
        self.seqs[v].insert(pos, row)
        self.assigned[row] = True
        self.blocks.pop(v, None)
        self.arrays.pop(v, None)
        load_after = ra.load + weight
        ctx.trace.append({
            "step": len(ctx.trace) + 1, "request_id": fd.rows[row], "vehicle_id": v, "position": pos,
            "delta_distance_m": int(d[k]), "weight_g": weight,
            "e": rational(Fraction(int(d[k]) * Q, dref * weight)),
            "e_min": rational(Fraction(emin[0] * Q, dref * emin[1])),
            "epsilon": rational(ctx.config.epsilon), "shortlist_size": size,
            "temporal_loss": rational(Fraction(int(loss[k]), fd.H_meta)),
            "old_omega_s": ra.omega, "new_omega_s": int(om[k]),
            "route_load_before_g": ra.load, "route_load_after_g": load_after,
            "remaining_capacity_g": fd.Q_meta - load_after,
        })
        return row

    # -- main loop -------------------------------------------------------------------------
    def run(self, repair=None):
        """Returns (routes or None, TerminationReason). repair(self) may unstick the construction."""
        ctx = self.ctx
        while not self.assigned.all():
            if ctx.budget.expired:
                return None, T.TIME_LIMIT
            cand = self.gather()
            if ctx.budget.expired:
                return None, T.TIME_LIMIT
            if cand is None:
                if repair is not None and repair(self):
                    continue
                ctx.diagnostics["partial_routes_not_a_solution"] = [
                    {"vehicle_id": r.vehicle_id, "request_ids": r.request_ids} for r in self.routes()]
                return None, T.CONSTRUCTION_STUCK
            k, emin, size = self.select(cand)
            self.apply(cand, k, emin, size)
        return self.routes(), T.TIME_LIMIT if ctx.budget.expired else T.COMPLETED


def construct_fast(ctx, repair=None):
    """Drop-in for insertion.construct (method P). Raises Fallback outside the fast-path assumptions."""
    fd = FastData(ctx)
    c = Construction(ctx, fd)
    routes, reason = c.run(repair)
    return routes, reason, c


# ============================================================================ Ruin & Recreate

class RuinRecreate:
    """Deterministic repair when no remaining request can be inserted (C_ONLY-type dead end).

    For each stuck request u (by id), strategy (spatial | time-window neighbours) and k = 3..6:
    remove the k assigned requests nearest to u from their routes, insert u first by the P rule
    restricted to u, then continue the ordinary P construction. The first attempt that inserts u is
    kept; otherwise the construction state is restored and the next attempt is tried.
    """

    def __init__(self, ks=(3, 4, 5, 6), max_depth=3):
        self.ks, self.max_depth, self.depth = ks, max_depth, 0
        self.events = []

    def __call__(self, c):
        if self.depth >= self.max_depth:
            return False
        fd, ctx = c.fd, c.ctx
        stuck = sorted(fd.request_rows[~c.assigned[1:]].tolist(), key=lambda i: fd.rows[i])
        placed = [i for v in fd.vids for i in c.seqs[v]]
        for u in stuck:
            spatial = sorted(placed, key=lambda v: (int(fd.D[u, v] + fd.D[v, u]), fd.rows[v]))
            temporal = sorted(placed, key=lambda v: (abs(int(fd.r[v] - fd.r[u])) + abs(int(fd.dl[v] - fd.dl[u])),
                                                     fd.rows[v]))
            for name, order in (("spatial", spatial), ("time", temporal)):
                for k in self.ks:
                    if ctx.budget.expired:
                        return False
                    ruin = order[:k]
                    saved = ({v: list(s) for v, s in c.seqs.items()}, c.assigned.copy(), len(ctx.trace))
                    for v in fd.vids:
                        c.seqs[v] = [i for i in c.seqs[v] if i not in ruin]
                    if not all(check_seq(fd, c.seqs[v])[0] for v in fd.vids):
                        self._restore(c, saved)
                        continue
                    c.assigned[ruin] = False
                    c.blocks.clear()
                    c.arrays.clear()
                    cand = c.gather(only=u)
                    if cand is not None:
                        kk, emin, size = c.select(cand)
                        c.apply(cand, kk, emin, size)
                        self.events.append({"stuck_request": fd.rows[u], "strategy": name, "k": k,
                                            "ruined": [fd.rows[i] for i in ruin], "trace_step": len(ctx.trace)})
                        self.depth += 1
                        return True
                    self._restore(c, saved)
        return False

    @staticmethod
    def _restore(c, saved):
        seqs, assigned, ntrace = saved
        c.seqs.update(seqs)
        c.assigned[:] = assigned
        del c.ctx.trace[ntrace:]
        c.blocks.clear()
        c.arrays.clear()


# ============================================================================ fast local search

def _route_lists(fd, routes):
    return [[fd.row_of[rid] for rid in r.request_ids] for r in routes]


def local_search_fast(ctx, fd, incumbent, relocate=True, swap=True, two_opt=False):
    """Best-improvement local search with the frozen semantics of local_search.local_search:
    every pass enumerates all moves, the move with the smallest (delta, key) among feasible improving
    moves is applied; an unfinished pass is discarded when the budget expires.
    Keys: relocate (0, src_vid, src_pos, dst_vid, dst_pos), swap (1, ...), 2-opt (2, vid, i, j)."""
    D = fd.D
    vids = list(fd.vids)
    improvements = []
    while True:
        if ctx.budget.expired:
            return incumbent, T.TIME_LIMIT, improvements
        seqs = _route_lists(fd, incumbent.routes)
        dists = [check_seq(fd, s)[1] for s in seqs]
        moves = []          # arrays: delta, type, v1, p1, v2, p2

        nonempty = [k for k, s in enumerate(seqs) if s]
        empties = [k for k, s in enumerate(seqs) if not s]
        active = sorted(nonempty + ([min(empties)] if empties else []))
        # ---- relocate
        if relocate:
            for a in range(len(seqs)):
                sa = seqs[a]
                n = len(sa)
                if n == 0:
                    continue
                pa = np.array([0] + sa[:-1], np.int64)
                xa = np.array(sa, np.int64)
                na = np.array(sa[1:] + [0], np.int64)
                rem = D[pa, na] - D[pa, xa] - D[xa, na]              # per source position
                for b in active:
                    if b == a:
                        for i in range(n):
                            red = sa[:i] + sa[i + 1:]
                            P = np.array([0] + red, np.int64)
                            X = np.array(red + [0], np.int64)
                            x = sa[i]
                            ins = D[P, x] + D[x, X] - D[P, X]
                            q = np.arange(len(red) + 1)
                            keep = q != i
                            dl = rem[i] + ins[keep]
                            moves.append((dl, 0, a, np.full(keep.sum(), i), b, q[keep]))
                    else:
                        sb = seqs[b]
                        P = np.array([0] + sb, np.int64)
                        X = np.array(sb + [0], np.int64)
                        ins = D[P[None, :], xa[:, None]] + D[xa[:, None], X[None, :]] - D[P, X][None, :]
                        dl = rem[:, None] + ins
                        ii, qq = np.meshgrid(np.arange(n), np.arange(len(sb) + 1), indexing="ij")
                        moves.append((dl.ravel(), 0, a, ii.ravel(), b, qq.ravel()))
        # ---- swap (all position pairs, combinations order)
        if swap:
            pos = [(k, i) for k in range(len(seqs)) for i in range(len(seqs[k]))]
            if len(pos) >= 2:
                rk = np.array([k for k, _ in pos], np.int64)
                ri = np.array([i for _, i in pos], np.int64)
                node = np.array([seqs[k][i] for k, i in pos], np.int64)
                prv = np.array([seqs[k][i - 1] if i > 0 else 0 for k, i in pos], np.int64)
                nxt = np.array([seqs[k][i + 1] if i + 1 < len(seqs[k]) else 0 for k, i in pos], np.int64)
                L, R = np.triu_indices(len(pos), 1)
                x, y = node[L], node[R]
                d = (D[prv[L], y] + D[y, nxt[L]] - D[prv[L], x] - D[x, nxt[L]]
                     + D[prv[R], x] + D[x, nxt[R]] - D[prv[R], y] - D[y, nxt[R]])
                adj = (rk[L] == rk[R]) & (ri[R] == ri[L] + 1)
                if adj.any():
                    pa, nb = prv[L][adj], nxt[R][adj]
                    d[adj] = (D[pa, y[adj]] + D[y[adj], x[adj]] + D[x[adj], nb]
                              - D[pa, x[adj]] - D[x[adj], y[adj]] - D[y[adj], nb])
                moves.append((d, 1, rk[L], ri[L], rk[R], ri[R]))
        # ---- 2-opt (intra-route segment reversal)
        if two_opt:
            for a in nonempty:
                sa = seqs[a]
                n = len(sa)
                if n < 2:
                    continue
                path = np.array([0] + sa + [0], np.int64)
                fwd = np.concatenate(([0], np.cumsum(D[path[:-1], path[1:]])))
                bwd = np.concatenate(([0], np.cumsum(D[path[1:], path[:-1]])))
                I, J = np.triu_indices(n, 1)           # reverse sa[I..J]
                ip, jp = I + 1, J + 1                   # indices in path
                inner_f = fwd[jp] - fwd[ip]
                inner_b = bwd[jp] - bwd[ip]
                d = (D[path[ip - 1], path[jp]] + D[path[ip], path[jp + 1]]
                     - D[path[ip - 1], path[ip]] - D[path[jp], path[jp + 1]] + inner_b - inner_f)
                moves.append((d, 2, a, I, a, J))
        if not moves:
            return incumbent, T.LOCAL_OPTIMUM, improvements
        cols = [[], [], [], [], [], []]
        for m in moves:
            n = len(m[0])
            for c, val in enumerate(m):
                cols[c].append(np.broadcast_to(np.asarray(val, np.int64), (n,)))
        delta, typ, v1, p1, v2, p2 = (np.concatenate(c) for c in cols)
        improving = np.nonzero(delta < 0)[0]
        best = None
        if improving.size:
            # vehicle index order == sorted vehicle id order (fd.vids sorted)
            order = improving[np.lexsort((p2[improving], v2[improving], p1[improving], v1[improving],
                                          typ[improving], delta[improving]))]
            for checked, k in enumerate(order):
                if checked % 64 == 0 and ctx.budget.expired:
                    return incumbent, T.TIME_LIMIT, improvements
                t_, a, i, b, j = int(typ[k]), int(v1[k]), int(p1[k]), int(v2[k]), int(p2[k])
                new = [list(s) for s in seqs]
                if t_ == 0:
                    x = new[a].pop(i)
                    new[b].insert(j, x)
                elif t_ == 1:
                    new[a][i], new[b][j] = new[b][j], new[a][i]
                else:
                    new[a][i:j + 1] = new[a][i:j + 1][::-1]
                aff = sorted({a, b})
                res = [check_seq(fd, new[z]) for z in aff]
                if all(rr[0] for rr in res):
                    real = sum(rr[1] for rr in res) - sum(dists[z] for z in aff)
                    if real != int(delta[k]):
                        raise CriticalAlgorithmError("vectorised move delta disagrees with exact distance")
                    key = (t_, vids[a], i, vids[b], j) if t_ < 2 else (2, vids[a], i, j)
                    best = (new, int(delta[k]), key)
                    break
        if ctx.budget.expired:
            return incumbent, T.TIME_LIMIT, improvements
        if best is None:
            return incumbent, T.LOCAL_OPTIMUM, improvements
        new, dlt, key = best
        previous = incumbent.total_distance_m
        depot = ctx.instance.depot.depot_id
        routes = tuple(replace(r, request_ids=tuple(fd.rows[i] for i in new[k]), start_depot_id=depot,
                               end_depot_id=depot) for k, r in enumerate(incumbent.routes))
        updated = ctx.solution(routes)          # frozen evaluator + DirectValidator
        if updated.total_distance_m != previous + dlt or updated.total_distance_m >= previous:
            raise CriticalAlgorithmError("Accepted local-search move must strictly reduce exact distance")
        incumbent = updated
        improvements.append({"iteration": len(improvements) + 1, "move_key": key, "delta_distance_m": dlt,
                             "before_distance_m": previous, "after_distance_m": updated.total_distance_m})
