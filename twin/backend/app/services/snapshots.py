"""Synthetic CCTV frames (SVG). Stand-in for control-room snapshots in the PoC – no real people,
no faces; dot density follows the camera's live VA count."""
import random

COLORS = ["#c0392b", "#e67e22", "#f1c40f", "#16a085", "#2980b9", "#8e44ad", "#ecf0f1", "#d35400", "#7f8c8d", "#e84393"]
CLOTH = {"red": "#d63031", "yellow": "#fdcb6e", "blue": "#0984e3", "green": "#00b894", "white": "#f5f6fa", "orange": "#e17055",
         "pink": "#fd79a8", "black": "#2d3436", "saffron": "#f39c12", "purple": "#6c5ce7"}


def frame(world, cam_id, tsec=None, event=None, case_id=None, highlight=True):
    cam = world.d["cameras"][cam_id]
    st = world.cam_state.get(cam_id, {})
    tsec = tsec if tsec is not None else world.tsec
    rnd = random.Random(f"{cam_id}-{tsec // 30}")
    W, H = 640, 360
    dens = st.get("density", 0.5)
    n = int(min(420, max(4, dens * 110)))
    water = cam.get("zone_id", "") and world.d["zones"].get(cam.get("zone_id") or "", {}).get("type") == "ghat"
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9fb4c7"/>'
           '<stop offset="0.3" stop-color="#c9b99a"/><stop offset="1" stop-color="#8d7b62"/></linearGradient></defs>',
           f'<rect width="{W}" height="{H}" fill="url(#g)"/>']
    if water:
        out.append(f'<path d="M0 {H} L0 {H * 0.72} Q {W * 0.35} {H * 0.62} {W * 0.55} {H} Z" fill="#3d6f8f" opacity="0.85"/>')
        for i in range(8):
            y = H * 0.55 + i * 9
            out.append(f'<line x1="{W * 0.05}" y1="{y}" x2="{W}" y2="{y - 25}" stroke="#a89878" stroke-width="2" opacity="0.6"/>')
    for i in range(6):
        x = rnd.uniform(0, W)
        out.append(f'<rect x="{x:.0f}" y="{H * 0.1 + rnd.uniform(0, 30):.0f}" width="{rnd.uniform(40, 120):.0f}" height="{rnd.uniform(40, 90):.0f}" fill="#b39b7a" opacity="0.7"/>')
    pts = []
    for i in range(n):
        y = H * 0.32 + (H * 0.68) * (rnd.random() ** 0.8)
        x = rnd.uniform(0, W)
        r = 2 + (y - H * 0.3) / H * 7
        pts.append((y, x, r, rnd.choice(COLORS)))
    pts.sort()
    for y, x, r, c in pts:
        out.append(f'<circle cx="{x:.0f}" cy="{y - r * 1.6:.0f}" r="{r * 0.55:.1f}" fill="#4a3426"/>'
                   f'<rect x="{x - r * 0.6:.0f}" y="{y - r * 1.1:.0f}" width="{r * 1.2:.1f}" height="{r * 1.8:.1f}" rx="1" fill="{c}"/>')
    if event and highlight:
        x, y = rnd.uniform(160, 460), rnd.uniform(200, 290)
        out.append(f'<rect x="{x - 40:.0f}" y="{y - 60:.0f}" width="90" height="80" fill="none" stroke="#ff2d2d" stroke-width="3"/>')
        out.append(f'<rect x="{x - 40:.0f}" y="{y - 82:.0f}" width="150" height="20" fill="#ff2d2d"/>'
                   f'<text x="{x - 35:.0f}" y="{y - 67:.0f}" font-family="monospace" font-size="13" fill="#fff">{event} {rnd.uniform(0.72, 0.95):.2f}</text>')
        if event == "fall":
            out.append(f'<rect x="{x - 25:.0f}" y="{y - 10:.0f}" width="40" height="12" rx="3" fill="#2d3436"/>')
    if case_id and case_id in world.d["cases"]:
        case = world.d["cases"][case_id]
        col = next((v for k, v in CLOTH.items() if k in (case.get("clothing") or "").lower()), "#fdcb6e")
        x, y = rnd.uniform(180, 460), rnd.uniform(230, 300)
        out.append(f'<circle cx="{x:.0f}" cy="{y - 22:.0f}" r="5" fill="#4a3426"/><rect x="{x - 7:.0f}" y="{y - 16:.0f}" width="14" height="20" rx="2" fill="{col}"/>')
        if highlight:
            out.append(f'<rect x="{x - 22:.0f}" y="{y - 40:.0f}" width="44" height="52" fill="none" stroke="#00e5ff" stroke-width="3"/>')
    out.append(f'<rect x="0" y="0" width="{W}" height="24" fill="#000" opacity="0.55"/>'
               f'<text x="8" y="17" font-family="monospace" font-size="13" fill="#fff">{cam_id}  {world.tsec_to_iso(tsec)}  count≈{st.get("count", 0)}</text>'
               f'<text x="{W - 110}" y="17" font-family="monospace" font-size="13" fill="#ffd166">SIM FRAME</text>')
    out.append(f'<text x="8" y="{H - 8}" font-family="monospace" font-size="11" fill="#fff" opacity="0.8">synthetic frame – no faces or identities stored</text>')
    out.append("</svg>")
    return "".join(out)


def photo(label="field photo"):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"><rect width="320" height="200" fill="#55606e"/>'
            '<rect x="20" y="120" width="280" height="60" fill="#8d7b62"/><circle cx="160" cy="90" r="30" fill="#c9b99a"/>'
            f'<text x="10" y="20" font-family="monospace" font-size="12" fill="#fff">SIM {label}</text></svg>')
