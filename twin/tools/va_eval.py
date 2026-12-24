"""Check the video-analytics models on your own pictures before relying on them.

    python tools/va_eval.py <folder>

<folder> holds sub-folders named by what is in the pictures, for example:
    pistol/  rifle/  knife/        → the weapon model should fire
    trishul/ gada/ danda/ dhwaja/  → it must NOT raise a weapon alert (religious items)
    female/  male/                 → gender read from faces (close-up / mid-shot pictures)
    other/                         → nothing should fire (phones, umbrellas, cameras …)

Prints, per sub-folder, how many pictures gave a weapon alert, a religious-item log or a gender, so the threshold and the
religious-item rules can be tuned on Pushkaralu footage. The models are the ones in backend/data/models (downloaded on first
start of the portal, or copied there)."""
import glob
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))


def main(folder):
    import cv2
    from app.services import videova as v
    from app.services.va_analytics import is_religious
    v._ensure_extras()
    print("models:", ", ".join(f"{m['label']} – {m['state']}" for m in v.models_status()))
    d = v.Detector()
    for sub in sorted(p for p in glob.glob(os.path.join(folder, "*")) if os.path.isdir(p)):
        files = [f for f in glob.glob(os.path.join(sub, "*")) if f.lower().endswith((".jpg", ".jpeg", ".png", ".bmp", ".webp"))]
        c = Counter()
        for f in files:
            img = cv2.imread(f)
            if img is None:
                continue
            h, w = img.shape[:2]
            ppl, _ = d.detect(img, 0.35)
            found = d.weapons(img, ppl)
            alarm = [n for b, s, n, ov in found if not is_religious(n) and not any(is_religious(o) for o in ov)]
            c["weapon alert"] += bool(alarm)
            c["religious item, no alert"] += bool(found) and not alarm
            g = d.genders(img, list(ppl) or [(0, 0, w, h * 2.5)])
            for _, (gg, conf, age) in g.items():
                c[gg] += 1
                break
        print(f"{os.path.basename(sub):>12}: {len(files):4d} pictures | " + ", ".join(f"{k} {n}" for k, n in sorted(c.items()) if n))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
