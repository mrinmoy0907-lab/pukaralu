"""SIM camera frames and VA snapshots (SVG).

No VMS is connected in the PoC, so the "live feed" of a camera is a synthetic
frame drawn from the crowd model: a perspective ground plane with one dot per
person counted in the camera's view, the camera id, time and count, and a
SIM watermark. When the camera registry has a ``stream_url`` (HLS / MP4), the
browser plays that stream instead.
"""
from __future__ import annotations

import hashlib
from html import escape

import numpy as np


def frame_svg(camera_id: str, clock: str, count: int | None, status: str, zone: str, width: int = 640, height: int = 360) -> str:
    seed = int(hashlib.sha1(f"{camera_id}{clock[:5]}".encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    horizon = height * 0.32
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
             '<defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9cb9d6"/><stop offset="1" stop-color="#dfe8ef"/></linearGradient>'
             '<linearGradient id="gr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b9ad95"/><stop offset="1" stop-color="#8e8169"/></linearGradient></defs>',
             f'<rect width="{width}" height="{horizon}" fill="url(#sky)"/>',
             f'<rect y="{horizon}" width="{width}" height="{height - horizon}" fill="url(#gr)"/>']
    for i in range(1, 7):  # perspective lines
        x = width * i / 7
        parts.append(f'<line x1="{width / 2}" y1="{horizon}" x2="{x * 2 - width / 2}" y2="{height}" stroke="#00000014"/>')
    if status != "online":
        parts.append(f'<rect width="{width}" height="{height}" fill="#1b1f24"/>'
                     f'<text x="{width / 2}" y="{height / 2}" fill="#ff6b6b" font-size="28" text-anchor="middle" font-family="monospace">NO SIGNAL</text>')
    else:
        n = int(min(count or 0, 900))
        pts = []
        for _ in range(n):
            d = rng.random() ** 0.7  # more people near the camera's far field
            y = horizon + 6 + (height - horizon - 6) * d
            spread = 0.15 + 0.85 * d
            x = width / 2 + (rng.random() - 0.5) * width * 1.2 * spread
            pts.append((y, x))
        pts.sort()
        for y, x in pts:
            s = 1.5 + 7 * (y - horizon) / (height - horizon)
            hue = int(rng.integers(0, 360))
            parts.append(f'<g><rect x="{x - s * 0.5:.1f}" y="{y - s * 2.4:.1f}" width="{s:.1f}" height="{s * 2:.1f}" rx="{s * 0.3:.1f}" '
                         f'fill="hsl({hue},45%,45%)"/><circle cx="{x:.1f}" cy="{y - s * 2.7:.1f}" r="{s * 0.38:.1f}" fill="#5a3a26"/></g>')
    parts.append(f'<rect x="0" y="0" width="{width}" height="28" fill="#000000a0"/>'
                 f'<text x="10" y="19" fill="#fff" font-size="14" font-family="monospace">{escape(camera_id)} · {escape(zone)}</text>'
                 f'<text x="{width - 10}" y="19" fill="#fff" font-size="14" font-family="monospace" text-anchor="end">{escape(clock)}</text>')
    if count is not None and status == "online":
        parts.append(f'<rect x="0" y="{height - 30}" width="230" height="30" fill="#000000a0"/>'
                     f'<text x="10" y="{height - 10}" fill="#7CFC9A" font-size="15" font-family="monospace">VA count: {count}</text>')
    parts.append(f'<text x="{width - 12}" y="{height - 12}" fill="#ffffffcc" font-size="22" font-weight="700" font-family="sans-serif" '
                 f'text-anchor="end">SIM FEED</text></svg>')
    return "".join(parts)


def snapshot_svg(ref: str, camera_id: str, clock: str, label: str) -> str:
    w, h = 320, 200
    seed = int(hashlib.sha1(ref.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    body = []
    for _ in range(8):
        x, y = rng.uniform(20, 300), rng.uniform(80, 180)
        body.append(f'<rect x="{x:.0f}" y="{y - 24:.0f}" width="9" height="20" rx="3" fill="#6b7d8f"/><circle cx="{x + 4.5:.0f}" cy="{y - 28:.0f}" r="4" fill="#4b3a2e"/>')
    focus = ('<rect x="140" y="120" width="34" height="26" rx="3" fill="#3d3d3d"/><rect x="128" y="108" width="58" height="50" fill="none" '
             'stroke="#ffd400" stroke-width="3"/>') if "object" in label else (
        '<rect x="150" y="96" width="14" height="34" rx="4" fill="#f2c200"/><circle cx="157" cy="90" r="6" fill="#4b3a2e"/>'
        '<rect x="138" y="76" width="38" height="62" fill="none" stroke="#ffd400" stroke-width="3"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}"><rect width="{w}" height="{h}" fill="#c7bda8"/>'
            + "".join(body) + focus +
            f'<rect width="{w}" height="22" fill="#000000a0"/><text x="8" y="15" fill="#fff" font-size="12" font-family="monospace">'
            f'{escape(camera_id)} {escape(clock)}</text><text x="{w - 8}" y="{h - 8}" fill="#fff" font-size="14" font-weight="700" '
            f'text-anchor="end" font-family="sans-serif">SIM SNAPSHOT · {escape(label)}</text></svg>')
