/* fastcand: fused candidate generation + rank-and-cap for _try_place_block.
 *
 * Replicates EXACTLY, in one call, the engine's per-(bay, orient) sequence:
 *   bg._candidate_positions(bay_w, bay_h, placed, bb)   (bottom-left-fill cross product)
 *   _rank_and_cap_candidates(cands, bb, placed_aabbs, cap)
 *
 * Semantics mirrored from the Python (myalgorithm.py / baseline_greedy.py):
 *   xs = {max(0, ceil(-lx0))} U {ceil(r[2]-lx0) for r in placed_rects}, sorted unique
 *   ys = {max(0, ceil(-ly0))} U {ceil(r[3]-ly0) for r in placed_rects}, sorted unique
 *   candidates = [(x, y) for x in xs for y in ys
 *                 if x+lx1 <= bay_w+1e-6 and y+ly1 <= bay_h+1e-6]   (x-major order)
 *   if len(candidates) <= cap: return candidates                    (natural order)
 *   else rank by (aabb_overlap_count, y+ly1, x, y) ascending, return first cap.
 *     overlap: strict < on both axes, candidate AABB = (x+lx0, y+ly0, x+lx1, y+ly1).
 *
 * The (int, float, int, int) rank tuple compares identically in C doubles: the
 * magnitudes here (bay coords < 1e6) convert exactly.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    long long cnt;
    double top;
    long long px;
    long long py;
} Cand;

static int cand_cmp(const void *a, const void *b) {
    const Cand *x = (const Cand *)a, *y = (const Cand *)b;
    if (x->cnt != y->cnt) return x->cnt < y->cnt ? -1 : 1;
    if (x->top != y->top) return x->top < y->top ? -1 : 1;
    if (x->px  != y->px)  return x->px  < y->px  ? -1 : 1;
    if (x->py  != y->py)  return x->py  < y->py  ? -1 : 1;
    return 0;
}

static inline int cand_worse(const Cand *a, const Cand *b) {
    return cand_cmp(a, b) > 0;
}

static void heap_sift_down(Cand *heap, Py_ssize_t n, Py_ssize_t i) {
    while (1) {
        Py_ssize_t l = 2 * i + 1;
        Py_ssize_t r = l + 1;
        Py_ssize_t worst = i;
        if (l < n && cand_worse(&heap[l], &heap[worst])) worst = l;
        if (r < n && cand_worse(&heap[r], &heap[worst])) worst = r;
        if (worst == i) break;
        Cand tmp = heap[i];
        heap[i] = heap[worst];
        heap[worst] = tmp;
        i = worst;
    }
}

static void heap_sift_up(Cand *heap, Py_ssize_t i) {
    while (i > 0) {
        Py_ssize_t p = (i - 1) / 2;
        if (!cand_worse(&heap[i], &heap[p])) break;
        Cand tmp = heap[i];
        heap[i] = heap[p];
        heap[p] = tmp;
        i = p;
    }
}

static void heapify(Cand *heap, Py_ssize_t n) {
    for (Py_ssize_t i = n / 2; i-- > 0;) heap_sift_down(heap, n, i);
}

static int ll_cmp(const void *a, const void *b) {
    long long x = *(const long long *)a, y = *(const long long *)b;
    return x < y ? -1 : (x > y ? 1 : 0);
}

/* sort + dedupe in place; returns new length */
static Py_ssize_t sort_unique(long long *arr, Py_ssize_t n) {
    if (n <= 1) return n;
    qsort(arr, (size_t)n, sizeof(long long), ll_cmp);
    Py_ssize_t w = 1;
    for (Py_ssize_t i = 1; i < n; i++)
        if (arr[i] != arr[w - 1]) arr[w++] = arr[i];
    return w;
}

/* Grow-only scratch buffers, reused across calls (GIL-serialized, so no races).
 * A per-call malloc of the cross-product array (~500KB on a dense 125-block bay)
 * crosses glibc's mmap threshold, so every call paid mmap/munmap + kernel page
 * zeroing -- measured as a 22% WHOLE-PIPELINE slowdown on prob_38. Reuse keeps
 * the pages mapped and warm. */
static double *g_rects = NULL;      /* 4*m doubles: rx0 | ry0 | rx1 | ry1 */
static long long *g_edges = NULL;   /* 2*(m+1): xs | ys */
static Cand *g_cands = NULL;
static size_t g_rects_cap = 0, g_edges_cap = 0, g_cands_cap = 0;
static long long *g_pairs = NULL;
static size_t g_pairs_cap = 0;

static void *grow(void **buf, size_t *cap_now, size_t need, size_t itemsz) {
    if (need <= *cap_now) return *buf;
    size_t newcap = need + need / 2 + 64;
    void *p = realloc(*buf, newcap * itemsz);
    if (p) {
        *buf = p;
        *cap_now = newcap;
    }
    return p;
}

static PyObject *gen_ranked(PyObject *self, PyObject *args) {
    double bay_w, bay_h, lx0, ly0, lx1, ly1;
    PyObject *rects_obj;
    long long cap;
    if (!PyArg_ParseTuple(args, "ddOddddL", &bay_w, &bay_h, &rects_obj,
                          &lx0, &ly0, &lx1, &ly1, &cap))
        return NULL;

    PyObject *rects = PySequence_Fast(rects_obj, "placed_rects must be a sequence");
    if (!rects) return NULL;
    Py_ssize_t m = PySequence_Fast_GET_SIZE(rects);

    PyObject *out = NULL;
    double *rx0, *ry0, *rx1, *ry1;
    long long *xs, *ys;
    Cand *cands = NULL;

    if (!grow((void **)&g_rects, &g_rects_cap, (size_t)(4 * (m + 1)), sizeof(double))
        || !grow((void **)&g_edges, &g_edges_cap, (size_t)(2 * (m + 1)), sizeof(long long))) {
        PyErr_NoMemory();
        goto fail;
    }
    rx0 = g_rects;
    ry0 = g_rects + (m + 1);
    rx1 = g_rects + 2 * (m + 1);
    ry1 = g_rects + 3 * (m + 1);
    xs = g_edges;
    ys = g_edges + (m + 1);

    for (Py_ssize_t i = 0; i < m; i++) {
        PyObject *r = PySequence_Fast_GET_ITEM(rects, i);
        PyObject *rf = PySequence_Fast(r, "rect must be a sequence");
        if (!rf) goto fail;
        if (PySequence_Fast_GET_SIZE(rf) < 4) {
            Py_DECREF(rf);
            PyErr_SetString(PyExc_ValueError, "rect needs 4 items");
            goto fail;
        }
        rx0[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 0));
        ry0[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 1));
        rx1[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 2));
        ry1[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 3));
        Py_DECREF(rf);
        if (PyErr_Occurred()) goto fail;
    }

    /* edge sets */
    long long x0 = (long long)ceil(-lx0);
    long long y0 = (long long)ceil(-ly0);
    xs[0] = x0 > 0 ? x0 : 0;
    ys[0] = y0 > 0 ? y0 : 0;
    for (Py_ssize_t i = 0; i < m; i++) {
        xs[i + 1] = (long long)ceil(rx1[i] - lx0);
        ys[i + 1] = (long long)ceil(ry1[i] - ly0);
    }
    Py_ssize_t nx = sort_unique(xs, m + 1);
    Py_ssize_t ny = sort_unique(ys, m + 1);

    /* filtered cross product, x-major (matches the Python loop order) */
    if (!grow((void **)&g_cands, &g_cands_cap,
              (size_t)(nx * ny > 0 ? nx * ny : 1), sizeof(Cand))) {
        PyErr_NoMemory();
        goto fail;
    }
    cands = g_cands;
    Py_ssize_t n = 0;
    for (Py_ssize_t i = 0; i < nx; i++) {
        if ((double)xs[i] + lx1 > bay_w + 1e-6) continue;
        for (Py_ssize_t j = 0; j < ny; j++) {
            if ((double)ys[j] + ly1 > bay_h + 1e-6) continue;
            cands[n].px = xs[i];
            cands[n].py = ys[j];
            n++;
        }
    }

    if (n > cap) {
        Py_ssize_t kcap = (Py_ssize_t)cap;
        for (Py_ssize_t k = 0; k < n; k++) {
            double cx0 = (double)cands[k].px + lx0;
            double cy0 = (double)cands[k].py + ly0;
            double cx1 = (double)cands[k].px + lx1;
            double cy1 = (double)cands[k].py + ly1;
            long long cnt = 0;
            for (Py_ssize_t i = 0; i < m; i++)
                cnt += (long long)((cx0 < rx1[i]) & (rx0[i] < cx1)
                                   & (cy0 < ry1[i]) & (ry0[i] < cy1));
            cands[k].cnt = cnt;
            cands[k].top = cy1;
        }
        heapify(cands, kcap);
        for (Py_ssize_t k = kcap; k < n; k++) {
            if (cand_cmp(&cands[k], &cands[0]) < 0) {
                cands[0] = cands[k];
                heap_sift_down(cands, kcap, 0);
            }
        }
        qsort(cands, (size_t)kcap, sizeof(Cand), cand_cmp);
        n = kcap;
    }

    out = PyList_New(n);
    if (!out) goto fail;
    for (Py_ssize_t k = 0; k < n; k++) {
        PyObject *t = Py_BuildValue("(LL)", cands[k].px, cands[k].py);
        if (!t) {
            Py_DECREF(out);
            out = NULL;
            goto fail;
        }
        PyList_SET_ITEM(out, k, t);
    }

fail:
    /* scratch buffers are static and reused; only the sequence ref is per-call */
    Py_DECREF(rects);
    return out;
}

static PyObject *gen_ranked_flat(PyObject *self, PyObject *args) {
    double bay_w, bay_h, lx0, ly0, lx1, ly1;
    PyObject *rects_obj;
    long long cap;
    if (!PyArg_ParseTuple(args, "ddOddddL", &bay_w, &bay_h, &rects_obj,
                          &lx0, &ly0, &lx1, &ly1, &cap))
        return NULL;

    PyObject *rects = PySequence_Fast(rects_obj, "placed_rects must be a sequence");
    if (!rects) return NULL;
    Py_ssize_t m = PySequence_Fast_GET_SIZE(rects);

    double *rx0, *ry0, *rx1, *ry1;
    long long *xs, *ys;
    Cand *cands = NULL;

    if (!grow((void **)&g_rects, &g_rects_cap, (size_t)(4 * (m + 1)), sizeof(double))
        || !grow((void **)&g_edges, &g_edges_cap, (size_t)(2 * (m + 1)), sizeof(long long))) {
        PyErr_NoMemory();
        goto fail;
    }
    rx0 = g_rects;
    ry0 = g_rects + (m + 1);
    rx1 = g_rects + 2 * (m + 1);
    ry1 = g_rects + 3 * (m + 1);
    xs = g_edges;
    ys = g_edges + (m + 1);

    for (Py_ssize_t i = 0; i < m; i++) {
        PyObject *r = PySequence_Fast_GET_ITEM(rects, i);
        PyObject *rf = PySequence_Fast(r, "rect must be a sequence");
        if (!rf) goto fail;
        if (PySequence_Fast_GET_SIZE(rf) < 4) {
            Py_DECREF(rf);
            PyErr_SetString(PyExc_ValueError, "rect needs 4 items");
            goto fail;
        }
        rx0[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 0));
        ry0[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 1));
        rx1[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 2));
        ry1[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(rf, 3));
        Py_DECREF(rf);
        if (PyErr_Occurred()) goto fail;
    }

    long long x0 = (long long)ceil(-lx0);
    long long y0 = (long long)ceil(-ly0);
    xs[0] = x0 > 0 ? x0 : 0;
    ys[0] = y0 > 0 ? y0 : 0;
    for (Py_ssize_t i = 0; i < m; i++) {
        xs[i + 1] = (long long)ceil(rx1[i] - lx0);
        ys[i + 1] = (long long)ceil(ry1[i] - ly0);
    }
    Py_ssize_t nx = sort_unique(xs, m + 1);
    Py_ssize_t ny = sort_unique(ys, m + 1);

    if (!grow((void **)&g_cands, &g_cands_cap,
              (size_t)(nx * ny > 0 ? nx * ny : 1), sizeof(Cand))) {
        PyErr_NoMemory();
        goto fail;
    }
    cands = g_cands;
    Py_ssize_t n = 0;
    for (Py_ssize_t i = 0; i < nx; i++) {
        if ((double)xs[i] + lx1 > bay_w + 1e-6) continue;
        for (Py_ssize_t j = 0; j < ny; j++) {
            if ((double)ys[j] + ly1 > bay_h + 1e-6) continue;
            cands[n].px = xs[i];
            cands[n].py = ys[j];
            n++;
        }
    }

    if (n > cap) {
        Py_ssize_t kcap = (Py_ssize_t)cap;
        for (Py_ssize_t k = 0; k < n; k++) {
            double cx0 = (double)cands[k].px + lx0;
            double cy0 = (double)cands[k].py + ly0;
            double cx1 = (double)cands[k].px + lx1;
            double cy1 = (double)cands[k].py + ly1;
            long long cnt = 0;
            for (Py_ssize_t i = 0; i < m; i++)
                cnt += (long long)((cx0 < rx1[i]) & (rx0[i] < cx1)
                                   & (cy0 < ry1[i]) & (ry0[i] < cy1));
            cands[k].cnt = cnt;
            cands[k].top = cy1;
        }
        heapify(cands, kcap);
        for (Py_ssize_t k = kcap; k < n; k++) {
            if (cand_cmp(&cands[k], &cands[0]) < 0) {
                cands[0] = cands[k];
                heap_sift_down(cands, kcap, 0);
            }
        }
        qsort(cands, (size_t)kcap, sizeof(Cand), cand_cmp);
        n = kcap;
    }

    if (!grow((void **)&g_pairs, &g_pairs_cap, (size_t)(2 * n > 0 ? 2 * n : 1),
              sizeof(long long))) {
        PyErr_NoMemory();
        goto fail;
    }
    for (Py_ssize_t k = 0; k < n; k++) {
        g_pairs[2 * k] = cands[k].px;
        g_pairs[2 * k + 1] = cands[k].py;
    }
    PyObject *out = PyBytes_FromStringAndSize((const char *)g_pairs,
                                              (Py_ssize_t)(2 * n * sizeof(long long)));
    Py_DECREF(rects);
    return out;

fail:
    Py_DECREF(rects);
    return NULL;
}

static PyMethodDef methods[] = {
    {"gen_ranked", gen_ranked, METH_VARARGS,
     "gen_ranked(bay_w, bay_h, placed_rects, lx0, ly0, lx1, ly1, cap) -> [(x, y)]"},
    {"gen_ranked_flat", gen_ranked_flat, METH_VARARGS,
     "gen_ranked_flat(...same args...) -> packed int64 x/y pairs as bytes"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef mod = {
    PyModuleDef_HEAD_INIT, "_fastcand", NULL, -1, methods
};

PyMODINIT_FUNC PyInit__fastcand(void) {
    return PyModule_Create(&mod);
}
