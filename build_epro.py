#!/usr/bin/env python3
"""Package a DXF (LWPOLYLINE contours) as an EasyEDA Pro ``.epro`` project.

All contours are put on the **Document** layer (layer id 13), not the board
outline layer: you open the project, pick the contour you want, then right
click -> "Convert to board outline" (and "Convert to slot" for holes). This
keeps every part of a multi-part drawing in one project instead of silently
turning the wrong loop into the board.

Usage:
    python build_epro.py combined.dxf -o project.epro
    python build_epro.py combined.dxf -o project.epro --title "My board"
"""
from __future__ import annotations

import argparse
import json
import os
import uuid
import zipfile

try:
    import ezdxf
except ImportError:  # pragma: no cover
    raise SystemExit("ezdxf is required: pip install -r requirements.txt")

DOCUMENT_LAYER = 13

# records that describe the project/editor state but not any geometry
KEEP_TYPES = {
    "DOCTYPE", "HEAD", "CANVAS", "LAYER", "LAYER_PHYS", "ACTIVE_LAYER", "NET",
    "RULE_TEMPLATE", "RULE", "PRIMITIVE", "SILK_OPTS", "PREFERENCE",
    "PANELIZE", "PANELIZE_STAMP", "PANELIZE_SIDE",
}


def poly_record(pid: str, pts) -> list:
    flat = []
    for k, (x, y) in enumerate(pts):
        if k == 0:
            flat += [x, y, "L"]
        else:
            flat += [x, y]
    return ["POLY", pid, 0, "", DOCUMENT_LAYER, 0.1, flat, 0]


def load_template(path: str):
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.endswith(".epcb")]
        if not names:
            raise SystemExit(f"no .epcb inside template: {path}")
        raw = zf.read(names[0]).decode("utf-8")

    records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    base = [r for r in records if isinstance(r, list) and r[0] in KEEP_TYPES]
    base = [r for r in base if not (r[0] == "NET" and r[1] != "")]
    base = [r for r in base if r[0] != "CANVAS"]
    base.append(["NET", "", None, None, 1, None, 0, None])
    base.append(["CANVAS", 0, 0, "mm", 1, 1, 1, 1, 0.5, 0.5, 2, 0, 5])
    return base


def build(dxf_path: str, out_path: str, template: str, title: str) -> None:
    doc = ezdxf.readfile(dxf_path)
    loops = []
    for entity in doc.modelspace():
        if entity.dxftype() == "LWPOLYLINE":
            loops.append([(round(float(x), 3), round(float(y), 3))
                          for x, y in entity.get_points("xy")])
    if not loops:
        raise SystemExit("no LWPOLYLINE found in the DXF")

    base = load_template(template)
    body = [poly_record(f"e{i + 1}", pts) for i, pts in enumerate(loops)]
    lines = [json.dumps(r, separators=(",", ":"), ensure_ascii=False) for r in base + body]
    pcb_uuid = uuid.uuid4().hex
    pcb_doc = "\n".join(lines) + "\n"

    project = {
        "devices": {}, "symbols": {}, "footprints": {}, "schematics": {},
        "pcbs": {pcb_uuid: title},
        "boards": {},
        "config": {"title": title, "cbbProject": False, "editorVersion": "2.2.48.10"},
    }

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for directory in ("SHEET", "INSTANCE", "SYMBOL", "PCB", "FOOTPRINT",
                          "POUR", "PANEL", "BLOB", "FONT"):
            zf.writestr(directory + "/", "")
        zf.writestr(f"PCB/{pcb_uuid}.epcb", pcb_doc.encode("utf-8"))
        zf.writestr("project.json", json.dumps(project, ensure_ascii=False, indent=2).encode("utf-8"))

    print(f"contours: {len(loops)}")
    print(f"wrote: {out_path} ({os.path.getsize(out_path)} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dxf", help="DXF with LWPOLYLINE contours")
    parser.add_argument("-o", "--out", default="project.epro", help="output .epro")
    parser.add_argument("--template", default=os.path.join(os.path.dirname(__file__), "template.epro"),
                        help="blank EasyEDA template (default: template.epro next to this script)")
    parser.add_argument("--title", default="EasyEDA import", help="project title shown in EasyEDA")
    args = parser.parse_args()
    build(args.dxf, args.out, args.template, args.title)


if __name__ == "__main__":
    main()
