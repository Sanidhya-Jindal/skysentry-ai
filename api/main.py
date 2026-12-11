"""SkySentry AI API + dashboard. Serves precomputed results (fast, never breaks on a quota) and two live
features: follow-up questions (/api/ask) and 'Try it' (/api/try: inject your own frame)."""
import json
import os
import sys
import time
from collections import defaultdict

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load_dotenv(path):
    """Local development: read KEY=value lines from .env (never committed). Real env vars win."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(os.path.join(ROOT, ".env"))
from skysentry import llm  # noqa: E402
from skysentry.agent import Analyst, briefing  # noqa: E402
from skysentry.index import FrameIndex  # noqa: E402
from skysentry.memory import SiteMemory  # noqa: E402
from skysentry.pipeline import Config, DayRun  # noqa: E402
from skysentry.rules import load_rules  # noqa: E402
from skysentry.runner import load_day, SCEN  # noqa: E402
from skysentry.timeutil import parse_hhmm, fmt_s, is_after_hours  # noqa: E402

DATA = os.path.join(ROOT, "data")
with open(os.path.join(DATA, "results.json"), encoding="utf-8") as f:
    RESULTS = json.load(f)
try:
    with open(os.path.join(DATA, "experiments.json"), encoding="utf-8") as f:
        EXPERIMENTS = json.load(f)
except OSError:
    EXPERIMENTS = {}
try:
    with open(os.path.join(DATA, "real_clip.json"), encoding="utf-8") as f:
        REAL_CLIP = json.load(f)
except OSError:
    REAL_CLIP = None
SITE = RESULTS["site"]
with open(os.path.join(ROOT, "scenarios", "site_geo.json"), encoding="utf-8") as f:
    GEO = json.load(f)
DAYS = {d["day"]: d for d in RESULTS["days"]}
_db = os.path.join(DATA, "index.db")
if not os.access(DATA, os.W_OK):            # serverless hosts have a read-only disk: work from a copy in /tmp
    import shutil
    shutil.copy(_db, "/tmp/index.db")
    _db = "/tmp/index.db"
    os.environ.setdefault("LLM_CACHE", "/tmp/llm_cache.json")
IX = FrameIndex(_db)
ANALYST = Analyst(IX, SITE)

app = FastAPI(title="SkySentry AI", version="1.0")
# Browser key for MapTiler satellite tiles. It is public by design (it appears in every tile URL), so it is
# safe to ship; lock it to your deployed domain under Allowed HTTP origins in the MapTiler dashboard.
DEFAULT_MAPTILER_KEY = "Uve1KHyEhY3ClT3KaeSJ"
_hits = defaultdict(list)


def _limit(req: Request, per_min=20):
    ip = req.headers.get("x-forwarded-for", req.client.host if req.client else "?").split(",")[0]
    now = time.time()
    _hits[ip] = [t for t in _hits[ip] if now - t < 60] + [now]
    if len(_hits[ip]) > per_min:
        raise HTTPException(429, "Too many requests, wait a minute.")


@app.get("/api/overview")
def overview():
    days = [{k: d[k] for k in ("day", "date", "style", "summary", "summary_source", "score", "stats", "verdicts")}
            | {"n_frames": len(d["frames"]), "n_alerts": len(d["alerts"]),
               "learned": d["site_memory_after"]["learned_log"]} for d in RESULTS["days"]]
    return {"site": SITE, "config": RESULTS["config"], "days": days, "recommendations": RESULTS["recommendations"],
            "site_memory": RESULTS["site_memory"], "experiments": EXPERIMENTS, "llm": llm.available(),
            "model": llm.MODEL if llm.available() else None, "real_clip": REAL_CLIP is not None, "geo": GEO}


@app.get("/api/config")
def config():
    """Browser-side settings. The MapTiler key is a public client key (it ends up in tile URLs anyway);
    restrict it to your domains in the MapTiler dashboard. MAPTILER_API_KEY overrides the bundled default."""
    return {"maptiler_key": os.environ.get("MAPTILER_API_KEY") or DEFAULT_MAPTILER_KEY,
            "map_style": os.environ.get("MAPTILER_STYLE", "satellite-v4")}


@app.get("/api/day/{d}")
def day(d: int):
    if d not in DAYS:
        raise HTTPException(404, "No such day")
    x = DAYS[d]
    return {k: v for k, v in x.items() if k != "trace"}


@app.get("/api/day/{d}/trace")
def trace(d: int, start: str = "06:00", end: str = "05:59", kinds: str = ""):
    if d not in DAYS:
        raise HTTPException(404, "No such day")
    a, b = parse_hhmm(start), parse_hhmm(end)
    ks = set(kinds.split(",")) if kinds else None
    return [m for m in DAYS[d]["trace"] if a <= m["t"] <= b and (ks is None or m["kind"] in ks)][:1500]


@app.get("/api/frame/{fid}")
def frame(fid: str):
    f = IX.frame(fid)
    if not f:
        raise HTTPException(404, "No such frame")
    dets = [dict(r) for r in IX.db.execute("SELECT kind,label,name,action,carrying,state,entity_id FROM detections WHERE frame_id=?", (fid,))]
    return f | {"detections": dets}


@app.get("/api/search")
def search(object: str = "", text: str = "", zone: str = "", day: int = 0, start: str = "", end: str = ""):
    if object:
        rows = IX.events_by_object(object, day or None, start or None, end or None, limit=300)
        return {"kind": "object", "rows": rows}
    if text:
        return {"kind": "text", "rows": IX.search_text(text, day or None, limit=100)}
    rows = []
    for d in ([day] if day else sorted(DAYS)):
        rows += IX.frames_by_time(d, start or "06:00", end or "05:59", zone=zone or None, limit=600)
    return {"kind": "frames", "rows": rows[:600]}


CHIPS = ["person", "vehicle", "truck", "car", "bike", "ladder", "animal", "smoke"]


@app.get("/api/objects")
def objects(day: int = 0):
    """How many frames show each kind of object (for the search chips)."""
    from skysentry.index import OBJECT_GROUPS
    out = []
    for c in CHIPS + ["unclear shape"]:
        labels = OBJECT_GROUPS.get(c, [c])
        q = f"SELECT COUNT(DISTINCT frame_id) FROM detections WHERE label IN ({','.join('?' * len(labels))})" + (" AND day=?" if day else "")
        n = IX.db.execute(q, labels + ([day] if day else [])).fetchone()[0]
        if n:
            out.append({"object": c, "frames": n})
    return out


@app.get("/api/telemetry/{d}.srt", response_class=PlainTextResponse)
def srt(d: int):
    p = os.path.join(DATA, f"day{d}.SRT")
    if not os.path.exists(p):
        raise HTTPException(404)
    with open(p, encoding="utf-8") as f:
        return f.read()


class Ask(BaseModel):
    question: str


@app.post("/api/ask")
def ask(q: Ask, request: Request):
    _limit(request)
    if not q.question.strip():
        raise HTTPException(400, "Empty question")
    return ANALYST.ask(q.question[:500])


class TryFrame(BaseModel):
    day: int = 1
    time: str = "02:14"
    zone: str = "main_gate"
    text: str = "IR night view: main gate. person in dark hoodie trying the gate lock."
    altitude: float = 40


@app.post("/api/try")
def try_frame(x: TryFrame, request: Request):
    """Replay that day's stored frames up to `time`, then run your frame through the agent."""
    _limit(request, 30)
    if x.day not in DAYS or x.zone not in SITE["zones"]:
        raise HTTPException(400, "Unknown day or zone")
    t = parse_hhmm(x.time)
    mb = DAYS[x.day]["site_memory_before"]
    mem = SiteMemory(SITE)
    mem.known_people, mem.schedules, mem.zone_notes = list(mb["known_people"]), list(mb["schedules"]), dict(mb["zone_notes"])
    rules = load_rules(os.path.join(SCEN, "rules.yaml"))
    run = DayRun(load_day(x.day), SITE, rules, mem, Config(verification=False))
    stored = [IX.frame(f["id"]) for f in DAYS[x.day]["frames"] if f["t"] < t]
    for f in stored:
        f["night"], f["spotlight"] = bool(f["night"]), bool(f["spotlight"])
    run.replay(stored, t)
    n_alerts, n_trace = len(run.inc.alerts), len(run.trace)
    z = SITE["zones"][x.zone]
    night = run.world.is_night(t)
    fr = {"id": f"TRY-{int(time.time() * 1000) % 100000}", "day": x.day, "n": 0, "t": t, "time": fmt_s(t), "zone": x.zone,
          "zone_name": z["name"], "mode": "try", "reason": "typed by visitor", "text": x.text[:400], "lat": 0, "lon": 0,
          "alt": x.altitude, "battery": 80, "wind": run.world.wind(t), "night": night,
          "spotlight": "spotlight" in x.text.lower(), "srt": ""}
    run.frames.append(fr)
    run._analyze(fr)
    new_alerts = run.inc.alerts[n_alerts:]
    for a in new_alerts:
        a["briefing"] = briefing(a)
    return {"frame": {k: v for k, v in fr.items() if k != "srt"}, "after_hours": is_after_hours(t),
            "replayed_frames": len(stored), "alerts": new_alerts, "trace": run.trace[n_trace:],
            "perceiver": "Gemini" if run.cfg.perceiver == "gemini" else "offline parser"}


@app.get("/api/real_clip")
def real_clip():
    if REAL_CLIP is None:
        raise HTTPException(404, "No real clip processed yet")
    return REAL_CLIP


@app.get("/api/health")
def health():
    return {"ok": True, "days": sorted(DAYS), "llm": llm.available()}


WEB = os.path.join(ROOT, "web")
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(WEB, "index.html"))
