#!/usr/bin/env python3
"""Flatten a DXF made of SPLINE / ELLIPSE entities, stitch endpoints into
closed loops, and save the result as a ``geom.npz`` for ``build_dxf.py``.

This is useful when a CAD drawing (often converted from DWG with LibreDWG)
contains only splines and ellipses: EasyEDA and most PCB tools cannot import
those directly, and simply converting them to polylines leaves you with
thousands of disconnected segments.

Usage:
    python stitch_dxf.py drawing.dxf -o geom.npz
    python stitch_dxf.py drawing.dxf -o geom.npz --tol 0.02
"""
from __future__ import annotations

import argparse
import math
import os

import numpy as np


def read_pairs(path: str) -> list[tuple[int, str]]:
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    out: list[tuple[int, str]] = []
    i = 0
    while i + 1 < len(lines):
        try:
            code = int(lines[i].strip())
        except ValueError:
            i += 1
            continue
        out.append((code, lines[i + 1].rstrip()))
        i += 2
    return out


def num(value: str) -> float:
    try:
        return float(value)
    except ValueError:
        return 0.0


def read_entities(path: str) -> list[dict]:
    pairs = read_pairs(path)
    start = 0
    for idx, (code, value) in enumerate(pairs):
        if code == 2 and value.strip() == "ENTITIES":
            start = idx + 1
            break

    entities: list[dict] = []
    current = None
    for code, value in pairs[start:]:
        if code == 0:
            if current:
                entities.append(current)
            if value.strip() == "ENDSEC":
                current = None
                break
            current = {"type": value.strip(), "data": []}
        elif current is not None:
            current["data"].append((code, value))
    if current:
        entities.append(current)
    return entities


def bspline_eval(knots, ctrl, degree, weights, us):
    """Evaluate a NURBS curve at the parameter values in ``us``."""
    n = len(ctrl) - 1
    k = degree
    points = []
    for u in us:
        u = min(max(u, knots[k]), knots[n + 1])
        span = k
        for s in range(k, n + 1):
            if knots[s] <= u < knots[s + 1]:
                span = s
                break
        else:
            span = n

        d = [ctrl[j + span - k].copy() * weights[j + span - k] for j in range(k + 1)]
        w = [weights[j + span - k] for j in range(k + 1)]
        for r in range(1, k + 1):
            for j in range(k, r - 1, -1):
                i0 = j + span - k
                denom = knots[i0 + k + 1 - r] - knots[i0]
                alpha = 0.0 if denom == 0 else (u - knots[i0]) / denom
                w[j] = (1 - alpha) * w[j - 1] + alpha * w[j]
                d[j] = (1 - alpha) * d[j - 1] + alpha * d[j]
        points.append(d[k] / w[k])
    return np.array(points)


def flatten_spline(data) -> tuple[np.ndarray, bool]:
    ctrl, knots, weights = [], [], []
    degree = 3
    closed = False
    for code, value in data:
        if code == 10:
            ctrl.append([num(value), 0.0])
        elif code == 20:
            if ctrl:
                ctrl[-1][1] = num(value)
        elif code == 40:
            knots.append(num(value))
        elif code == 41:
            weights.append(num(value))
        elif code == 71:
            degree = int(num(value))
        elif code == 70:
            closed = bool(int(num(value)) & 1)

    if len(ctrl) < 2:
        return np.array([]), closed
    control = np.array(ctrl, dtype=float)
    if len(knots) != len(control) + degree + 1:
        return control, closed
    if not weights:
        weights = [1.0] * len(control)

    t0, t1 = knots[degree], knots[len(knots) - degree - 1]
    count = max(200, 30 * (len(control) - degree))
    us = np.linspace(t0, t1, count)
    return bspline_eval(knots, control, degree, weights, us), closed


def flatten_ellipse(data) -> tuple[np.ndarray, bool]:
    cx = cy = 0.0
    mx = my = 0.0
    ratio = 1.0
    start = 0.0
    end = 2 * math.pi
    for code, value in data:
        if code == 10:
            cx = num(value)
        elif code == 20:
            cy = num(value)
        elif code == 11:
            mx = num(value)
        elif code == 21:
            my = num(value)
        elif code == 40:
            ratio = num(value)
        elif code == 41:
            start = num(value)
        elif code == 42:
            end = num(value)

    a = math.hypot(mx, my)
    if a == 0:
        return np.array([]), False
    angle = math.atan2(my, mx)
    b = a * ratio
    ts = np.linspace(start, end, 240)
    x = cx + a * np.cos(ts) * np.cos(angle) - b * np.sin(ts) * np.sin(angle)
    y = cy + a * np.cos(ts) * np.sin(angle) + b * np.sin(ts) * np.cos(angle)
    return np.column_stack([x, y]), abs((end - start) - 2 * math.pi) < 1e-6


def rdp(points: np.ndarray, eps: float) -> np.ndarray:
    """Ramer-Douglas-Peucker simplification (kept for callers that want it)."""
    if len(points) < 3:
        return points
    p0, p1 = points[0], points[-1]
    d = p1 - p0
    n = math.hypot(d[0], d[1])
    if n == 0:
        dists = np.hypot(points[:, 0] - p0[0], points[:, 1] - p0[1])
    else:
        dists = np.abs(d[0] * (points[:, 1] - p0[1]) - d[1] * (points[:, 0] - p0[0])) / n
    idx = int(np.argmax(dists))
    if dists[idx] > eps:
        left = rdp(points[: idx + 1], eps)
        right = rdp(points[idx:], eps)
        return np.vstack([left[:-1], right])
    return np.array([p0, p1])


def stitch(curves: list[dict], tol: float) -> tuple[list[np.ndarray], list[np.ndarray]]:
    """Cluster endpoints within ``tol`` and walk the resulting graph."""
    cell: dict[tuple[int, int], list[int]] = {}
    clusters: list[np.ndarray] = []

    def key(p):
        return (int(math.floor(p[0] / tol)), int(math.floor(p[1] / tol)))

    def add_point(p) -> int:
        cx, cy = key(p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for cid in cell.get((cx + dx, cy + dy), []):
                    if np.hypot(*(clusters[cid] - p)) <= tol:
                        return cid
        cid = len(clusters)
        clusters.append(p)
        cell.setdefault((cx, cy), []).append(cid)
        return cid

    for curve in curves:
        curve["a"] = add_point(curve["pts"][0])
        curve["b"] = add_point(curve["pts"][-1])

    adj: dict[int, list[int]] = {}
    for i, curve in enumerate(curves):
        adj.setdefault(curve["a"], []).append(i)
        adj.setdefault(curve["b"], []).append(i)

    used = [False] * len(curves)
    loops: list[np.ndarray] = []
    open_chains: list[np.ndarray] = []

    for i in range(len(curves)):
        if used[i]:
            continue
        used[i] = True
        start_node = curves[i]["a"]
        node = curves[i]["b"]
        chain = [i]
        closed = False

        while True:
            if node == start_node:
                closed = True
                break
            nxt = None
            for j in adj.get(node, []):
                if not used[j]:
                    nxt = j
                    break
            if nxt is None:
                break
            used[nxt] = True
            chain.append(nxt)
            nc = curves[nxt]
            node = nc["b"] if nc["a"] == node else nc["a"]

        pieces = []
        last_pt = None
        for k, idx in enumerate(chain):
            curve = curves[idx]
            if k == 0:
                seg = curve["pts"] if curve["a"] == start_node else curve["pts"][::-1]
            else:
                d0 = math.hypot(*(curve["pts"][0] - last_pt))
                d1 = math.hypot(*(curve["pts"][-1] - last_pt))
                seg = curve["pts"] if d0 <= d1 else curve["pts"][::-1]
            pieces.append(seg if k == 0 else seg[1:])
            last_pt = seg[-1]

        poly = np.vstack(pieces)
        if closed:
            poly = np.vstack([poly, poly[0]])
            loops.append(poly)
        else:
            open_chains.append(poly)

    return loops, open_chains


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dxf", help="input DXF (SPLINE / ELLIPSE entities)")
    parser.add_argument("-o", "--out", default="geom.npz", help="output npz")
    parser.add_argument("--tol", type=float, default=0.02,
                        help="endpoint clustering tolerance in drawing units")
    args = parser.parse_args()

    entities = read_entities(args.dxf)
    curves = []
    for entity in entities:
        if entity["type"] == "SPLINE":
            pts, closed = flatten_spline(entity["data"])
        elif entity["type"] == "ELLIPSE":
            pts, closed = flatten_ellipse(entity["data"])
        else:
            continue
        if len(pts) < 2:
            continue
        if closed:
            pts = np.vstack([pts, pts[0]])
        curves.append({"pts": pts})

    if not curves:
        raise SystemExit("no SPLINE / ELLIPSE entities found")

    loops, open_chains = stitch(curves, args.tol)
    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    np.savez(args.out, loops=np.array(loops, dtype=object),
             opens=np.array(open_chains, dtype=object))
    print(f"curves: {len(curves)}")
    print(f"closed loops: {len(loops)}")
    print(f"open chains: {len(open_chains)}")
    print(f"saved: {args.out}")


if __name__ == "__main__":
    main()
