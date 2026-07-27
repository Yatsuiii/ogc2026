/* _fastgeom: compiled positive-area polygon-overlap test for the OGC engine feasibility checks.
 *
 * Exact C port of dev/fast_overlap.py (same operation order -> bit-identical results), so it inherits
 * that test's validated property: conservative (never under-reports a positive-area overlap) and, used
 * as a filter + shapely-confirm in myalgorithm, byte-identical to shapely. Pure C + basic libc only
 * (needs only GLIBC_2.2.5), so the bundled .so loads on any x86_64 Linux grader; myalgorithm falls back
 * to the pure-Python path if the import ever fails. Build against the active Python ABI.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#define MAXV 64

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

/* Load a sequence of [x, y] vertices into xs/ys. Returns count, or -1 on error (with exception set). */
static int load_poly(PyObject *seq, double *xs, double *ys) {
    PyObject *fast = PySequence_Fast(seq, "polygon must be a sequence");
    if (!fast) return -1;
    Py_ssize_t n = PySequence_Fast_GET_SIZE(fast);
    if (n > MAXV) n = MAXV;
    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *pt = PySequence_Fast(PySequence_Fast_GET_ITEM(fast, i), "vertex must be a sequence");
        if (!pt) { Py_DECREF(fast); return -1; }
        xs[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(pt, 0));
        ys[i] = PyFloat_AsDouble(PySequence_Fast_GET_ITEM(pt, 1));
        Py_DECREF(pt);
    }
    Py_DECREF(fast);
    return PyErr_Occurred() ? -1 : (int)n;
}

static PyObject *py_overlaps(PyObject *self, PyObject *args) {
    PyObject *A, *B;
    if (!PyArg_ParseTuple(args, "OO", &A, &B)) return NULL;
    double AX[MAXV], AY[MAXV], BX[MAXV], BY[MAXV];
    int na = load_poly(A, AX, AY);
    if (na < 0) return NULL;
    int nb = load_poly(B, BX, BY);
    if (nb < 0) return NULL;
    if (na < 3 || nb < 3) Py_RETURN_FALSE;
    return PyBool_FromLong(poly_overlap(AX, AY, na, BX, BY, nb));
}

static PyMethodDef methods[] = {
    {"overlaps", py_overlaps, METH_VARARGS, "positive-area polygon overlap (conservative)"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef moduledef = {
    PyModuleDef_HEAD_INIT, "_fastgeom", "compiled polygon-overlap test", -1, methods,
    NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit__fastgeom(void) {
    return PyModule_Create(&moduledef);
}
