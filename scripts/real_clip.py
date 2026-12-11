"""Run a real aerial video through the same agent. Needs GEMINI_API_KEY (vision model describes frames).

    python scripts/real_clip.py path/to/clip.mp4 --place parking --start 23:40 --source "Pexels: <title> by <author>"

1. Sample one frame every --every seconds; skip frames that barely changed (pixel difference), so the vision
   model is only called when something moved: this is the cost saving measured in Experiments E3.
2. Gemini describes each kept frame in the same one-line style as the simulated frames.
3. The same Watcher -> Analyst -> Dispatcher code reads those lines (the clip is treated as one waypoint).
4. Writes data/real_clip.json (thumbnails, captions, alerts, one-sentence summary) for the dashboard.
"""
import argparse
import base64
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from skysentry import llm  # noqa: E402
from skysentry.memory import SiteMemory  # noqa: E402
from skysentry.pipeline import Config, DayRun, HERE  # noqa: E402
from skysentry.rules import load_rules  # noqa: E402
from skysentry.runner import load_site, SCEN  # noqa: E402
from skysentry.timeutil import parse_hhmm, fmt_s  # noqa: E402


def sample(path, every=2.0, changed_share=0.004, heartbeat=10.0, max_frames=40):
    """Keep a frame if >=0.4% of pixels changed noticeably since the last kept frame, or every `heartbeat` s."""
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, int(round(fps * every)))
    kept, prev, total, last_t = [], None, 0, -1e9
    for i in range(0, n, step):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, img = cap.read()
        if not ok:
            break
        total += 1
        small = cv2.cvtColor(cv2.resize(img, (160, 90)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        diff = 1.0 if prev is None else float(np.mean(np.abs(small - prev) > 25))
        if diff >= changed_share or (i / fps) - last_t >= heartbeat:
            kept.append((i / fps, img, round(diff * 100, 2)))
            prev, last_t = small, i / fps
        if len(kept) >= max_frames:
            break
    cap.release()
    return kept, total


def jpeg(img, width):
    h, w = img.shape[:2]
    img = cv2.resize(img, (width, int(h * width / w)))
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return buf.tobytes()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--place", default="parking", help="which waypoint the clip shows")
    ap.add_argument("--start", default="23:40", help="clock time of the first frame (HH:MM)")
    ap.add_argument("--day", type=int, default=1)
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--source", default="Free aerial clip")
    args = ap.parse_args()
    if not llm.available():
        sys.exit("Set GEMINI_API_KEY first (free key from https://aistudio.google.com/apikey).")

    site = load_site()
    kept, total = sample(args.video, args.every)
    print(f"{total} sampled frames, {len(kept)} kept after the change check ({100 - 100 * len(kept) // max(total, 1)}% vision calls saved)")
    t0 = parse_hhmm(args.start)
    zname = site["zones"][args.place]["name"]
    run = DayRun({"day": args.day, "date": "2026-12-08", "style": "clean", "actors": [], "fixtures": [], "objects": [],
                  "weather": [{"from": "06:00", "wind": 3}], "drone_events": []},
                 site, load_rules(os.path.join(SCEN, "rules.yaml")), SiteMemory(site), Config(verification=False))
    run.heap = []
    out = []
    for k, (sec, img, diff) in enumerate(kept):
        caption = llm.caption_frame(jpeg(img, 768), place=zname)
        if not caption:
            print("  vision call failed, skipping frame")
            continue
        t = t0 + int(sec)
        fr = {"id": f"RC-{k + 1:03d}", "day": args.day, "n": k + 1, "t": t, "time": fmt_s(t), "zone": args.place,
              "zone_name": zname, "mode": "video", "reason": f"{diff}% of pixels changed", "text": caption, "lat": 0, "lon": 0,
              "alt": 40, "battery": 80, "wind": 3, "night": run.world.is_night(t), "spotlight": False, "srt": ""}
        n0 = len(run.inc.alerts)
        run.frames.append(fr)
        run._analyze(fr)
        new = run.inc.alerts[n0:]
        out.append({"time": fmt_s(t), "video_second": round(sec, 1), "caption": caption,
                    "alerts": [{"severity": a["severity"], "message": a["message"]} for a in new],
                    "image": "data:image/jpeg;base64," + base64.b64encode(jpeg(img, 360)).decode()})
        print(f"  {fmt_s(t)}  {caption}" + "".join(f"\n      -> {a['severity']}: {a['message']}" for a in new))
    summary = llm.one_sentence("Captions of a drone security video, in order:\n" + "\n".join(f"{o['time']}: {o['caption']}" for o in out)) \
        or "Summary unavailable."
    res = {"source": args.source, "model": llm.VISION_MODEL, "place": zname, "sampled": total, "kept": len(kept),
           "summary": summary, "frames": out, "logs": [l["text"] for l in run.logs]}
    with open(os.path.join(HERE, "data", "real_clip.json"), "w", encoding="utf-8") as f:
        json.dump(res, f)
    print("\nSummary:", summary)


if __name__ == "__main__":
    main()
