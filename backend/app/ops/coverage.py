"""Camera registry geometry (C1 camera planning & coverage, C2 nearest cameras, I1 counted area).

Viewshed: the camera's horizontal field of view is swept with rays (one per
degree). Along each ray the occluders (buildings, temple, walls, stalls,
barricades and other obstructions with a height) are intersected. An occluder
of height H at distance d0..d1 hides the ground behind it up to
``d1 * h / (h - H)`` for a camera mounted at height h (similar triangles), or
to the end of the range when H >= h. With a DSM/3D mesh the same ray test
would sample the surface; the site layers are used here (stated in the report).

The visible ground of a camera intersected with its zone is the counted area
used to turn VA head counts into persons per m2 (I1), unless the registry gives
a measured ``counted_area_m2``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import unary_union

from ..geo.site_model import SiteModel

OCCLUDER_TYPES = {"building": 9.0, "temple": 15.0, "wall": 2.5, "barricade": 1.1, "obstacle": 3.0}
RISK_GATE = "gate"


@dataclass
class Cam:
    fid: str
    camera_id: str
    name: str
    x: float
    y: float
    lon: float
    lat: float
    height_m: float
    bearing_deg: float
    fov_deg: float
    tilt_deg: float
    range_m: float
    zone_id: str | None
    status: str
    stage: str
    stream_url: str
    counted_area_m2: float | None
    props: dict


def cams_from_features(features: list[dict], model: SiteModel) -> list[Cam]:
    out = []
    for f in features:
        p = f.get("properties") or {}
        if p.get("pk_type") != "camera":
            continue
        lon, lat = f["geometry"]["coordinates"][:2]
        x, y = model.proj.lonlat_to_xy(lon, lat)

        def num(k, d):
            try:
                return float(p.get(k, d))
            except (TypeError, ValueError):
                return d

        ca = p.get("counted_area_m2")
        out.append(Cam(
            fid=str(f.get("id")), camera_id=str(p.get("camera_id") or f.get("id")), name=str(p.get("name") or f.get("id")),
            x=float(x), y=float(y), lon=lon, lat=lat, height_m=max(num("height_m", 8.0), 1.0), bearing_deg=num("bearing_deg", 0.0) % 360,
            fov_deg=min(max(num("fov_deg", 70.0), 5.0), 360.0), tilt_deg=num("tilt_deg", 30.0), range_m=min(max(num("range_m", 50.0), 5.0), 400.0),
            zone_id=p.get("zone_id") or None, status=str(p.get("status") or "online"), stage=str(p.get("stage") or "existing"),
            stream_url=str(p.get("stream_url") or ""), counted_area_m2=float(ca) if ca not in (None, "") else None, props=p))
    return out


def occluders(features: list[dict], model: SiteModel) -> list[tuple[Polygon, float]]:
    occ = []
    for f in features:
        p = f.get("properties") or {}
        t = p.get("pk_type")
        if t not in OCCLUDER_TYPES:
            continue
        try:
            h = float(p.get("height_m", OCCLUDER_TYPES[t]))
        except (TypeError, ValueError):
            h = OCCLUDER_TYPES[t]
        g = model.proj.to_local(f["geometry"])
        if g.geom_type in ("LineString", "MultiLineString"):
            g = g.buffer(max(float(p.get("thickness_m", 0.3) or 0.3), 0.2))
        if not g.is_empty and h > 0:
            occ.append((g, h))
    return occ


def _blocked_intervals(ray: LineString, x0: float, y0: float, h: float, occ, rng: float):
    out = []
    for poly, H in occ:
        if not ray.intersects(poly):
            continue
        inter = ray.intersection(poly)
        parts = getattr(inter, "geoms", [inter])
        for part in parts:
            if part.is_empty:
                continue
            ds = [math.hypot(cx - x0, cy - y0) for cx, cy in part.coords]
            d0, d1 = min(ds), max(ds)
            end = rng if H >= h - 0.05 else min(rng, d1 * h / (h - H))
            out.append((d0, end))
    out.sort()
    merged = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def viewshed(cam: Cam, occ, step_deg: float = 1.0, near_m: float | None = None) -> Polygon:
    """Visible ground of a camera (local metres)."""
    h = cam.height_m
    rng = cam.range_m
    near = near_m if near_m is not None else min(rng * 0.5, max(1.0, h * 0.25))
    n = max(2, int(math.ceil(cam.fov_deg / step_deg)))
    half = cam.fov_deg / 2.0
    da = cam.fov_deg / n
    local = [(p, H) for p, H in occ if p.distance(Point(cam.x, cam.y)) <= rng]
    quads = []
    for i in range(n):
        a_mid = math.radians(cam.bearing_deg - half + (i + 0.5) * da)
        a0 = math.radians(cam.bearing_deg - half + i * da)
        a1 = math.radians(cam.bearing_deg - half + (i + 1) * da)
        ray = LineString([(cam.x, cam.y), (cam.x + rng * math.sin(a_mid), cam.y + rng * math.cos(a_mid))])
        blocked = _blocked_intervals(ray, cam.x, cam.y, h, local, rng)
        vis, cur = [], near
        for b0, b1 in blocked:
            if b0 > cur:
                vis.append((cur, min(b0, rng)))
            cur = max(cur, b1)
        if cur < rng:
            vis.append((cur, rng))
        for d0, d1 in vis:
            if d1 - d0 < 0.3:
                continue
            quads.append(Polygon([
                (cam.x + d0 * math.sin(a0), cam.y + d0 * math.cos(a0)), (cam.x + d1 * math.sin(a0), cam.y + d1 * math.cos(a0)),
                (cam.x + d1 * math.sin(a1), cam.y + d1 * math.cos(a1)), (cam.x + d0 * math.sin(a1), cam.y + d0 * math.cos(a1))]))
    if not quads:
        return Polygon()
    return unary_union(quads).buffer(0.05).buffer(-0.05)


def frustum(cam: Cam) -> Polygon:
    """Unobstructed field-of-view wedge (for display)."""
    pts = [(cam.x, cam.y)]
    n = max(2, int(cam.fov_deg // 5))
    for i in range(n + 1):
        a = math.radians(cam.bearing_deg - cam.fov_deg / 2 + i * cam.fov_deg / n)
        pts.append((cam.x + cam.range_m * math.sin(a), cam.y + cam.range_m * math.cos(a)))
    return Polygon(pts)


def _gj(model: SiteModel, g) -> dict | None:
    if g is None or g.is_empty:
        return None
    return mapping(model.proj.to_wgs84(g))


def zone_polygons(model: SiteModel, features: list[dict]) -> dict[str, dict]:
    """Zones used by operations: areas (ghats, bathing, holding, plaza, parking, bus ...) and sectors."""
    zones = {}
    for a in model.areas.values():
        zones[a.id] = {"id": a.id, "name": a.name, "kind": a.pk_type, "polygon": a.polygon.intersection(model.walkable) if not a.polygon.is_empty else a.polygon,
                       "level": "area"}
    for f in features:
        p = f.get("properties") or {}
        if p.get("pedestrian_network") is not None and not p["pedestrian_network"] and str(f["id"]) not in zones:
            # off the pedestrian network (e.g. satellite parking reached by shuttle): still an operations zone
            zones[str(f["id"])] = {"id": str(f["id"]), "name": p.get("name") or f["id"], "kind": p.get("pk_type"),
                                   "polygon": model.proj.to_local(f["geometry"]), "level": "area"}
        elif p.get("pk_type") == "zone":
            zones[str(f["id"])] = {"id": str(f["id"]), "name": p.get("name") or f["id"], "kind": p.get("kind") or "sector",
                                   "polygon": model.proj.to_local(f["geometry"]), "level": "sector",
                                   "owner": p.get("owner_department")}
    return zones


def risk_points(model: SiteModel, features: list[dict]) -> list[dict]:
    pts = []
    for g in model.gates.values():
        pts.append({"id": g.id, "name": g.name, "kind": "gate", "x": g.point.x, "y": g.point.y})
    deg: dict[int, int] = {}
    for lk in model.links.values():
        if lk.kind == "corridor":
            deg[lk.u] = deg.get(lk.u, 0) + 1
    for n, d in deg.items():
        if d >= 6 and model.node_kind.get(n, "") == "junction":  # >= 3 two-way corridors meet: chokepoint
            p = model.nodes[n]
            pts.append({"id": f"junction_{n}", "name": f"Junction {n}", "kind": "junction", "x": p.x, "y": p.y})
    for f in features:
        p = f.get("properties") or {}
        if p.get("high_risk"):
            g = model.proj.to_local(f["geometry"]).representative_point()
            pts.append({"id": str(f["id"]), "name": p.get("name") or f["id"], "kind": "marked", "x": g.x, "y": g.y})
    return pts


def coverage_report(model: SiteModel, features: list[dict], cams: list[Cam] | None = None, include: str = "all") -> dict:
    """Per-camera visible ground, per-zone coverage %, blind spots, uncovered risk points, duplicate coverage."""
    cams = cams if cams is not None else cams_from_features(features, model)
    occ = occluders(features, model)
    zones = zone_polygons(model, features)
    vis: dict[str, Polygon] = {}
    cam_rows = []
    for c in cams:
        v = viewshed(c, occ)
        vis[c.fid] = v
        zpoly = zones.get(c.zone_id, {}).get("polygon") if c.zone_id else None
        counted = v.intersection(zpoly) if zpoly is not None else v.intersection(model.walkable)
        fr = frustum(c)
        cam_rows.append({
            "fid": c.fid, "camera_id": c.camera_id, "name": c.name, "lon": c.lon, "lat": c.lat, "zone_id": c.zone_id,
            "status": c.status, "stage": c.stage, "height_m": c.height_m, "bearing_deg": c.bearing_deg, "fov_deg": c.fov_deg,
            "tilt_deg": c.tilt_deg, "range_m": c.range_m, "stream_url": c.stream_url,
            "visible_m2": round(v.area, 1), "occluded_pct": round(100 * (1 - v.area / fr.area), 1) if fr.area else 0.0,
            "counted_area_m2": round(c.counted_area_m2 if c.counted_area_m2 else counted.area, 1),
            "counted_area_source": "registry" if c.counted_area_m2 else "computed (viewshed x zone)",
            "visible": _gj(model, v), "frustum": _gj(model, fr), "counted": _gj(model, counted),
        })

    def active(c: Cam) -> bool:
        if include == "existing":
            return c.stage == "existing" and c.status == "online"
        return True

    covered = unary_union([vis[c.fid] for c in cams if active(c) and not vis[c.fid].is_empty]) if cams else Polygon()
    zone_rows = []
    for z in zones.values():
        zp = z["polygon"]
        if zp.is_empty or zp.area < 1:
            continue
        cov = zp.intersection(covered) if not covered.is_empty else Polygon()
        gap = zp.difference(covered) if not covered.is_empty else zp
        blind = [g for g in getattr(gap, "geoms", [gap]) if not g.is_empty and g.area >= 25]
        zone_rows.append({"zone_id": z["id"], "name": z["name"], "kind": z["kind"], "level": z["level"], "area_m2": round(zp.area, 1),
                          "covered_m2": round(cov.area, 1), "covered_pct": round(100 * cov.area / zp.area, 1),
                          "blind_spots": len(blind), "blind_m2": round(sum(b.area for b in blind), 1),
                          "cameras": [c.camera_id for c in cams if c.zone_id == z["id"]]})
    blind_all = []
    for z in zones.values():
        if z["level"] != "area":
            continue
        zp = z["polygon"]
        gap = zp.difference(covered) if not covered.is_empty else zp
        for g in getattr(gap, "geoms", [gap]):
            if not g.is_empty and g.area >= 25:
                blind_all.append({"zone_id": z["id"], "area_m2": round(g.area, 1), "geometry": _gj(model, g)})
    risks = []
    for rp in risk_points(model, features):
        pt = Point(rp["x"], rp["y"])
        seen = [c.camera_id for c in cams if active(c) and vis[c.fid].buffer(2.0).contains(pt)]
        lon, lat = model.proj.xy_to_lonlat(rp["x"], rp["y"])
        risks.append({**{k: v for k, v in rp.items() if k not in ("x", "y")}, "lon": float(lon), "lat": float(lat), "covered_by": seen,
                      "covered": bool(seen)})
    dup = []
    act = [c for c in cams if active(c)]
    for i, a in enumerate(act):
        for b in act[i + 1:]:
            va, vb = vis[a.fid], vis[b.fid]
            if va.is_empty or vb.is_empty:
                continue
            ov = va.intersection(vb).area
            m = min(va.area, vb.area)
            if m > 0 and ov / m >= 0.6:
                dup.append({"a": a.camera_id, "b": b.camera_id, "overlap_pct": round(100 * ov / m, 1)})
    walk_area = sum(r["area_m2"] for r in zone_rows if r["level"] == "area")
    walk_cov = sum(r["covered_m2"] for r in zone_rows if r["level"] == "area")
    return {
        "cameras": cam_rows, "zones": zone_rows, "blind_spots": blind_all, "risk_points": risks, "duplicates": dup,
        "summary": {"cameras": len(cams), "existing": sum(c.stage == "existing" for c in cams), "proposed": sum(c.stage == "proposed" for c in cams),
                    "offline": sum(c.status != "online" for c in cams), "area_covered_pct": round(100 * walk_cov / walk_area, 1) if walk_area else 0.0,
                    "risk_points_uncovered": sum(not r["covered"] for r in risks), "include": include},
        "method": ("Ray-cast viewshed, 1 deg rays, occluders = buildings/temple/walls/stalls/barricades with height; "
                   "ground assumed flat (DSM / 3D mesh ray test when the drone surface is loaded). Coverage counts "
                   + ("existing online cameras only." if include == "existing" else "all cameras (existing + proposed).")),
    }


def nearest_cameras(model: SiteModel, features: list[dict], lon: float, lat: float, limit: int = 4) -> list[dict]:
    x, y = model.proj.lonlat_to_xy(lon, lat)
    pt = Point(x, y)
    cams = cams_from_features(features, model)
    occ = occluders(features, model)
    rows = []
    for c in cams:
        d = math.hypot(c.x - x, c.y - y)
        if d > c.range_m * 1.2:
            continue
        covers = viewshed(c, occ).buffer(1.0).contains(pt)
        rows.append({"camera_id": c.camera_id, "fid": c.fid, "name": c.name, "distance_m": round(d, 1), "covers_point": covers,
                     "status": c.status, "stage": c.stage, "zone_id": c.zone_id})
    rows.sort(key=lambda r: (not r["covers_point"], r["status"] != "online", r["distance_m"]))
    return [r for r in rows if r["stage"] == "existing"][:limit]
