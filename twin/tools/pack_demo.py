"""Packs the offline demo into ONE HTML file: the demo build (frontend/build-demo) + a recording (tools/record_demo.js).

    cd frontend && npx vite build --mode demo
    node tools/record_demo.js demo_record.json          # portal running on http://127.0.0.1:8000
    python tools/pack_demo.py demo_record.json Pushkaralu-Twin-Demo.html

App and data are stored gzip-compressed inside the page and unpacked by the browser (Chrome / Edge / Firefox / Safari 16.4+),
so the file opens by double-click, works offline (base maps need the internet) and needs no server."""
import base64
import gzip
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "..", "frontend", "build-demo")


def b64gz(text):
    return base64.b64encode(gzip.compress(text.encode("utf-8"), 9)).decode("ascii")


def main(rec_path, out_path, frames=8):
    rec = json.load(open(rec_path, encoding="utf-8"))
    rec["frames"] = rec.get("frames", [])[-frames:]
    html = open(os.path.join(BUILD, "demo.html"), encoding="utf-8").read()
    app = open(os.path.join(BUILD, "demo.js"), encoding="utf-8").read()
    head, _, rest = html.partition('<script type="module" crossorigin src="/demo.js"></script>')
    if not rest:
        raise SystemExit("frontend/build-demo/demo.html is not the demo build – run: npx vite build --mode demo")
    loader = """<script>
(async () => {
  const un = async (id) => {
    const b = Uint8Array.from(atob(document.getElementById(id).textContent.trim()), (c) => c.charCodeAt(0))
    return new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).text()
  }
  try {
    window.__DEMO__ = JSON.parse(await un('pdt-data'))
    const s = document.createElement('script')
    s.src = URL.createObjectURL(new Blob([await un('pdt-app')], { type: 'text/javascript' }))
    document.body.appendChild(s)
  } catch (e) {
    document.getElementById('root').innerHTML = '<p style="font:16px sans-serif;padding:24px">This demo needs a current browser (Chrome, Edge, Firefox or Safari 16.4 or newer).</p>'
  }
})()
</script>"""
    body = rest.replace('<div id="root"></div>',
                        '<div id="root"><div style="font:15px system-ui,sans-serif;color:#9fb0c8;background:#0b1220;position:fixed;inset:0;display:flex;align-items:center;justify-content:center">Loading the Pushkaralu Digital Twin demo…</div></div>'
                        f'\n<script type="application/octet-stream" id="pdt-data">{b64gz(json.dumps(rec, separators=(",", ":")))}</script>'
                        f'\n<script type="application/octet-stream" id="pdt-app">{b64gz(app)}</script>\n{loader}')
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(head + body)
    print(f"{out_path}: {os.path.getsize(out_path) / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "Pushkaralu-Twin-Demo.html")
