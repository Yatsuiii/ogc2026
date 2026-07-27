"""Custom polygon positive-area-overlap test -- candidate fast path to replace shapely's
`a.intersection(b); not empty and area>0` in the feasibility checks.

Returns True iff polygons A and B overlap with POSITIVE area (boundary-only touching -> False,
matching shapely's area>0 semantics). Pure Python/float; the go/no-go question (dev/overlap_check.py)
is whether this matches shapely byte-identically on real pairs AND is faster than C-shapely per call.
If it disagrees on float-edge cases, the integration would fall back to shapely on ambiguous pairs.

A, B are lists of [x, y] vertices of a simple polygon (the block-layer footprint).
"""
from __future__ import annotations


def _bbox(verts):
    xs = [p[0] for p in verts]
    ys = [p[1] for p in verts]
    return min(xs), min(ys), max(xs), max(ys)


def _ccw(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _seg_cross(p1, p2, p3, p4):
    """Do segments p1p2 and p3p4 PROPERLY cross (interiors intersect)? Collinear/endpoint touching
    counts as False -- that contributes zero area, matching shapely's area>0 test."""
    d1 = _ccw(p3[0], p3[1], p4[0], p4[1], p1[0], p1[1])
    d2 = _ccw(p3[0], p3[1], p4[0], p4[1], p2[0], p2[1])
    d3 = _ccw(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1])
    d4 = _ccw(p1[0], p1[1], p2[0], p2[1], p4[0], p4[1])
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def _pt_inside(px, py, poly):
    """Strictly-inside test via ray casting (points exactly on the boundary are not counted)."""
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > py) != (y2 > py):
            xint = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < xint:
                inside = not inside
    return inside


def _any_edge_cross(A, B):
    nA, nB = len(A), len(B)
    for i in range(nA):
        a1, a2 = A[i], A[(i + 1) % nA]
        for j in range(nB):
            if _seg_cross(a1, a2, B[j], B[(j + 1) % nB]):
                return True
    return False


def overlaps(A, B):
    ax0, ay0, ax1, ay1 = _bbox(A)
    bx0, by0, bx1, by1 = _bbox(B)
    if ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0:
        return False
    if _any_edge_cross(A, B):
        return True
    # no crossing edges => either disjoint or one contains the other; test a vertex of each
    if any(_pt_inside(p[0], p[1], B) for p in A):
        return True
    return any(_pt_inside(p[0], p[1], A) for p in B)
