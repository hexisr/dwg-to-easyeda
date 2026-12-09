#!/usr/bin/env python3
"""Turn ``geom.npz`` (from ``stitch_dxf.py``) into EasyEDA-ready DXF files.

The output is:

* ``combined.dxf``       all contours on named layers (BOARD / HOLES / CIRCLES)
* ``parts/Pxx_*.dxf``    one DXF per outer contour, moved to (0, 0)
* ``parts/index.json``   size / hole count / area for each part
* ``preview.png``        labelled preview of all parts

Usage:
    python build_dxf.py geom.npz -o out
    python build_dxf.py geom.npz -o out --eps 0.03 --main-area 200
"""
from __future__ import annotations

import argparse
import json
import math
import os

import numpy as np

try:
    import ezdxf
except ImportError:  # pragma: no cover
    raise SystemExit("ezdxf is required: pip install -r requirements.txt")


def rdp_open(points: np.ndarray, eps: float) -> np.ndarray:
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
        left = rdp_open(points[: idx + 1], eps)
        right = rdp_open(points[idx:], eps)
        return np.vstack([left[:-1], right])
    return np.array([p0, p1])


def simplify_closed(poly: np.ndarray, eps: float) -> np.ndarray:
    pts = poly[:-1]
    if len(pts) < 4:
        return poly
    d = np.hypot(pts[:, 0] - pts[0, 0], pts[:, 1] - pts[0, 1])
    k = int(np.argmax(d))
    if k == 0:
        return poly
    a = rdp_open(pts[: k + 1], eps)
    b = rdp_open(np.vstack([pts[k:], pts[:1]]), eps)
    out = np.vstack([a[:-1], b[:-1]])
    return np.vstack([out, out[:1]])


def area(poly: np.ndarray) -> float:
    x, y = poly[:, 0], poly[:, 1]
    return abs(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]) / 2)


def bbox(poly: np.ndarray):
    return poly[:, 0].min(), poly[:, 1].min(), poly[:, 0].max(), poly[:, 1].max()


def point_in_poly(pt, poly: np.ndarray) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def to_pts(poly: np.ndarray, dx: float = 0.0, dy: float = 0.0) -> list[tuple[float, float]]:
    out = []
    for p in poly[:-1]:
        x, y = round(float(p[0]) + dx, 4), round(float(p[1]) + dy, 4)
        if not out or abs(x - out[-1][0]) > 1e-6 or abs(y - out[-1][1]) > 1e-6:
            out.append((x, y))
    if len(out) > 2 and out[0] == out[-1]:
        out.pop()
    return out


def new_doc():
    doc = ezdxf.new("R2000", setup=True)
    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    for name, color in (("BOARD", 1), ("HOLES", 3), ("CIRCLES", 5), ("CENTER", 8)):
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    if "Defpoints" in doc.layers:
        doc.layers.remove("Defpoints")
    return doc


def load_font(size: int = 15):
    from PIL import ImageFont
    for path in (
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
    return ImageFont.load_default()


def build(geom_path: str, out_dir: str, eps: float, main_area: float) -> None:
    data = np.load(geom_path, allow_pickle=True)
    loops = [simplify_closed(np.asarray(loop, dtype=float), eps) for loop in data["loops"]]
    opens = [rdp_open(np.asarray(loop, dtype=float), eps) for loop in data["opens"]]
    loops = [loop for loop in loops if area(loop) > 1e-6]

    # drop duplicate loops that came from overlapping entities
    unique, seen = [], set()
    for loop in loops:
        x0, y0, x1, y1 = bbox(loop)
        key = (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2), round(area(loop), 1))
        if key in seen:
            continue
        seen.add(key)
        unique.append(loop)
    loops = unique

    if not loops:
        raise SystemExit("no closed loops in geom.npz")

    areas = [area(loop) for loop in loops]
    boxes = [bbox(loop) for loop in loops]
    centers = [loop.mean(axis=0) for loop in loops]

    # containment tree: parent = smallest enclosing loop
    order = sorted(range(len(loops)), key=lambda i: areas[i])
    parent = [-1] * len(loops)
    for i in order:
        best, best_area = -1, None
        for j in range(len(loops)):
            if i == j or areas[j] <= areas[i]:
                continue
            if point_in_poly(centers[i], loops[j]):
                if best_area is None or areas[j] < best_area:
                    best, best_area = j, areas[j]
        parent[i] = best

    def depth(i: int) -> int:
        d = 0
        while parent[i] != -1:
            i = parent[i]
            d += 1
        return d

    depths = [depth(i) for i in range(len(loops))]
    outers = [i for i in range(len(loops)) if depths[i] % 2 == 0]

    parts = []
    for r in outers:
        x0, y0, x1, y1 = boxes[r]
        w, h = x1 - x0, y1 - y0
        circular = abs(w - h) < 0.6 and abs(areas[r] - math.pi * w * h / 4) < 0.02 * max(areas[r], 1)
        holes = [i for i in range(len(loops)) if parent[i] == r]
        parts.append({"outer": r, "holes": holes, "area": areas[r], "bbox": boxes[r],
                      "w": w, "h": h, "circular": circular, "pts": len(loops[r])})

    parts.sort(key=lambda p: (p["circular"], -p["area"]))
    board_parts = [p for p in parts if not p["circular"]]
    circle_parts = [p for p in parts if p["circular"]]
    for k, part in enumerate(board_parts):
        part["idx"] = k + 1

    written = sum(len(p["holes"]) + 1 for p in parts)
    if written != len(loops):
        raise SystemExit(f"loop accounting mismatch: {written} != {len(loops)}")

    all_pts = np.vstack(loops)
    xmin, ymin = all_pts.min(axis=0)
    xmax, ymax = all_pts.max(axis=0)

    os.makedirs(out_dir, exist_ok=True)
    parts_dir = os.path.join(out_dir, "parts")
    os.makedirs(parts_dir, exist_ok=True)

    doc = new_doc()
    msp = doc.modelspace()
    for part in board_parts:
        msp.add_lwpolyline(to_pts(loops[part["outer"]], -xmin, -ymin),
                           close=True, dxfattribs={"layer": "BOARD"})
        for hi in part["holes"]:
            msp.add_lwpolyline(to_pts(loops[hi], -xmin, -ymin),
                               close=True, dxfattribs={"layer": "HOLES"})
    for part in circle_parts:
        msp.add_lwpolyline(to_pts(loops[part["outer"]], -xmin, -ymin),
                           close=True, dxfattribs={"layer": "CIRCLES"})
        for hi in part["holes"]:
            msp.add_lwpolyline(to_pts(loops[hi], -xmin, -ymin),
                               close=True, dxfattribs={"layer": "HOLES"})
    for open_chain in opens:
        for k in range(len(open_chain) - 1):
            msp.add_line(
                (round(float(open_chain[k][0] - xmin), 4), round(float(open_chain[k][1] - ymin), 4)),
                (round(float(open_chain[k + 1][0] - xmin), 4), round(float(open_chain[k + 1][1] - ymin), 4)),
                dxfattribs={"layer": "CENTER"},
            )

    doc.header["$EXTMIN"] = (0.0, 0.0, 0.0)
    doc.header["$EXTMAX"] = (float(xmax - xmin), float(ymax - ymin), 0.0)
    combined = os.path.join(out_dir, "combined.dxf")
    doc.saveas(combined)

    index = []
    for part in board_parts:
        x0, y0, x1, y1 = part["bbox"]
        part_doc = new_doc()
        part_msp = part_doc.modelspace()
        part_msp.add_lwpolyline(to_pts(loops[part["outer"]], -x0, -y0),
                                close=True, dxfattribs={"layer": "BOARD"})
        for hi in part["holes"]:
            part_msp.add_lwpolyline(to_pts(loops[hi], -x0, -y0),
                                    close=True, dxfattribs={"layer": "HOLES"})
        part_doc.header["$EXTMIN"] = (0.0, 0.0, 0.0)
        part_doc.header["$EXTMAX"] = (float(part["w"]), float(part["h"]), 0.0)
        name = f"P{part['idx']:02d}_{part['w']:.0f}x{part['h']:.0f}mm.dxf"
        part_doc.saveas(os.path.join(parts_dir, name))
        index.append({"file": name, "w": round(part["w"], 2), "h": round(part["h"], 2),
                      "holes": len(part["holes"]), "area_mm2": round(part["area"], 1)})

    with open(os.path.join(parts_dir, "index.json"), "w", encoding="utf-8") as fh:
        json.dump(index, fh, ensure_ascii=False, indent=1)

    # labelled preview
    from PIL import Image, ImageDraw
    scale = 2.2
    width = int((xmax - xmin) * scale) + 520
    height = int((ymax - ymin) * scale) + 120
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    font = load_font()

    def tr(p):
        return ((p[0] - xmin) * scale + 360, (ymax - p[1]) * scale + 60)

    for part in board_parts:
        draw.line([tr(q) for q in loops[part["outer"]]], fill=(0, 0, 0), width=2)
        for hi in part["holes"]:
            draw.line([tr(q) for q in loops[hi]], fill=(0, 150, 60), width=2)
        x0, y0, x1, y1 = part["bbox"]
        tx, ty = tr(((x0 + x1) / 2, (y0 + y1) / 2))
        draw.multiline_text((tx - 24, ty - 18),
                            f"P{part['idx']:02d}\n{part['w']:.0f}x{part['h']:.0f}",
                            fill=(190, 0, 0), font=font, align="center")
    for part in circle_parts:
        draw.line([tr(q) for q in loops[part["outer"]]], fill=(0, 90, 200), width=2)
    for open_chain in opens:
        draw.line([tr(q) for q in open_chain], fill=(160, 160, 160), width=1)
    img.save(os.path.join(out_dir, "preview.png"))

    print(f"loops: {len(loops)}  board parts: {len(board_parts)}  circles: {len(circle_parts)}")
    print(f"combined: {combined}")
    print(f"parts: {len(index)}  preview: {os.path.join(out_dir, 'preview.png')}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geom", help="geom.npz produced by stitch_dxf.py")
    parser.add_argument("-o", "--out", default="out", help="output directory")
    parser.add_argument("--eps", type=float, default=0.03,
                        help="polyline simplification tolerance in mm")
    parser.add_argument("--main-area", type=float, default=200.0,
                        help="outer contours larger than this (mm^2) become board parts")
    args = parser.parse_args()
    build(args.geom, args.out, args.eps, args.main_area)


if __name__ == "__main__":
    main()
