#!/usr/bin/env python3
"""Render RS-274X Gerber layers to PNG previews (no EasyEDA / KiCad needed).

Point it at a directory containing the usual EasyEDA / JLCPCB export names:

    Gerber_BoardOutlineLayer.GKO
    Gerber_TopLayer.GTL
    Gerber_TopSilkscreenLayer.GTO
    Gerber_BottomLayer.GBL
    Gerber_BottomSilkscreenLayer.GBO

Usage:
    python gerber_preview.py gerbers/ -o preview/
    python gerber_preview.py gerbers/ -o preview/ --scale 20
"""
from __future__ import annotations

import argparse
import math
import os
import re

from PIL import Image, ImageDraw


def parse(path: str):
    """Parse a Gerber file into regions, strokes, flashes and apertures."""
    text = open(path, encoding="utf-8", errors="replace").read()
    text = re.sub(r"\r", "", text)
    commands = [c.strip() for c in text.split("*")]

    apertures = {}
    current_ap = None
    x = y = 0.0
    interpolation = 1
    in_region = False
    region_points: list[tuple[float, float]] = []
    regions: list[list[tuple[float, float]]] = []
    strokes = []   # (x0, y0, x1, y1, aperture)
    flashes = []   # (x, y, aperture)
    div = 1e5

    for command in commands:
        if not command:
            continue
        if command.startswith("%FS"):
            m = re.search(r"FSLAX(\d)(\d)Y(\d)(\d)", command)
            if m:
                div = 10 ** int(m.group(2))
            continue
        if command.startswith("%MO"):
            continue
        if command.startswith("%AD"):
            m = re.match(r"%ADD(\d+)([A-Z]),?([\dX.\-]*)", command)
            if m:
                dcode = int(m.group(1))
                shape = m.group(2)
                params = [float(v) for v in m.group(3).split("X") if v]
                apertures[dcode] = (shape, params)
            continue
        if command.startswith("%AM") or command.startswith("%LP"):
            continue
        if command.startswith("G04") or command in ("M02", "M30", "G75", "G74", "G90", "G71", "G70"):
            continue
        if command == "G36":
            in_region = True
            region_points = []
            continue
        if command == "G37":
            if len(region_points) >= 3:
                regions.append(region_points)
            in_region = False
            region_points = []
            continue

        m = re.search(r"(?:G0([123]))?", command)
        g = m.group(1) if m and m.group(1) else None
        mx = re.search(r"X(-?\d+)", command)
        my = re.search(r"Y(-?\d+)", command)
        mi = re.search(r"I(-?\d+)", command)
        mj = re.search(r"J(-?\d+)", command)
        md = re.search(r"D0([123])", command)

        if g:
            interpolation = int(g)
        nx = int(mx.group(1)) / div if mx else x
        ny = int(my.group(1)) / div if my else y

        if md:
            d = int(md.group(1))
            if d == 2:  # move
                if in_region:
                    if len(region_points) >= 3:
                        regions.append(region_points)
                    region_points = [(nx, ny)]
                x, y = nx, ny
            elif d == 1:  # draw
                if interpolation in (2, 3) and (mi or mj):
                    cx = x + (int(mi.group(1)) / div if mi else 0)
                    cy = y + (int(mj.group(1)) / div if mj else 0)
                    r = math.hypot(x - cx, y - cy)
                    a0 = math.atan2(y - cy, x - cx)
                    a1 = math.atan2(ny - cy, nx - cx)
                    if interpolation == 2:
                        while a1 > a0:
                            a1 -= 2 * math.pi
                    else:
                        while a1 < a0:
                            a1 += 2 * math.pi
                    steps = max(6, int(abs(a1 - a0) * 24))
                    pts = [(cx + r * math.cos(a0 + (a1 - a0) * i / steps),
                            cy + r * math.sin(a0 + (a1 - a0) * i / steps))
                           for i in range(steps + 1)]
                    for i in range(len(pts) - 1):
                        strokes.append((pts[i][0], pts[i][1],
                                        pts[i + 1][0], pts[i + 1][1], current_ap))
                    if in_region:
                        region_points.extend(pts[1:])
                else:
                    strokes.append((x, y, nx, ny, current_ap))
                    if in_region:
                        region_points.append((nx, ny))
                x, y = nx, ny
            else:  # flash
                flashes.append((nx, ny, current_ap))
                x, y = nx, ny
        else:
            x, y = nx, ny

        m = re.search(r"D(\d+)$", command)
        if m and not md:
            dcode = int(m.group(1))
            if dcode >= 10:
                current_ap = apertures.get(dcode)

    return regions, strokes, flashes, apertures


def aperture_width(ap) -> float:
    if not ap:
        return 0.1
    shape, params = ap
    if shape == "C" and params:
        return params[0]
    if shape == "R" and len(params) >= 2:
        return min(params)
    return 0.1


def outline_polys(path: str):
    return parse(path)[0]


def bounds(path: str):
    regions, strokes, flashes, _ = parse(path)
    xs, ys = [], []
    for pts in regions:
        for x, y in pts:
            xs.append(x)
            ys.append(y)
    for x0, y0, x1, y1, _ in strokes:
        xs += [x0, x1]
        ys += [y0, y1]
    for x, y, _ in flashes:
        xs.append(x)
        ys.append(y)
    if not xs:
        return 0.0, 0.0, 0.0, 0.0
    return min(xs), min(ys), max(xs), max(ys)


def render(layers, outline, out_png, x0, y0, w_mm, h_mm, scale):
    width = int(w_mm * scale) + 4
    height = int(h_mm * scale) + 4
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img, "RGBA")

    def tp(x, y):
        return ((x - x0) * scale + 2, height - ((y - y0) * scale) - 2)

    for color, regions, strokes, flashes, apertures in layers:
        for pts in regions:
            if len(pts) > 2:
                draw.polygon([tp(px, py) for px, py in pts], fill=color)
        for a, b, c, d, ap in strokes:
            draw.line([tp(a, b), tp(c, d)], fill=color,
                      width=max(1, int(aperture_width(ap) * scale)))
        for x, y, ap in flashes:
            if ap and ap[0] == "R" and len(ap[1]) >= 2:
                ww, hh = ap[1][0] * scale, ap[1][1] * scale
                cx, cy = tp(x, y)
                draw.rectangle([cx - ww / 2, cy - hh / 2, cx + ww / 2, cy + hh / 2], fill=color)
            else:
                r = max(1, aperture_width(ap) * scale / 2)
                cx, cy = tp(x, y)
                draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color)

    if outline:
        for pts in outline:
            draw.line([tp(px, py) for px, py in pts], fill=(0, 160, 0, 255), width=2)

    img.save(out_png)
    print(f"saved {out_png} ({img.size[0]}x{img.size[1]})")


def find_first(directory: str, suffix: str):
    for name in os.listdir(directory):
        if name.upper().endswith(suffix):
            return os.path.join(directory, name)
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="directory containing Gerber files")
    parser.add_argument("-o", "--out", default="preview", help="output directory")
    parser.add_argument("--scale", type=int, default=12, help="pixels per mm")
    parser.add_argument("--info", action="store_true", help="print layer bounds and exit")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    gko = find_first(args.directory, ".GKO")
    top_files = [find_first(args.directory, ".GTL"), find_first(args.directory, ".GTO")]
    bottom_files = [find_first(args.directory, ".GBL"), find_first(args.directory, ".GBO")]

    if args.info:
        for path in [gko] + top_files + bottom_files:
            if path:
                print(os.path.basename(path), bounds(path))
        return

    if not gko:
        raise SystemExit("no .GKO board outline found")

    x0, y0, x1, y1 = bounds(gko)
    w, h = x1 - x0, y1 - y0
    print(f"board: {w:.3f} x {h:.3f} mm")
    outline = outline_polys(gko)

    top_layers = []
    if top_files[0]:
        top_layers.append(((200, 60, 60, 210), *parse(top_files[0])[:4]))
    if top_files[1]:
        top_layers.append(((0, 0, 0, 235), *parse(top_files[1])[:4]))
    if top_layers:
        render(top_layers, outline, os.path.join(args.out, "preview_top.png"),
               x0, y0, w, h, args.scale)

    bottom_layers = []
    if bottom_files[0]:
        bottom_layers.append(((60, 90, 200, 210), *parse(bottom_files[0])[:4]))
    if bottom_files[1]:
        bottom_layers.append(((90, 90, 90, 235), *parse(bottom_files[1])[:4]))
    if bottom_layers:
        render(bottom_layers, outline, os.path.join(args.out, "preview_bottom.png"),
               x0, y0, w, h, args.scale)


if __name__ == "__main__":
    main()
