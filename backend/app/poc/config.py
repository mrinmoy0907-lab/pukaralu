"""Corridor configuration: SIM file + issued overrides + what-if inputs; Assumption Register helpers."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

from ..config import get_settings


class PocError(ValueError):
    pass


def folder_for(site) -> Path:
    src = (site.assets or {}).get("source_folder")
    if not src:
        raise PocError("this site has no POC corridor (it was not loaded from a data folder)")
    return get_settings().sites_dir / src


def _merge(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and "value" not in v:
            out[k] = _merge(out[k], v)
        elif isinstance(out.get(k), dict) and "value" in out[k] and not (isinstance(v, dict) and "value" in v):
            out[k] = {**out[k], "value": v, "source": "issued / override"}
        else:
            out[k] = copy.deepcopy(v)
    return out


def load(site) -> dict:
    d = folder_for(site) / "poc"
    f = d / "corridor_sim.json"
    if not f.exists():
        raise PocError(f"no POC corridor for this site ({f.relative_to(get_settings().sites_dir.parent)} is missing)")
    cfg = json.loads(f.read_text())
    priv = d / "private"
    overrides = []
    if priv.is_dir() and os.environ.get("PK_POC_PRIVATE", "1") != "0":  # PK_POC_PRIVATE=0: SIM only (tests, public demos)
        for p in sorted(priv.glob("*.json")):
            cfg = _merge(cfg, json.loads(p.read_text()))
            overrides.append(p.name)
    cfg["_overrides"] = overrides
    return cfg


def v(cfg: dict, path: str, default=None):
    """Value at a dotted path; Assumption Register entries ({"value": ...}) are unwrapped."""
    cur = cfg
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur["value"] if isinstance(cur, dict) and "value" in cur else cur


def apply_whatif(cfg: dict, whatif: dict | None) -> dict:
    """``whatif``: {"shuttle.fleet": 120, "junction.clearance.breakdown.median_min": 40, ...} (dotted paths)."""
    if not whatif:
        return cfg
    out = copy.deepcopy(cfg)
    for path, val in whatif.items():
        keys = path.split(".")
        cur = out
        for i, k in enumerate(keys[:-1]):
            if isinstance(cur, dict) and "value" in cur and isinstance(cur["value"], dict):
                cur = cur["value"]
            if not isinstance(cur, dict) or k not in cur:
                raise PocError(f"unknown input '{path}'")
            cur = cur[k]
        last = keys[-1]
        if isinstance(cur, dict) and "value" in cur and isinstance(cur["value"], dict) and last in cur["value"]:
            cur["value"][last] = val
        elif isinstance(cur, dict) and isinstance(cur.get(last), dict) and "value" in cur[last]:
            cur[last] = {**cur[last], "value": val, "source": "what-if input"}
        elif isinstance(cur, dict) and last in cur:
            cur[last] = val
        else:
            raise PocError(f"unknown input '{path}'")
    return out


def assumptions(cfg: dict) -> list[dict]:
    """Flatten every Assumption Register entry: [{path, value, unit, justification, source, sens}]."""
    out = []

    def walk(node, path):
        if isinstance(node, dict):
            if "value" in node and "justification" in node:
                out.append({"path": path, "value": node["value"], "unit": node.get("unit", ""), "justification": node["justification"],
                            "source": node.get("source", "SIM assumption"), "sens": node.get("sens")})
                return
            for k, x in node.items():
                if not k.startswith("_"):
                    walk(x, f"{path}.{k}" if path else k)

    walk(cfg, "")
    return out
