/* _accessscan: access-constructor-only ranked candidate scan built from the stable
 * _fastslot source. It is a separate module so the core solver's proven blob remains
 * untouched.
 *
 * Compiled port of baseline_greedy._find_earliest_slot under the engine's
 * fast-geometry semantics (_fast_entry/_fast_exit/_fast_collisions with the compiled
 * conservative overlap and NO shapely confirm, i.e. v21 OGC_NO_CONFIRM=1 behavior).
 *
 * The profile (dev/profile_engine.py, prob_38): _find_earliest_slot subtree = 84% of
 * engine time, while the compiled overlap itself is 3.5%. This module moves the whole
 * subtree (candidate-entry loop, present-set scans, block AABB rejects, j>=k obstruction
 * sweeps, interior stage-4 pair checks) into C.
 *
 * Exact-parity notes -- mirrors the SUBMISSION'S (June-12-updated) baseline_greedy,
 * NOT the original reference distribution (their boundary rules differ; found via
 * the shadow diff in dev/fastslot_check.py):
 *   - candidates = sorted unique { r_time } U { exit e in schedule | e > r_time }.
 *   - present-at-entry: a < entry < e   (STRICT lower bound: same-moment entries are
 *     ordered by Stage-5, so they do not obstruct the crane here).
 *   - present-at-exit:  a < exit_t < e.
 *   - block-level AABB miss (myalgorithm._fast_entry inline): nx0 >= ex1 || ex0 >= nx1
 *     || ny0 >= ey1 || ey0 >= ny1  (strict-< overlap).
 *   - obstruction sweep (_obstructions): for new layer k, existing layer j in [k, ne).
 *   - interior stage-4: skip only when a_o < entry OR e_o > exit_t (INCLUSIVE interior:
 *     a_o == entry and e_o == exit_t pairs still get the static pair check);
 *     collision = AABB overlap then layer k vs k for k < min(nl_a, nl_b).
 *   - polygon test = fastgeom's poly_overlap (bit-identical copy below).
 * The per-candidate result is a BOOLEAN (feasible or not), so inner iteration order
 * cannot change the returned (entry, exit): identity holds if the booleans match.
 *
 * Block geometry arrives as a packed all-doubles bytes blob built once per Block by
 * pack() and cached Python-side (Blocks are geometry-immutable: world layers are baked
 * at construction and moves create new Block objects). Layout, all doubles:
 *   [ nlayers, bx0, by0, bx1, by1,
 *     (per layer:) nverts, xs[nverts], ys[nverts] ... ]
 * Zero-copy at call time: we only borrow the PyBytes buffers.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#define MAXV 64
#define MAXL 16
#define MAXB 1024   /* max placed blocks per bay; callers fall back to Python beyond */

/* ---- bit-identical copy of fastgeom.c's overlap core ---------------------------- */

static double ccw(double ax, double ay, double bx, double by, double cx, double cy) {
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
}

static int seg_cross(const double *X, const double *Y, int i1, int i2,
                     const double *U, const double *V, int j1, int j2) {
    double d1 = ccw(U[j1], V[j1], U[j2], V[j2], X[i1], Y[i1]);
    double d2 = ccw(U[j1], V[j1], U[j2], V[j2], X[i2], Y[i2]);
    double d3 = ccw(X[i1], Y[i1], X[i2], Y[i2], U[j1], V[j1]);
    double d4 = ccw(X[i1], Y[i1], X[i2], Y[i2], U[j2], V[j2]);
    return ((d1 > 0) != (d2 > 0)) && ((d3 > 0) != (d4 > 0));
}

static int pt_in(double px, double py, const double *X, const double *Y, int n) {
    int inside = 0;
    for (int i = 0; i < n; i++) {
        int j = (i + 1) % n;
        if (((Y[i] > py) != (Y[j] > py)) &&
            (px < X[i] + (py - Y[i]) * (X[j] - X[i]) / (Y[j] - Y[i]))) {
            inside = !inside;
        }
    }
    return inside;
}

static int poly_overlap(const double *AX, const double *AY, int na,
                        const double *BX, const double *BY, int nb) {
    double axmn = AX[0], axmx = AX[0], aymn = AY[0], aymx = AY[0];
    double bxmn = BX[0], bxmx = BX[0], bymn = BY[0], bymx = BY[0];
    for (int i = 1; i < na; i++) {
        if (AX[i] < axmn) axmn = AX[i]; if (AX[i] > axmx) axmx = AX[i];
        if (AY[i] < aymn) aymn = AY[i]; if (AY[i] > aymx) aymx = AY[i];
    }
    for (int i = 1; i < nb; i++) {
        if (BX[i] < bxmn) bxmn = BX[i]; if (BX[i] > bxmx) bxmx = BX[i];
        if (BY[i] < bymn) bymn = BY[i]; if (BY[i] > bymx) bymx = BY[i];
    }
    if (axmx <= bxmn || bxmx <= axmn || aymx <= bymn || bymx <= aymn) return 0;
    for (int i = 0; i < na; i++) {
        int i2 = (i + 1) % na;
        for (int j = 0; j < nb; j++) {
            if (seg_cross(AX, AY, i, i2, BX, BY, j, (j + 1) % nb)) return 1;
        }
    }
    for (int i = 0; i < na; i++) if (pt_in(AX[i], AY[i], BX, BY, nb)) return 1;
    for (int i = 0; i < nb; i++) if (pt_in(BX[i], BY[i], AX, AY, na)) return 1;
    return 0;
}

/* ---- packed-block accessors ------------------------------------------------------ */

typedef struct {
    const double *d;   /* start of blob */
    int nlayers;
    /* layer i: nverts at off[i], xs at off[i]+1, ys at off[i]+1+nv */
    int loff[MAXL];    /* offset (in doubles) of layer i's nverts field */
} BlkView;

static int blk_view(PyObject *bytes, BlkView *v) {
    if (!PyBytes_Check(bytes)) return 0;
    v->d = (const double *)PyBytes_AS_STRING(bytes);
    Py_ssize_t nd = PyBytes_GET_SIZE(bytes) / (Py_ssize_t)sizeof(double);
    if (nd < 5) return 0;
    v->nlayers = (int)v->d[0];
    if (v->nlayers < 0 || v->nlayers > MAXL) return 0;
    Py_ssize_t off = 5;
    for (int i = 0; i < v->nlayers; i++) {
        if (off >= nd) return 0;
        v->loff[i] = (int)off;
        int nv = (int)v->d[off];
        if (nv < 0 || nv > MAXV) return 0;
        off += 1 + 2 * nv;
    }
    return off <= nd;
}

#define BLK_BX0(v) ((v)->d[1])
#define BLK_BY0(v) ((v)->d[2])
#define BLK_BX1(v) ((v)->d[3])
#define BLK_BY1(v) ((v)->d[4])
#define LAYER_NV(v, i) ((int)(v)->d[(v)->loff[i]])
#define LAYER_XS(v, i) ((v)->d + (v)->loff[i] + 1)
#define LAYER_YS(v, i) ((v)->d + (v)->loff[i] + 1 + LAYER_NV(v, i))

/* AABB miss, strict-< overlap semantics (myalgorithm._fast_entry inline form) */
static int aabb_miss(const BlkView *a, const BlkView *b) {
    return BLK_BX0(a) >= BLK_BX1(b) || BLK_BX0(b) >= BLK_BX1(a) ||
           BLK_BY0(a) >= BLK_BY1(b) || BLK_BY0(b) >= BLK_BY1(a);
}

/* crane-path obstruction: subject layer k vs existing layer j for j >= k (fast mode) */
static int sweep_blocked(const BlkView *subj, const BlkView *ex) {
    for (int k = 0; k < subj->nlayers; k++) {
        int nvk = LAYER_NV(subj, k);
        if (nvk < 3) continue;
        for (int j = k; j < ex->nlayers; j++) {
            int nvj = LAYER_NV(ex, j);
            if (nvj < 3) continue;
            if (poly_overlap(LAYER_XS(subj, k), LAYER_YS(subj, k), nvk,
                             LAYER_XS(ex, j), LAYER_YS(ex, j), nvj)) return 1;
        }
    }
    return 0;
}

/* stage-4 static collision: layer k vs k for k < min(nlayers) */
static int static_collides(const BlkView *a, const BlkView *b) {
    if (aabb_miss(a, b)) return 0;
    int nl = a->nlayers < b->nlayers ? a->nlayers : b->nlayers;
    for (int k = 0; k < nl; k++) {
        int nva = LAYER_NV(a, k), nvb = LAYER_NV(b, k);
        if (nva < 3 || nvb < 3) continue;
        if (poly_overlap(LAYER_XS(a, k), LAYER_YS(a, k), nva,
                         LAYER_XS(b, k), LAYER_YS(b, k), nvb)) return 1;
    }
    return 0;
}

/* ---- pack(layers) -> bytes ------------------------------------------------------- */

static PyObject *py_pack(PyObject *self, PyObject *args) {
    PyObject *layers;
    if (!PyArg_ParseTuple(args, "O", &layers)) return NULL;
    PyObject *lf = PySequence_Fast(layers, "layers must be a sequence");
    if (!lf) return NULL;
    Py_ssize_t nl = PySequence_Fast_GET_SIZE(lf);
    if (nl > MAXL) { Py_DECREF(lf); PyErr_SetString(PyExc_ValueError, "too many layers"); return NULL; }

    double buf[5 + MAXL * (1 + 2 * MAXV)];
    Py_ssize_t off = 5;
    double bx0 = 0, by0 = 0, bx1 = 1, by1 = 1;
    int have = 0;
    for (Py_ssize_t i = 0; i < nl; i++) {
        PyObject *pf = PySequence_Fast(PySequence_Fast_GET_ITEM(lf, i), "layer must be a sequence");
        if (!pf) { Py_DECREF(lf); return NULL; }
        Py_ssize_t nv = PySequence_Fast_GET_SIZE(pf);
        if (nv > MAXV) { Py_DECREF(pf); Py_DECREF(lf); PyErr_SetString(PyExc_ValueError, "too many verts"); return NULL; }
        buf[off] = (double)nv;
        double *xs = buf + off + 1, *ys = buf + off + 1 + nv;
        for (Py_ssize_t k = 0; k < nv; k++) {
            PyObject *pt = PySequence_Fast(PySequence_Fast_GET_ITEM(pf, k), "vertex must be a sequence");
            if (!pt) { Py_DECREF(pf); Py_DECREF(lf); return NULL; }
            xs[k] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(pt, 0));
            ys[k] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(pt, 1));
            Py_DECREF(pt);
            if (!have) { bx0 = bx1 = xs[k]; by0 = by1 = ys[k]; have = 1; }
            else {
                if (xs[k] < bx0) bx0 = xs[k]; if (xs[k] > bx1) bx1 = xs[k];
                if (ys[k] < by0) by0 = ys[k]; if (ys[k] > by1) by1 = ys[k];
            }
        }
        Py_DECREF(pf);
        off += 1 + 2 * nv;
    }
    Py_DECREF(lf);
    if (PyErr_Occurred()) return NULL;
    buf[0] = (double)nl;
    buf[1] = bx0; buf[2] = by0; buf[3] = bx1; buf[4] = by1;
    return PyBytes_FromStringAndSize((const char *)buf, off * (Py_ssize_t)sizeof(double));
}

/* ---- find_slot ------------------------------------------------------------------- */

static int cmp_dbl(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* build a BlkView over a raw double buffer (same layout as a pack blob) */
static int blk_view_raw(const double *d, Py_ssize_t nd, BlkView *v) {
    if (nd < 5) return 0;
    v->d = d;
    v->nlayers = (int)d[0];
    if (v->nlayers < 0 || v->nlayers > MAXL) return 0;
    Py_ssize_t off = 5;
    for (int i = 0; i < v->nlayers; i++) {
        if (off >= nd) return 0;
        v->loff[i] = (int)off;
        int nv = (int)d[off];
        if (nv < 0 || nv > MAXV) return 0;
        off += 1 + 2 * nv;
    }
    return off <= nd;
}

/* file-static parse buffers, GIL-serialized; filled by parse_bay, read by slot_search */
static BlkView g_bv[MAXB];
static double g_ent[MAXB], g_exi[MAXB];

/* Parse packs/scheds into g_bv/g_ent/g_exi. Returns n and hands back the two
 * PySequence_Fast refs (the BlkViews point into the pack bytes those sequences
 * keep alive; the caller releases them AFTER the search). -1 with exception set. */
static Py_ssize_t parse_bay(PyObject *packs, PyObject *scheds,
                            PyObject **pf_out, PyObject **sf_out) {
    PyObject *pf = PySequence_Fast(packs, "packs must be a sequence");
    if (!pf) return -1;
    PyObject *sf = PySequence_Fast(scheds, "scheds must be a sequence");
    if (!sf) { Py_DECREF(pf); return -1; }
    Py_ssize_t n = PySequence_Fast_GET_SIZE(pf);
    if (n != PySequence_Fast_GET_SIZE(sf) || n > MAXB) {
        Py_DECREF(pf); Py_DECREF(sf);
        PyErr_SetString(PyExc_ValueError, "packs/scheds mismatch or too many blocks");
        return -1;
    }
    for (Py_ssize_t i = 0; i < n; i++) {
        if (!blk_view(PySequence_Fast_GET_ITEM(pf, i), &g_bv[i])) {
            Py_DECREF(pf); Py_DECREF(sf);
            PyErr_SetString(PyExc_ValueError, "bad placed pack");
            return -1;
        }
        PyObject *tf = PySequence_Fast(PySequence_Fast_GET_ITEM(sf, i), "sched must be a sequence");
        if (!tf) { Py_DECREF(pf); Py_DECREF(sf); return -1; }
        g_ent[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(tf, 0));
        g_exi[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(tf, 1));
        Py_DECREF(tf);
    }
    if (PyErr_Occurred()) { Py_DECREF(pf); Py_DECREF(sf); return -1; }
    *pf_out = pf;
    *sf_out = sf;
    return n;
}

static Py_ssize_t g_last_blk = -1;

/* candidates = sorted unique {r_time} U {e | e > r_time}.  scan_best evaluates
 * many spatial candidates against the same schedule, so it prepares this once. */
static int build_slot_candidates(Py_ssize_t n, double r_time, Py_ssize_t cap,
                                 double *cand) {
    int nc = 0;
    cand[nc++] = r_time;
    for (Py_ssize_t i = 0; i < n; i++) if (g_exi[i] > r_time) cand[nc++] = g_exi[i];
    qsort(cand, (size_t)nc, sizeof(double), cmp_dbl);
    int m = 0;
    for (int i = 0; i < nc; i++) if (i == 0 || cand[i] != cand[m - 1]) cand[m++] = cand[i];
    nc = m;
    if (cap >= 0 && cap < nc) nc = (int)cap;
    return nc;
}

/* Earliest crane-feasible slot using a prepared candidate-time list. */
static int slot_search_prepared(Py_ssize_t n, const BlkView *nbp, double proc,
                                const double *cand, int nc,
                                double *o_entry, double *o_exit) {
    const BlkView nb = *nbp;

    for (int c = 0; c < nc; c++) {
        double entry = cand[c];
        double exit_t = entry + proc;
        int blocked = 0;

        /* stage-2: crane entry vs blocks with a < entry < e (June-12 strict rule) */
        if (g_last_blk >= 0 && g_last_blk < n) {
            Py_ssize_t i = g_last_blk;
            if (g_ent[i] < entry && entry < g_exi[i]) {
                if (!aabb_miss(&nb, &g_bv[i]) && sweep_blocked(&nb, &g_bv[i])) {
                    blocked = 1;
                }
            }
        }
        for (Py_ssize_t i = 0; i < n && !blocked; i++) {
            if (i == g_last_blk) continue;
            if (!(g_ent[i] < entry && entry < g_exi[i])) continue;
            if (aabb_miss(&nb, &g_bv[i])) continue;
            if (sweep_blocked(&nb, &g_bv[i])) {
                blocked = 1;
                g_last_blk = i;
            }
        }
        if (blocked) continue;

        /* stage-3: crane exit vs blocks with a < exit_t < e */
        if (g_last_blk >= 0 && g_last_blk < n) {
            Py_ssize_t i = g_last_blk;
            if (g_ent[i] < exit_t && exit_t < g_exi[i]) {
                if (!aabb_miss(&nb, &g_bv[i]) && sweep_blocked(&nb, &g_bv[i])) {
                    blocked = 1;
                }
            }
        }
        for (Py_ssize_t i = 0; i < n && !blocked; i++) {
            if (i == g_last_blk) continue;
            if (!(g_ent[i] < exit_t && exit_t < g_exi[i])) continue;
            if (aabb_miss(&nb, &g_bv[i])) continue;
            if (sweep_blocked(&nb, &g_bv[i])) {
                blocked = 1;
                g_last_blk = i;
            }
        }
        if (blocked) continue;

        /* stage-4 pre-check: interior blocks, INCLUSIVE bounds (June-12 rule:
         * a_o == entry / e_o == exit_t pairs are not covered by stages 2/3) */
        if (g_last_blk >= 0 && g_last_blk < n) {
            Py_ssize_t i = g_last_blk;
            if (g_ent[i] >= entry && g_exi[i] <= exit_t) {
                if (static_collides(&nb, &g_bv[i])) {
                    blocked = 1;
                }
            }
        }
        for (Py_ssize_t i = 0; i < n && !blocked; i++) {
            if (i == g_last_blk) continue;
            if (g_ent[i] < entry || g_exi[i] > exit_t) continue;
            if (static_collides(&nb, &g_bv[i])) {
                blocked = 1;
                g_last_blk = i;
            }
        }
        if (blocked) continue;

        *o_entry = entry;
        *o_exit = exit_t;
        return 1;
    }
    return 0;
}

/* Earliest crane-feasible slot for nb among the n parsed views; 1 = found. */
static int slot_search(Py_ssize_t n, const BlkView *nbp, double r_time, double proc,
                       Py_ssize_t cap, double *o_entry, double *o_exit) {
    static double cand[MAXB + 1];
    int nc = build_slot_candidates(n, r_time, cap, cand);
    return slot_search_prepared(n, nbp, proc, cand, nc, o_entry, o_exit);
}

/* Copy base-pack bytes shifted by (dx, dy) into out[] and build its view; 1 = ok. */
static int shift_base(PyObject *newpack, double dx, double dy,
                      double *out, Py_ssize_t cap_nd, BlkView *nb) {
    if (!PyBytes_Check(newpack)) return 0;
    Py_ssize_t nd = PyBytes_GET_SIZE(newpack) / (Py_ssize_t)sizeof(double);
    if (nd < 5 || nd > cap_nd) return 0;
    memcpy(out, PyBytes_AS_STRING(newpack), (size_t)nd * sizeof(double));
    out[1] += dx; out[2] += dy;   /* bbox */
    out[3] += dx; out[4] += dy;
    Py_ssize_t off = 5;
    int nl = (int)out[0];
    if (nl < 0 || nl > MAXL) return 0;
    for (int i = 0; i < nl; i++) {
        if (off >= nd) return 0;
        int nv = (int)out[off];
        if (nv < 0 || nv > MAXV || off + 1 + 2 * nv > nd) return 0;
        double *xs = out + off + 1, *ys = out + off + 1 + nv;
        for (int k = 0; k < nv; k++) { xs[k] += dx; ys[k] += dy; }
        off += 1 + 2 * nv;
    }
    return blk_view_raw(out, nd, nb);
}

static PyObject *find_slot_core(PyObject *packs, PyObject *scheds,
                                const BlkView *nbp, Py_ssize_t cap,
                                double r_time, double proc);

static PyObject *py_find_slot(PyObject *self, PyObject *args) {
    PyObject *packs, *scheds, *newpack;
    double r_time, proc;
    if (!PyArg_ParseTuple(args, "OOOdd", &packs, &scheds, &newpack, &r_time, &proc))
        return NULL;
    BlkView nb;
    if (!blk_view(newpack, &nb)) { PyErr_SetString(PyExc_ValueError, "bad new pack"); return NULL; }
    return find_slot_core(packs, scheds, &nb, -1, r_time, proc);
}

/* find_slot_cap(packs, scheds, newpack, cap, r_time, proc): same search, but only
 * considers the earliest `cap` unique candidate entries after sorting. */
static PyObject *py_find_slot_cap(PyObject *self, PyObject *args) {
    PyObject *packs, *scheds, *newpack;
    Py_ssize_t cap;
    double r_time, proc;
    if (!PyArg_ParseTuple(args, "OOOndd", &packs, &scheds, &newpack, &cap, &r_time, &proc))
        return NULL;
    BlkView nb;
    if (!blk_view(newpack, &nb)) { PyErr_SetString(PyExc_ValueError, "bad new pack"); return NULL; }
    return find_slot_core(packs, scheds, &nb, cap, r_time, proc);
}

/* find_slot_at(packs, scheds, base_newpack, dx, dy, r_time, proc): identical search
 * with the new block's pack translated by (dx, dy) on the fly. The pack stores plain
 * absolute doubles, and the caller's base pack is built at (0,0) with the generator-
 * guaranteed (0,0) reference vertex, so `coord + dx` here is the SAME IEEE operation
 * the Python path performs in _translate_verts -- byte-identical geometry. */
static PyObject *py_find_slot_at(PyObject *self, PyObject *args) {
    PyObject *packs, *scheds, *newpack;
    double dx, dy, r_time, proc;
    if (!PyArg_ParseTuple(args, "OOOdddd", &packs, &scheds, &newpack,
                          &dx, &dy, &r_time, &proc))
        return NULL;
    static double shifted[5 + MAXL * (1 + 2 * MAXV)];
    BlkView nb;
    if (!shift_base(newpack, dx, dy, shifted,
                    (Py_ssize_t)(sizeof(shifted) / sizeof(double)), &nb)) {
        PyErr_SetString(PyExc_ValueError, "bad new pack");
        return NULL;
    }
    return find_slot_core(packs, scheds, &nb, -1, r_time, proc);
}

static PyObject *find_slot_core(PyObject *packs, PyObject *scheds,
                                const BlkView *nbp, Py_ssize_t cap,
                                double r_time, double proc) {
    PyObject *pf, *sf;
    Py_ssize_t n = parse_bay(packs, scheds, &pf, &sf);
    if (n < 0) return NULL;
    double entry, exit_t;
    int found = slot_search(n, nbp, r_time, proc, cap, &entry, &exit_t);
    Py_DECREF(pf); Py_DECREF(sf);
    if (!found) Py_RETURN_NONE;
    /* return Python INTS (not floats) to be byte-identical to the pure-Python
     * _find_earliest_slot: all inputs are integer time points, so entry/exit_t are
     * exact integer-valued doubles; a float return perturbs a downstream tie-break
     * (0 value mismatches but a different trajectory). llround is exact here. */
    return Py_BuildValue("(LL)", (long long)llround(entry), (long long)llround(exit_t));
}

/* scan_best(packs, scheds, base_pack, cands, bay_w, bay_h, lx0, ly0, lx1, ly1,
 *           r_time, proc, due, w1, w2, obj2, w3, pref, w4)
 * -> None | (score, px, py, entry, exit)
 *
 * Whole candidate-list evaluation for one (bay, orient): per candidate, EXACT bay
 * containment (utils.Bay.contains_block: >= 0 / <= w,h, NO epsilon), slot search on
 * the (dx,dy)-shifted base pack, then the score in _placement_score's exact
 * left-to-right expression order (obj2 and pref are candidate-independent and are
 * computed by the Python caller). Argmin under strict <, first-of-equals wins --
 * the same selection the per-candidate Python loop makes. Packs/scheds are parsed
 * ONCE per call instead of once per candidate. */
static PyObject *py_scan_best(PyObject *self, PyObject *args) {
    PyObject *packs, *scheds, *newpack, *cands;
    double bay_w, bay_h, lx0, ly0, lx1, ly1, r_time, proc;
    double w1, w2, obj2, w3, pref, w4;
    long long due;
    if (!PyArg_ParseTuple(args, "OOOOddddddddLdddddd",
                          &packs, &scheds, &newpack, &cands,
                          &bay_w, &bay_h, &lx0, &ly0, &lx1, &ly1,
                          &r_time, &proc, &due, &w1, &w2, &obj2, &w3, &pref, &w4))
        return NULL;

    PyObject *pf, *sf;
    Py_ssize_t n = parse_bay(packs, scheds, &pf, &sf);
    if (n < 0) return NULL;
    PyObject *cf = NULL;
    const long long *flat = NULL;
    Py_ssize_t m = 0;
    if (PyBytes_Check(cands)) {
        Py_ssize_t nd = PyBytes_GET_SIZE(cands);
        if (nd % (Py_ssize_t)(2 * sizeof(long long)) != 0) {
            Py_DECREF(pf); Py_DECREF(sf);
            PyErr_SetString(PyExc_ValueError, "flat candidates size mismatch");
            return NULL;
        }
        flat = (const long long *)PyBytes_AS_STRING(cands);
        m = nd / (Py_ssize_t)(2 * sizeof(long long));
    } else {
        cf = PySequence_Fast(cands, "cands must be a sequence");
        if (!cf) { Py_DECREF(pf); Py_DECREF(sf); return NULL; }
        m = PySequence_Fast_GET_SIZE(cf);
    }

    static double shifted[5 + MAXL * (1 + 2 * MAXV)];
    double best_score = 0.0;
    long long bx = 0, by = 0, bent = 0, bexi = 0;
    int have = 0;

    for (Py_ssize_t k = 0; k < m; k++) {
        long long px, py;
        if (flat) {
            px = flat[2 * k];
            py = flat[2 * k + 1];
        } else {
            PyObject *pt = PySequence_Fast(PySequence_Fast_GET_ITEM(cf, k),
                                           "candidate must be a sequence");
            if (!pt) goto fail;
            px = PyLong_AsLongLong(PySequence_Fast_GET_ITEM(pt, 0));
            py = PyLong_AsLongLong(PySequence_Fast_GET_ITEM(pt, 1));
            Py_DECREF(pt);
            if (PyErr_Occurred()) goto fail;
        }
        if (!((double)px + lx0 >= 0.0 && (double)py + ly0 >= 0.0
              && (double)px + lx1 <= bay_w && (double)py + ly1 <= bay_h))
            continue;
        BlkView nb;
        if (!shift_base(newpack, (double)px, (double)py, shifted,
                        (Py_ssize_t)(sizeof(shifted) / sizeof(double)), &nb)) {
            PyErr_SetString(PyExc_ValueError, "bad new pack");
            goto fail;
        }
        double entry, exit_t;
        if (!slot_search(n, &nb, r_time, proc, -1, &entry, &exit_t)) continue;
        long long ient = (long long)llround(entry);
        long long iexi = (long long)llround(exit_t);
        long long tard = iexi - due;
        if (tard < 0) tard = 0;
        double score = w1 * (double)tard + w2 * obj2 + w3 * pref
                       + w4 * ((double)py + ly1);
        if (!have || score < best_score) {
            have = 1;
            best_score = score;
            bx = px; by = py; bent = ient; bexi = iexi;
        }
    }
    Py_XDECREF(cf);
    Py_DECREF(pf); Py_DECREF(sf);
    if (!have) Py_RETURN_NONE;
    return Py_BuildValue("(dLLLL)", best_score, bx, by, bent, bexi);
fail:
    Py_XDECREF(cf);
    Py_DECREF(pf); Py_DECREF(sf);
    return NULL;
}

typedef struct {
    double score;
    long long x, y, entry, exit_t;
    Py_ssize_t rank;
} RankedCandidate;

static int cmp_ranked_candidate(const void *ap, const void *bp) {
    const RankedCandidate *a = (const RankedCandidate *)ap;
    const RankedCandidate *b = (const RankedCandidate *)bp;
    if (a->score < b->score) return -1;
    if (a->score > b->score) return 1;
    return (a->rank > b->rank) - (a->rank < b->rank);
}

/* scan_ranked has scan_best's inputs but returns every slot-feasible candidate in
 * stable score order. Python then applies the authoritative future-obstruction check
 * and takes its exact top-k. The stable rank tie-break matches Python's stable sort. */
static PyObject *py_scan_ranked(PyObject *self, PyObject *args) {
    PyObject *packs, *scheds, *newpack, *cands;
    double bay_w, bay_h, lx0, ly0, lx1, ly1, r_time, proc;
    double w1, w2, obj2, w3, pref, w4;
    long long due;
    if (!PyArg_ParseTuple(args, "OOOOddddddddLdddddd",
                          &packs, &scheds, &newpack, &cands,
                          &bay_w, &bay_h, &lx0, &ly0, &lx1, &ly1,
                          &r_time, &proc, &due, &w1, &w2, &obj2, &w3, &pref, &w4))
        return NULL;

    PyObject *pf, *sf;
    Py_ssize_t n = parse_bay(packs, scheds, &pf, &sf);
    if (n < 0) return NULL;
    PyObject *cf = PySequence_Fast(cands, "cands must be a sequence");
    if (!cf) { Py_DECREF(pf); Py_DECREF(sf); return NULL; }
    Py_ssize_t m = PySequence_Fast_GET_SIZE(cf);
    RankedCandidate *rows = PyMem_Malloc((size_t)(m > 0 ? m : 1) * sizeof(*rows));
    if (!rows) {
        Py_DECREF(cf); Py_DECREF(pf); Py_DECREF(sf);
        return PyErr_NoMemory();
    }

    static double shifted[5 + MAXL * (1 + 2 * MAXV)];
    double slot_candidates[MAXB + 1];
    int slot_count = build_slot_candidates(
        n, r_time, -1, slot_candidates);
    Py_ssize_t nr = 0;
    for (Py_ssize_t k = 0; k < m; k++) {
        PyObject *pt = PySequence_Fast(PySequence_Fast_GET_ITEM(cf, k),
                                       "candidate must be a sequence");
        if (!pt) goto fail_ranked;
        long long px = PyLong_AsLongLong(PySequence_Fast_GET_ITEM(pt, 0));
        long long py = PyLong_AsLongLong(PySequence_Fast_GET_ITEM(pt, 1));
        Py_DECREF(pt);
        if (PyErr_Occurred()) goto fail_ranked;
        if (!((double)px + lx0 >= 0.0 && (double)py + ly0 >= 0.0
              && (double)px + lx1 <= bay_w && (double)py + ly1 <= bay_h))
            continue;
        BlkView nb;
        if (!shift_base(newpack, (double)px, (double)py, shifted,
                        (Py_ssize_t)(sizeof(shifted) / sizeof(double)), &nb)) {
            PyErr_SetString(PyExc_ValueError, "bad new pack");
            goto fail_ranked;
        }
        double entry, exit_t;
        if (!slot_search_prepared(
                n, &nb, proc, slot_candidates, slot_count, &entry, &exit_t))
            continue;
        long long ient = (long long)llround(entry);
        long long iexi = (long long)llround(exit_t);
        long long tard = iexi - due;
        if (tard < 0) tard = 0;
        rows[nr].score = w1 * (double)tard + w2 * obj2 + w3 * pref
                         + w4 * ((double)py + ly1);
        rows[nr].x = px;
        rows[nr].y = py;
        rows[nr].entry = ient;
        rows[nr].exit_t = iexi;
        rows[nr].rank = k;
        nr++;
    }

    qsort(rows, (size_t)nr, sizeof(*rows), cmp_ranked_candidate);
    PyObject *result = PyList_New(nr);
    if (!result) goto fail_ranked;
    for (Py_ssize_t i = 0; i < nr; i++) {
        PyObject *row = Py_BuildValue("(dLLLL)", rows[i].score, rows[i].x, rows[i].y,
                                      rows[i].entry, rows[i].exit_t);
        if (!row) {
            Py_DECREF(result);
            goto fail_ranked;
        }
        PyList_SET_ITEM(result, i, row);
    }
    PyMem_Free(rows);
    Py_DECREF(cf); Py_DECREF(pf); Py_DECREF(sf);
    return result;

fail_ranked:
    PyMem_Free(rows);
    Py_DECREF(cf); Py_DECREF(pf); Py_DECREF(sf);
    return NULL;
}

static PyMethodDef methods[] = {
    {"pack", py_pack, METH_VARARGS, "pack world-coordinate layers into a geometry blob"},
    {"scan_best", py_scan_best, METH_VARARGS,
     "evaluate a candidate list for one (bay, orient): containment + slot + score + argmin"},
    {"scan_ranked", py_scan_ranked, METH_VARARGS,
     "return all slot-feasible candidates in stable score order"},
    {"find_slot", py_find_slot, METH_VARARGS,
     "earliest crane-feasible (entry, exit) or None; exact port of _find_earliest_slot"},
    {"find_slot_cap", py_find_slot_cap, METH_VARARGS,
     "find_slot with only the earliest N unique candidate entries"},
    {"find_slot_at", py_find_slot_at, METH_VARARGS,
     "find_slot with the new block's base pack translated by (dx, dy) on the fly"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT, "_accessscan", "access-only ranked slot scan", -1, methods,
    NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit__accessscan(void) {
    return PyModule_Create(&moduledef);
}
