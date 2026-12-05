"""Generate a low-poly animated walking person (glTF 2.0 binary, CC0) for the 3D view.

Output: frontend/public/models/pilgrim.glb

* 1.65 m tall; torso, head, two arms and two legs (boxes), +Y up, faces +Z (glTF forward).
* one animation "walk": 1 s loop, legs and arms swing about the hip / shoulder X axis.
* white material: the viewer tints each figure by local crowd density.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "models" / "pilgrim.glb"


def box(sx, sy, sz, cy=0.0):
    """Box centred at (0, cy, 0) with half-sizes sx, sy, sz: positions, normals, indices."""
    faces = [
        ((1, 0, 0), [(1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, 1)]),
        ((-1, 0, 0), [(-1, -1, 1), (-1, 1, 1), (-1, 1, -1), (-1, -1, -1)]),
        ((0, 1, 0), [(-1, 1, -1), (-1, 1, 1), (1, 1, 1), (1, 1, -1)]),
        ((0, -1, 0), [(-1, -1, 1), (-1, -1, -1), (1, -1, -1), (1, -1, 1)]),
        ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
        ((0, 0, -1), [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, 1, -1)]),
    ]
    pos, nor, idx = [], [], []
    for n, quad in faces:
        b = len(pos)
        for x, y, z in quad:
            pos.append((x * sx, y * sy + cy, z * sz))
            nor.append(n)
        idx += [b, b + 1, b + 2, b, b + 2, b + 3]
    return np.array(pos, "f4"), np.array(nor, "f4"), np.array(idx, "u2")


def quat_x(deg):
    a = math.radians(deg) / 2
    return (math.sin(a), 0.0, 0.0, math.cos(a))


def main():
    parts = {  # name: (mesh box args, node translation)  - limbs hang from their pivot
        "torso": ((0.19, 0.28, 0.11, 0.0), (0, 1.13, 0)),
        "head": ((0.10, 0.12, 0.11, 0.0), (0, 1.55, 0)),
        "arm_l": ((0.05, 0.30, 0.05, -0.30), (-0.25, 1.40, 0)),
        "arm_r": ((0.05, 0.30, 0.05, -0.30), (0.25, 1.40, 0)),
        "leg_l": ((0.08, 0.43, 0.08, -0.43), (-0.10, 0.86, 0)),
        "leg_r": ((0.08, 0.43, 0.08, -0.43), (0.10, 0.86, 0)),
    }
    blob = bytearray()
    views, accessors, meshes, nodes = [], [], [], []

    def add_view(data: bytes, target=None):
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        blob.extend(data)
        v = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    def add_acc(arr: np.ndarray, ctype, typ, target=None, minmax=False):
        vi = add_view(arr.tobytes(), target)
        a = {"bufferView": vi, "componentType": ctype, "count": int(arr.shape[0]), "type": typ}
        if minmax:
            a["min"] = arr.min(0).tolist() if arr.ndim > 1 else [float(arr.min())]
            a["max"] = arr.max(0).tolist() if arr.ndim > 1 else [float(arr.max())]
        accessors.append(a)
        return len(accessors) - 1

    node_index = {}
    for name, ((sx, sy, sz, cy), tr) in parts.items():
        p, n, i = box(sx, sy, sz, cy)
        pa = add_acc(p, 5126, "VEC3", 34962, minmax=True)
        na = add_acc(n, 5126, "VEC3", 34962)
        ia = add_acc(i, 5123, "SCALAR", 34963)
        meshes.append({"name": name, "primitives": [{"attributes": {"POSITION": pa, "NORMAL": na}, "indices": ia,
                                                       "material": 1 if name == "head" else 0}]})
        nodes.append({"name": name, "mesh": len(meshes) - 1, "translation": list(tr)})
        node_index[name] = len(nodes) - 1
    nodes.append({"name": "pilgrim", "children": list(node_index.values())})
    root = len(nodes) - 1

    # walk cycle: 1 s, 5 keys
    times = np.array([0.0, 0.25, 0.5, 0.75, 1.0], "f4")
    t_acc = add_acc(times, 5126, "SCALAR", minmax=True)
    swing = {"leg_l": [25, 0, -25, 0, 25], "leg_r": [-25, 0, 25, 0, -25],
             "arm_l": [-20, 0, 20, 0, -20], "arm_r": [20, 0, -20, 0, 20]}
    samplers, channels = [], []
    for name, degs in swing.items():
        q = np.array([quat_x(d) for d in degs], "f4")
        o_acc = add_acc(q, 5126, "VEC4")
        samplers.append({"input": t_acc, "output": o_acc, "interpolation": "LINEAR"})
        channels.append({"sampler": len(samplers) - 1, "target": {"node": node_index[name], "path": "rotation"}})

    gltf = {
        "asset": {"version": "2.0", "generator": "pushkaralu make_person_glb.py", "copyright": "CC0-1.0"},
        "scene": 0,
        "scenes": [{"nodes": [root]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [
            {"name": "clothing", "pbrMetallicRoughness": {"baseColorFactor": [0.95, 0.95, 0.95, 1], "metallicFactor": 0, "roughnessFactor": 0.9}},
            {"name": "skin", "pbrMetallicRoughness": {"baseColorFactor": [0.55, 0.38, 0.26, 1], "metallicFactor": 0, "roughnessFactor": 0.8}},
        ],
        "animations": [{"name": "walk", "samplers": samplers, "channels": channels}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    while len(blob) % 4:
        blob.append(0)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out = struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<I4s", len(js), b"JSON") + js + struct.pack("<I4s", len(blob), b"BIN\x00") + bytes(blob)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(out)
    print(f"wrote {OUT} ({len(out)} bytes)")


if __name__ == "__main__":
    main()
