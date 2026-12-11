"""Build the dashboard's media from the source footage: web-sized clips, stills, thumbnails and
real detector boxes (YOLOX-M, COCO), plus a manifest with sources and licences.

    python scripts/prepare_media.py --src /path/to/uploads --model yolox_m.onnx

The footage is stock video standing in for the drone camera. The agent never sees it: it reads
the simulated frame descriptions. The boxes are what a real detector found in the real pictures.
"""
import argparse
import json
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
from detect import YOLOX  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "web", "media")
PEXELS = "Pexels License (free to use, no attribution required)"

CLIPS = {  # id: source file, start, length (s), tiles for the detector, description
    "yard": ("13450403_2560_1440_60fps.mp4", 0.0, 10.0, 2, "Top-down pass over an open truck yard; people on foot, parked cars and trailers",
             "https://www.pexels.com/video/13450403/"),
    "warehouse": ("20654633-uhd_3840_2160_30fps.mp4", 0.0, 10.0, 2, "Oblique pass over a warehouse loading area; truck, forklift, trailers",
                  "https://www.pexels.com/video/20654633/"),
    "port": ("14294644_3840_2160_24fps.mp4", 2.0, 10.0, 2, "Night pass over a lit container terminal",
             "https://www.pexels.com/video/14294644/"),
}
IMAGES = {  # id: source file, crop (x0, y0, x1, y1 as fractions) or None, ir_native, description, source, licence
    "parking": ("c68ddac2-image.jpg", None, False, "Top-down view of a logistics centre with staff parking and trailers",
                "Marcin Jozwiak, https://www.pexels.com/photo/2804929/", PEXELS),
    "docks": ("95662f19-image.jpg", None, False, "Top-down view of loading docks with trailers",
              "https://www.pexels.com/photo/35501715/", PEXELS),
    "fence": ("49760d42-image.jpg", None, True, "Thermal view along a perimeter fence; two people walking",
              "Supplied by the project author; original source not recorded", "Unverified: replace before any public or commercial use"),
    "fence_clear": ("49760d42-image.jpg", (0.56, 0.0, 1.0, 1.0), True, "Thermal view of the same fence line further along; nobody there",
                    "Supplied by the project author; original source not recorded", "Unverified: replace before any public or commercial use"),
}
STILLS = {  # still id: clip, times in clip (s). Several moments per id so a grid of results isn't one picture repeated;
    # a frame always gets the same moment (picked by frame id), so it looks the same on every page.
    "yard_people": ("yard", [2.4, 3.4, 4.6, 5.8, 6.8]), "yard_cars": ("yard", [0.3, 1.0, 1.8]), "yard_empty": ("yard", [8.6, 9.6]),
    "wh_bay": ("warehouse", [3.0, 5.0, 7.0]), "wh_front": ("warehouse", [0.2, 1.0, 2.0]), "wh_side": ("warehouse", [8.4, 9.4]),
    "port_night": ("port", [1.0, 3.0, 6.0, 8.5]),
}
# Which picture stands in for each waypoint. "person"/"vehicle" variants are used when the frame
# being shown has a person or vehicle in it, so a box on screen is always a real object of that kind.
ZONES = {
    "main_gate": {"clip": "yard", "default": "yard_empty", "person": "yard_people", "vehicle": "yard_cars"},
    "fuel_tank": {"clip": "yard", "default": "yard_empty", "person": "yard_people", "vehicle": "yard_empty"},
    "parking": {"clip": "yard", "default": "parking", "person": "yard_people", "vehicle": "yard_cars"},
    "office": {"clip": "warehouse", "default": "wh_side", "person": "yard_people", "vehicle": "wh_side"},
    "loading_bay": {"clip": "warehouse", "default": "wh_bay", "person": "yard_people", "vehicle": "wh_bay"},
    "warehouse": {"clip": "warehouse", "default": "wh_front", "person": "yard_people", "vehicle": "wh_front"},
    "storage_yard": {"clip": "port", "default": "port_night", "day": "docks", "person": "port_night", "vehicle": "port_night"},
    "north_fence": {"clip": None, "default": "fence_clear", "person": "fence", "vehicle": "fence_clear"},
    "east_fence": {"clip": None, "default": "fence_clear", "person": "fence", "vehicle": "fence_clear"},
    "south_fence": {"clip": None, "default": "fence_clear", "person": "fence", "vehicle": "fence_clear"},
    "west_fence": {"clip": None, "default": "fence_clear", "person": "fence", "vehicle": "fence_clear"},
    "dock": {"clip": None, "default": "wh_front", "person": "wh_front", "vehicle": "wh_front"},
}
MIN_CONF = {"person": 0.5, "car": 0.45, "truck": 0.45}


def clean(dets):
    """Keep people, cars and trucks; drop boxes that cover a whole row of trailers, and parts of a bigger box."""
    out = []
    for d in dets:
        lab = {"bus": "truck"}.get(d["label"], d["label"])
        if lab not in MIN_CONF or d["conf"] < MIN_CONF[lab] or d["box"][2] * d["box"][3] > 0.06:
            continue
        out.append(dict(d, label=lab))
    out.sort(key=lambda d: -d["conf"])
    kept = []
    for d in out:
        x, y, w, h = d["box"]
        bad = False
        for k in kept:
            X, Y, W, H = k["box"]
            ix = max(0, min(x + w, X + W) - max(x, X)) * max(0, min(y + h, Y + H) - max(y, Y))
            if ix > 0.6 * min(w * h, W * H):
                bad = True
                break
        if not bad:
            kept.append(d)
    return kept


def iou(a, b):
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return ix / (a[2] * a[3] + b[2] * b[3] - ix + 1e-9)


def track(samples):
    """Greedy IoU tracker over sampled frames: [(t, dets)] -> tracks with a box per sample time."""
    tracks, live = [], []
    for t, dets in samples:
        used, nxt = set(), []
        for tr in live:
            best, bi = 0.25, None
            for i, d in enumerate(dets):
                if i in used or d["label"] != tr["label"]:
                    continue
                v = iou(tr["pts"][-1][1:], d["box"])
                if v > best:
                    best, bi = v, i
            if bi is not None:
                used.add(bi)
                tr["pts"].append([round(t, 2)] + dets[bi]["box"])
                tr["confs"].append(dets[bi]["conf"])
                nxt.append(tr)
            elif t - tr["pts"][-1][0] < 0.5:        # allow one missed sample
                nxt.append(tr)
        for i, d in enumerate(dets):
            if i not in used:
                tr = {"label": d["label"], "pts": [[round(t, 2)] + d["box"]], "confs": [d["conf"]]}
                tracks.append(tr)
                nxt.append(tr)
        live = nxt
    good = [tr for tr in tracks if len(tr["pts"]) >= 3]
    return [{"id": i + 1, "label": tr["label"], "conf": round(float(np.mean(tr["confs"])), 2), "pts": tr["pts"]} for i, tr in enumerate(good)]


def grab(path, t, width=1920):
    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = cap.read()
    cap.release()
    if not ok:
        raise RuntimeError(f"no frame at {t}s in {path}")
    return cv2.resize(f, (width, int(f.shape[0] * width / f.shape[1])), interpolation=cv2.INTER_AREA)


def save_jpg(img, path, width, q=82):
    img = cv2.resize(img, (width, int(img.shape[0] * width / img.shape[1])), interpolation=cv2.INTER_AREA)
    cv2.imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, q, cv2.IMWRITE_JPEG_PROGRESSIVE, 1])
    return img.shape[1], img.shape[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--fps", type=float, default=5.0)
    ap.add_argument("--stills-only", action="store_true", help="keep the clips and tracks already in the manifest")
    a = ap.parse_args()
    for d in ("clips", "stills", "thumbs"):
        os.makedirs(os.path.join(OUT, d), exist_ok=True)
    det = YOLOX(a.model)
    man = {"note": "Stock footage stands in for the drone camera. Events, people and telemetry in the dashboard are simulated; "
                   "boxes are what YOLOX-M (COCO, run offline) found in these pictures.",
           "detector": "YOLOX-M, COCO classes person/car/truck, ONNX on CPU, whole frame + 2x2 tiles, NMS",
           "clips": {}, "scenes": {}, "variants": {}, "zones": ZONES, "sources": []}
    old = json.load(open(os.path.join(OUT, "manifest.json"))) if a.stills_only else None
    for cid, (fn, st, ln, tiles, desc, url) in CLIPS.items():
        if old:
            man["clips"][cid] = old["clips"][cid]
            man["sources"].append({"what": f"Video clip '{cid}' ({desc})", "source": url, "licence": PEXELS, "used": f"{st:.0f}–{st + ln:.0f} s, re-encoded to 720p"})
            continue
        src = os.path.join(a.src, fn)
        out = os.path.join(OUT, "clips", cid + ".mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(st), "-t", str(ln), "-i", src, "-an", "-vf",
                        "scale=1280:720,fps=30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", out], check=True)
        save_jpg(grab(src, st + 0.05), os.path.join(OUT, "clips", cid + ".jpg"), 1280, 78)
        samples = []
        for k in range(int(ln * a.fps)):
            t = k / a.fps
            samples.append((t, clean(det.detect(grab(src, st + t), tiles=tiles, conf=0.35))))
            print(f"{cid} {t:4.1f}s {len(samples[-1][1])} objects", flush=True)
        man["clips"][cid] = {"src": f"/static/media/clips/{cid}.mp4", "poster": f"/static/media/clips/{cid}.jpg", "duration": ln,
                             "night": cid == "port", "ir_native": False, "description": desc, "tracks": track(samples),
                             "size_kb": os.path.getsize(out) // 1024}
        man["sources"].append({"what": f"Video clip '{cid}' ({desc})", "source": url, "licence": PEXELS, "used": f"{st:.0f}–{st + ln:.0f} s, re-encoded to 720p"})
    for base, (cid, times) in STILLS.items():
        fn, st = CLIPS[cid][0], CLIPS[cid][1]
        man["variants"][base] = []
        for k, t in enumerate(times):
            sid = f"{base}_{k}"
            img = grab(os.path.join(a.src, fn), st + t)
            boxes = clean(det.detect(img, tiles=3, conf=0.35))
            w, h = save_jpg(img, os.path.join(OUT, "stills", sid + ".jpg"), 1600)
            save_jpg(img, os.path.join(OUT, "thumbs", sid + ".jpg"), 480, 76)
            man["scenes"][sid] = {"src": f"/static/media/stills/{sid}.jpg", "thumb": f"/static/media/thumbs/{sid}.jpg", "w": w, "h": h,
                                  "clip": cid, "clip_t": t, "night": cid == "port", "ir_native": False,
                                  "description": CLIPS[cid][4], "boxes": boxes}
            man["variants"][base].append(sid)
            print(sid, [(b["label"], b["conf"]) for b in boxes], flush=True)
    for sid, (fn, crop, irn, desc, src, lic) in IMAGES.items():
        img = cv2.imread(os.path.join(a.src, fn))
        if crop:
            H, W = img.shape[:2]
            img = img[int(crop[1] * H):int(crop[3] * H), int(crop[0] * W):int(crop[2] * W)]
        boxes = clean(det.detect(img, tiles=3, conf=0.35))
        w, h = save_jpg(img, os.path.join(OUT, "stills", sid + ".jpg"), 1600)
        save_jpg(img, os.path.join(OUT, "thumbs", sid + ".jpg"), 480, 76)
        man["scenes"][sid] = {"src": f"/static/media/stills/{sid}.jpg", "thumb": f"/static/media/thumbs/{sid}.jpg", "w": w, "h": h,
                              "clip": None, "night": irn, "ir_native": irn, "description": desc, "boxes": boxes}
        if not crop:
            man["sources"].append({"what": f"Photo '{sid}' ({desc})", "source": src, "licence": lic, "used": "resized to 1600 px"})
        print(sid, [(b["label"], b["conf"]) for b in boxes], flush=True)
    man["sources"].append({"what": "Satellite imagery", "source": "MapTiler Satellite (© MapTiler © OpenStreetMap contributors)", "licence": "MapTiler terms; attribution shown on the map", "used": "map tiles, loaded in the browser"})
    man["sources"].append({"what": "Site outline, warehouse footprints, access road", "source": "OpenStreetMap contributors", "licence": "ODbL", "used": "scenarios/site_geo.json"})
    man["sources"].append({"what": "Object detector", "source": "YOLOX-M, Megvii (github.com/Megvii-BaseDetection/YOLOX)", "licence": "Apache-2.0", "used": "run offline to make the boxes; not shipped"})
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
    print("done")


if __name__ == "__main__":
    main()
