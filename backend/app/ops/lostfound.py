"""I2 Lost person & unattended object.

The VA partner does face search and object detection; the twin only places and
correlates the results (spec I2). In this PoC there is no VA engine, so the
search is SIMULATED: when a case is opened, a hidden walk of the person over the
pedestrian network starts at the last-seen point; every camera whose visible
ground contains the person produces a match (confidence 0.75-0.95) every few
minutes, plus occasional low-confidence decoys from other cameras. A real
engine posts the same match records to ``POST /api/ingest/{site}/va`` with
``event_type=face_match`` and the case id. Photos are deleted when a case is
closed.
"""
from __future__ import annotations

import math

import networkx as nx
import numpy as np
from shapely.geometry import Point


class Walker:
    def __init__(self, g: nx.DiGraph, start: int, rng: np.random.Generator, speed: float = 0.7):
        self.g, self.node, self.rng, self.speed = g, start, rng, speed
        self.path: list[int] = [start]
        self.along = 0.0
        p = g.nodes[start]
        self.x, self.y = p["x"], p["y"]
        self.stopped = False

    def step(self, dt: float) -> None:
        if self.stopped:
            return
        move = self.speed * dt
        while move > 0:
            if len(self.path) < 2:
                nb = list(self.g.successors(self.node))
                if not nb:
                    return
                self.path = [self.node, nb[int(self.rng.integers(len(nb)))]]
                self.along = 0.0
            a, b = self.path[0], self.path[1]
            L = self.g[a][b]["length"] or 1.0
            if self.along + move >= L:
                move -= L - self.along
                self.node = b
                self.path = [b]
                self.along = 0.0
            else:
                self.along += move
                move = 0
        if len(self.path) >= 2:
            a, b = self.path[0], self.path[1]
            f = self.along / (self.g[a][b]["length"] or 1.0)
            pa, pb = self.g.nodes[a], self.g.nodes[b]
            self.x, self.y = pa["x"] + (pb["x"] - pa["x"]) * f, pa["y"] + (pb["y"] - pa["y"]) * f
        else:
            p = self.g.nodes[self.node]
            self.x, self.y = p["x"], p["y"]


class LostFound:
    def __init__(self, model, seed: int = 21):
        self.model = model
        self.g = model.graph(allow_emergency=True)
        self.rng = np.random.default_rng(seed)
        self.walkers: dict[str, Walker] = {}
        self.next_match: dict[str, float] = {}

    def start(self, case: dict, t: float) -> None:
        ls = case.get("last_seen") or {}
        if ls.get("lon") is None or not self.g.number_of_nodes():
            return
        x, y = self.model.proj.lonlat_to_xy(ls["lon"], ls["lat"])
        n = min(self.g.nodes, key=lambda k: (self.g.nodes[k]["x"] - x) ** 2 + (self.g.nodes[k]["y"] - y) ** 2)
        self.walkers[case["id"]] = Walker(self.g, n, self.rng)
        self.next_match[case["id"]] = t + float(self.rng.uniform(60, 180))

    def stop(self, case_id: str) -> None:
        self.walkers.pop(case_id, None)
        self.next_match.pop(case_id, None)

    def position(self, case_id: str):
        w = self.walkers.get(case_id)
        if not w:
            return None
        lon, lat = self.model.proj.xy_to_lonlat(w.x, w.y)
        return float(lon), float(lat), w.x, w.y

    def step(self, t: float, dt: float, cams: list, visible: dict, cases: dict) -> list[tuple[str, dict]]:
        """Advance the hidden walks; return new (case_id, match) records."""
        out = []
        for cid, w in list(self.walkers.items()):
            case = cases.get(cid)
            if not case or case["status"] in ("found", "closed"):
                self.stop(cid)
                continue
            w.step(dt)
            if t < self.next_match.get(cid, 0):
                continue
            self.next_match[cid] = t + float(self.rng.uniform(120, 300))
            pt = Point(w.x, w.y)
            seen = [c for c in cams if c.stage == "existing" and c.status == "online" and c.fid in visible and visible[c.fid].buffer(3).contains(pt)]
            if seen:
                c = min(seen, key=lambda c: math.hypot(c.x - w.x, c.y - w.y))
                lon, lat = self.model.proj.xy_to_lonlat(w.x, w.y)
                out.append((cid, {"t": t, "camera_id": c.camera_id, "confidence": round(float(self.rng.uniform(0.76, 0.95)), 2),
                                  "lon": float(lon), "lat": float(lat), "true": True}))
            if self.rng.random() < 0.35 and cams:
                c = cams[int(self.rng.integers(len(cams)))]
                if c.stage == "existing" and c.status == "online":
                    lon, lat = c.lon, c.lat
                    out.append((cid, {"t": t, "camera_id": c.camera_id, "confidence": round(float(self.rng.uniform(0.42, 0.66)), 2),
                                      "lon": float(lon), "lat": float(lat), "true": False}))
        return out
