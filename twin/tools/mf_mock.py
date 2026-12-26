"""Mock Metafusion ICCC platform – for demos and tests only (stdlib, no install).

Serves the documented endpoints so the twin's integration can be shown end to end without the real platform:
  GET  /api/third-party/v1/cameras          camera list (names match the demo Excel; positions a few metres off)
  POST /api/third-party/v1/iccc             registration; with authInfo it logs in to our token URL and starts pushing
  GET  /unicron-1/eventstream/<cam>/frames/<ts>.jpg   evidence (SVG picture, needs "Authorization: Bearer <key>")
  POST /api/third-party/v2/person/alerts    face search: two sample hits for the submitted photo
  POST /api/third-party/v2/watchlist        person watchlist: returns watchlistId, then pushes a sample hit to pushUrl
  DELETE /api/third-party/v2/watchlist/<id> stop monitoring (204)

Run:   python tools/mf_mock.py --port 9100 --key demo-key [--cameras cams.json] [--every 6]
Then on the twin server:   MF_BASE_URL=http://127.0.0.1:9100  MF_API_KEY=demo-key  MF_ENABLED=live
                           MF_PUSH_URL=http://127.0.0.1:8000/api/metafusion/alerts  MF_SVC_USER=metafusion  MF_SVC_PASSWORD=...
"""
import argparse
import json
import random
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DEMO = [  # the three demo cameras of CCTV_Location_coordinates_58.xlsx, as Metafusion would list them
    {"cameraLabel": "Pushkar Ghat East", "cameraGroup": "Ghats", "cameraLocation": "Pushkar Ghat, east steps", "latitude": 17.00647, "longitude": 81.76721},
    {"cameraLabel": "Towards Kotagummam Karanja", "cameraGroup": "Approach roads", "cameraLocation": "Kotagummam Karanja", "latitude": 17.00966, "longitude": 81.76904},
    {"cameraLabel": "Kotipalli Stand", "cameraGroup": "Bus stands", "cameraLocation": "Kotipalli Stand", "latitude": 16.99591, "longitude": 81.76182},
]
CROWD = "659baefa98110e3a0071bda6"
EVENTS = [("659baefa98110e3a0071bda9", "Intruder Alert", "person", "P1"), ("664304ad5a47efb23244ab6e", "Loitering", "person", "P3"),
          ("669e6eca5ab7d13ad8717c23", "Woman In Isolation", "person", "P2"), ("659baefa98110e3a0071bda8", "Abandoned Bag Alert", "bag", "P2")]


def iso(t=None):
    return datetime.fromtimestamp(t or time.time(), timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Mock:
    def __init__(self, key, cams, every, host):
        self.key, self.every, self.host = key, every, host
        self.cams = []
        for i, c in enumerate(cams):
            c = dict(c)
            c.setdefault("cameraId", str(uuid.uuid5(uuid.NAMESPACE_URL, "mf-mock-" + c["cameraLabel"])))
            c.setdefault("camUri", f"rtsp://10.20.30.{41 + i}:554/stream1")
            self.cams.append(c)
        self.reg = None
        self.level = {c["cameraId"]: random.randint(40, 90) for c in self.cams}
        self.stop = threading.Event()
        self.sent = 0
        self.token = None
        self.watchlists = {}
        self.frs_every = 8.0

    def _fr_alert(self, cam, label, wid=None):
        ts = time.time()
        x, y = round(random.uniform(0.3, 0.6), 3), round(random.uniform(0.15, 0.4), 3)
        a = self._alert(cam, "659baefa98110e3a0071bda7", "Facial Recognition", "person", "P2",
                        {"objectLabel": label, "eventScore": round(random.uniform(0.7, 0.95), 3),
                         "objectCoords": [{"x": x, "y": y}, {"x": x + 0.07, "y": y}, {"x": x + 0.07, "y": y + 0.12}, {"x": x, "y": y + 0.12}],
                         "objectAttributes": {"cosineSimilarity": round(random.uniform(0.55, 0.85), 3), "detectionConfidence": round(random.uniform(0.9, 0.99), 3)},
                         "imageUrl": f"{self.host}/unicron-1/eventstream/{cam['cameraId']}/faces/{int(ts * 1000)}.jpg"})
        if wid:
            a["watchlistId"] = wid
        return a

    def watch_loop(self, wid):
        w = self.watchlists.get(wid)
        token = None
        while w and w.get("active"):
            time.sleep(w.get("first", self.frs_every))
            w["first"] = self.frs_every
            if not w.get("active"):
                break
            cams = [c for c in self.cams if not w["cams"] or c["cameraId"] in w["cams"]] or self.cams
            a = self._fr_alert(random.choice(cams), w.get("label") or "Watched person", wid)
            h = {"Content-Type": "application/json"}
            try:
                if w.get("auth") and not token:
                    token = self._token(w["auth"])
                if token:
                    h["Authorization"] = "Bearer " + token
                urllib.request.urlopen(urllib.request.Request(w["push"], data=json.dumps(a).encode(), headers=h), timeout=10).read()
                w["sent"] = w.get("sent", 0) + 1
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    token = None
            except Exception as e:  # noqa
                print("watchlist push failed:", e)
            if w.get("sent", 0) >= w.get("max", 50):
                break

    def _token(self, auth):
        req = urllib.request.Request(auth["authUrl"], data=json.dumps({"username": auth["username"], "password": auth["password"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.load(r)
        return d.get("token") or d.get("access_token")

    def _alert(self, cam, task, label, otype, pr, extra=None):
        ts = time.time()
        a = {"alertId": str(uuid.uuid4()), "eventType": label, "priority": pr, "eventScore": round(random.uniform(0.75, 0.97), 2),
             "timeStamp": iso(ts), "cameraId": cam["cameraId"], "camUri": cam["camUri"].split("//")[1].split(":")[0],
             "camName": cam["cameraLabel"], "location": cam["cameraGroup"], "objectType": otype, "objectCoords": [],
             "imageUrl": "", "frameUrl": f"{self.host}/unicron-1/eventstream/{cam['cameraId']}/frames/{int(ts * 1000)}.jpg",
             "videoUrl": "", "taskId": task, "taskLabel": label, "lat": cam["latitude"], "lng": cam["longitude"]}
        a.update(extra or {})
        return a

    def push_loop(self):
        while not self.stop.is_set() and self.reg:
            out = []
            for cam in self.cams:
                cid = cam["cameraId"]
                self.level[cid] = max(5, int(self.level[cid] * random.uniform(0.85, 1.22) + random.randint(-6, 10)))
                est, thr = self.level[cid], 150
                st = "OVERCROWD" if est > thr else "NORMAL"
                attrs = {"Region Name": "region1", "crowdEstimate": est, "Threshold": thr, "Average Crowd Count": round(est * 0.95)}
                out.append(self._alert(cam, CROWD, "Crowd Estimation", "Crowd Estimation", "P1" if st == "OVERCROWD" else "P4",
                                       {"eventScore": 0, "objectLabel": f"{st} : region1", "objectAttributes": attrs, "description": json.dumps(attrs)}))
                if est > 220:
                    self.level[cid] = random.randint(60, 110)        # the crowd is dispersed
                if random.random() < 0.12:
                    t = random.choice(EVENTS)
                    out.append(self._alert(cam, t[0], t[1], t[2], t[3]))
            for a in out:
                self._post(a)
            self.stop.wait(self.every)

    def _post(self, a, retry=True):
        auth = self.reg.get("authInfo")
        if auth and not self.token:
            self.token = self._token(auth)
        h = {"Content-Type": "application/json"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        try:
            urllib.request.urlopen(urllib.request.Request(self.reg["pushURL"], data=json.dumps(a).encode(), headers=h), timeout=10).read()
            self.sent += 1
        except urllib.error.HTTPError as e:
            if e.code in (401, 403) and auth and retry:
                self.token = None
                self._post(a, retry=False)
        except Exception as e:  # noqa
            print("push failed:", e)


def handler(mock):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body, ct="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def _auth(self, bearer=False):
            h = self.headers.get("Authorization", "")
            return h == ("Bearer " + mock.key if bearer else mock.key) or h == mock.key or h == "Bearer " + mock.key

        def do_GET(self):
            if self.path.startswith("/api/third-party/v1/cameras"):
                if not self._auth():
                    return self._send(401, {"status": 401, "data": {}, "message": "Unauthorized to perform the action.", "error": ["Please retry again with valid headers"]})
                from urllib.parse import urlparse, parse_qs
                q = parse_qs(urlparse(self.path).query)
                cams = mock.cams
                if q.get("camId"):
                    ids = q["camId"][0].split(",")
                    cams = [c for c in cams if c["cameraId"] in ids]
                if not cams:
                    return self._send(404, {"status": 404, "data": [], "message": "No cameras found", "error": ["No cameras found"]})
                return self._send(200, {"status": 200, "message": "Cameras fetched successfully", "data": cams, "error": []})
            if "/eventstream/" in self.path:
                if not self._auth(bearer=True):
                    return self._send(401, {"message": "Unauthorized"})
                cam = next((c for c in mock.cams if c["cameraId"] in self.path), {"cameraLabel": "camera"})
                svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="#1d2a36"/>'
                       f'<text x="20" y="40" fill="#fff" font-family="sans-serif" font-size="22">MOCK Metafusion frame</text>'
                       f'<text x="20" y="80" fill="#f1c40f" font-family="sans-serif" font-size="18">{cam["cameraLabel"]}</text>'
                       f'<text x="20" y="340" fill="#aaa" font-family="monospace" font-size="13">{iso()}</text></svg>').encode()
                return self._send(200, svg, "image/svg+xml")
            self._send(404, {"message": "not found"})

        def do_DELETE(self):
            if self.path.startswith("/api/third-party/v2/watchlist/"):
                if not self._auth():
                    return self._send(401, {"status": 401, "message": "Unauthorized to perform the action."})
                wid = self.path.rsplit("/", 1)[1]
                w = mock.watchlists.get(wid)
                if not w or not w.get("active"):
                    return self._send(404, {"status": 404, "message": "Watchlist not found"})
                w["active"] = False
                self.send_response(204); self.send_header("Content-Length", "0"); self.end_headers()
                return
            self._send(404, {"message": "not found"})

        def do_POST(self):
            if self.path.startswith("/api/third-party/v2/"):
                if not self._auth():
                    return self._send(401, {"status": 401, "message": "Unauthorized to perform the action."})
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not str(body.get("fileUrl") or "").strip() or len(str(body.get("fileUrl"))) < 100:
                    return self._send(400, {"status": 400, "message": "fileUrl (base64 face image) is required", "requestId": body.get("requestId")})
                if self.path.startswith("/api/third-party/v2/person/alerts"):
                    ids = [x for x in str(body.get("cameraId") or "").split(",") if x]
                    cams = [c for c in mock.cams if not ids or c["cameraId"] in ids] or mock.cams
                    res = []
                    for i in range(2):
                        c = cams[i % len(cams)]
                        ts = int((time.time() - random.randint(600, 7200)) * 1000)
                        res.append({"id": str(uuid.uuid4()), "timestamp": ts, "label": "UnEnrolled", "camId": c["cameraId"],
                                    "frameUrl": f"{mock.host}/unicron-1/eventstream/{c['cameraId']}/frames/{ts}.jpg",
                                    "blobUrl": f"{mock.host}/unicron-1/eventstream/{c['cameraId']}/faces/{ts}.jpg", "score": round(random.uniform(0.6, 0.9), 3)})
                    return self._send(200, {"status": 200, "results": res, "message": "Alerts fetched successfully", "requestId": body.get("requestId")})
                if self.path.startswith("/api/third-party/v2/watchlist"):
                    if not body.get("pushUrl") or not body.get("endDate"):
                        return self._send(400, {"status": 400, "message": "pushUrl and endDate are required", "requestId": body.get("requestId")})
                    wid = uuid.uuid4().hex[:24]
                    ids = [x for x in str((body.get("query") or {}).get("cameraId") or "").split(",") if x]
                    mock.watchlists[wid] = {"active": True, "push": body["pushUrl"], "auth": body.get("authInfo"), "cams": ids,
                                            "label": body.get("label"), "first": 2.0}
                    threading.Thread(target=mock.watch_loop, args=(wid,), daemon=True).start()
                    return self._send(200, {"status": 200, "message": "Watchlist created successfully", "watchlistId": wid, "requestId": body.get("requestId")})
            if self.path.startswith("/api/third-party/v1/iccc"):
                if not self._auth():
                    return self._send(401, {"status": 401, "data": {}, "message": "Unauthorized to perform the action.", "error": ["Please retry again with valid headers"]})
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not body.get("name") or not body.get("cameras") or not body.get("pushURL"):
                    return self._send(400, {"status": 400, "data": {}, "message": "Incorrect request payload", "error": ["name , task , camera and pushUrl are required"]})
                uris = {c["camUri"] for c in mock.cams}
                bad = [c["camUri"] for c in body["cameras"] if c.get("camUri") not in uris]
                if bad:
                    return self._send(404, {"status": 404, "data": {}, "message": f"Camera with URI {bad[0]} not found", "error": [f"Camera with URI {bad[0]} not found"]})
                mock.stop.set()
                mock.stop = threading.Event()
                mock.reg, mock.token = body, None
                threading.Thread(target=mock.push_loop, daemon=True).start()
                return self._send(200, {"status": 200, "message": "Webhook registered successfully",
                                        "data": {"id": uuid.uuid4().hex[:24], "name": body["name"], "cameras": body["cameras"],
                                                 "priority": body.get("priority"), "pushUrl": body["pushURL"]}, "error": []})
            self._send(404, {"message": "not found"})

        def log_message(self, *a):
            pass
    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9100)
    ap.add_argument("--key", default="demo-key")
    ap.add_argument("--cameras", help="JSON list of cameras (cameraLabel, cameraGroup, latitude, longitude …); default: the 3 demo cameras")
    ap.add_argument("--every", type=float, default=6.0, help="seconds between pushes")
    a = ap.parse_args()
    cams = json.load(open(a.cameras)) if a.cameras else DEMO
    m = Mock(a.key, cams, a.every, f"http://127.0.0.1:{a.port}")
    print(f"Mock Metafusion on :{a.port} with {len(m.cams)} cameras")
    ThreadingHTTPServer(("0.0.0.0", a.port), handler(m)).serve_forever()
