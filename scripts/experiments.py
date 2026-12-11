"""Experiments for the report. Writes data/experiments.json.

E1  What each part adds: full agent vs no second looks / no memory / no operator feedback (3 days, answer key).
E2  When to alert: loiter threshold x second looks, on 12 synthetic nights of random visitors (passers-by,
    people waiting, real loiterers). Trade-off between false alarms and time to alert.
E3  Speed and cost: CPU time per frame without models, and the estimated model cost per drone-hour.
"""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from skysentry.memory import SiteMemory  # noqa: E402
from skysentry.pipeline import Config, DayRun, HERE  # noqa: E402
from skysentry.rules import load_rules  # noqa: E402
from skysentry.runner import run_days, load_site, SCEN  # noqa: E402
from skysentry.timeutil import fmt  # noqa: E402

OUT = os.path.join(HERE, "data", "experiments.json")


def e1():
    rows = []
    for name, cfg in [("Full agent", Config()), ("No second looks", Config(verification=False)),
                      ("No memory (each frame alone)", Config(memory=False, verification=False)),
                      ("No operator feedback", Config(feedback=False))]:
        out, _ = run_days(cfg)
        per = []
        for r in out:
            s = r["score"]
            per.append({"day": r["day"], "found": s["found"], "expected": s["expected"], "false_alarms": s["false_alarms"],
                        "precision": s["precision"], "recall": s["recall"], "minutes": s["mean_minutes_to_alert"],
                        "rechecks": r["stats"]["rechecks"], "missed": s["missed"]})
        tot = {"found": sum(p["found"] for p in per), "expected": sum(p["expected"] for p in per),
               "false_alarms": sum(p["false_alarms"] for p in per),
               "minutes": round(sum(p["minutes"] for p in per) / len(per), 1)}
        rows.append({"variant": name, "days": per, "total": tot})
    return rows


COLORS = ["red", "green", "white", "grey", "brown", "orange", "yellow", "blue", "purple", "beige", "maroon", "navy"]
GARMENTS = ["jacket", "shirt", "hoodie", "coat", "sweater", "t-shirt", "kurta", "raincoat"]


def synthetic_night(seed):
    """Random night visitors at the gate and fences, at least 25 min apart per zone so they never overlap."""
    rng = random.Random(seed)
    actors, truth, used = [], [], set()
    for zone in ["main_gate", "main_gate", "north_fence", "east_fence", "south_fence", "west_fence"]:
        t = 20 * 60 + 30 + rng.randint(0, 40)     # minutes since midnight of the day
        while t < 29 * 60:
            kind = rng.choices(["passer", "waiting", "loiterer"], [0.5, 0.3, 0.2])[0]
            if "fence" in zone and kind == "waiting":
                kind = "passer"
            stay = {"passer": rng.randint(1, 4), "waiting": rng.randint(5, 12), "loiterer": rng.randint(20, 60)}[kind]
            while True:
                clothing = f"{rng.choice(COLORS)} {rng.choice(GARMENTS)}"
                if clothing not in used:
                    used.add(clothing)
                    break
            aid = f"v{len(actors)}"
            hh = lambda m: f"{(m // 60) % 24:02d}:{m % 60:02d}"
            actors.append({"id": aid, "kind": "person", "attrs": {"clothing": clothing},
                           "on_warning": "leave" if kind == "loiterer" else None,
                           "path": [{"from": hh(t), "to": hh(t + stay), "zone": zone,
                                     "action": "standing outside the gate" if zone == "main_gate" else "walking along the fence"}]})
            truth.append({"id": aid, "kind": kind, "start": t * 60 if t >= 6 * 60 else (t + 24 * 60) * 60, "stay": stay})
            t += stay + rng.randint(25, 70)
    for x in truth:
        x["start"] = x["start"] if x["start"] >= 6 * 3600 else x["start"] + 86400
    return {"day": 100 + seed, "date": "2026-12-15", "style": "clean", "weather": [{"from": "06:00", "wind": 3}],
            "drone_events": [], "fixtures": [], "objects": [], "actors": actors}, truth


def e2(nights=12):
    site = load_site()
    scen = [synthetic_night(s) for s in range(nights)]
    n_vis = sum(len(t) for _, t in scen)
    n_loit = sum(1 for _, t in scen for x in t if x["kind"] == "loiterer")
    rows = []
    variants = [(False, L, 5) for L in (0, 5, 10, 20)] + [(True, L, 5) for L in (0, 3, 5, 10, 15)] + \
               [(True, L, L) for L in (8, 10, 15)]
    for verify, loiter, recheck in variants:
        if True:
            cfg = Config(verification=verify, loiter_min=loiter, recheck_min=recheck)
            rules = load_rules(os.path.join(SCEN, "rules.yaml"), loiter_min=loiter)
            fa, caught, delays, looks = 0, 0, [], 0
            for sc, truth in scen:
                tr = {x["id"]: x for x in truth}
                sc = json.loads(json.dumps(sc))
                res = DayRun(sc, site, rules, SiteMemory(site), cfg).run()
                looks += res["stats"]["looks"]
                frames = {f["id"]: f for f in res["frames"]}
                alerted = {}
                for a in res["alerts"]:
                    if a["kind"] != "loitering":
                        continue
                    for aid in frames[a["evidence"][0]]["truth_actors"]:
                        alerted.setdefault(aid, a["t"])
                for aid, t in alerted.items():
                    if tr[aid]["kind"] == "loiterer":
                        caught += 1
                        delays.append((t - tr[aid]["start"]) / 60)
                    else:
                        fa += 1
            rows.append({"second_looks": verify, "loiter_min": loiter, "recheck_min": recheck if verify else None, "false_alarms": fa,
                         "false_alarms_per_night": round(fa / nights, 2), "loiterers_caught": caught,
                         "loiterers": n_loit, "catch_rate": round(caught / n_loit, 3),
                         "median_minutes_to_alert": round(sorted(delays)[len(delays) // 2], 1) if delays else None,
                         "mean_minutes_to_alert": round(sum(delays) / len(delays), 1) if delays else None,
                         "looks_per_night": round(looks / nights)})
    return {"nights": nights, "visitors": n_vis, "loiterers": n_loit, "rows": rows}


def e3():
    t0 = time.perf_counter()
    out, _ = run_days(Config())
    dt = time.perf_counter() - t0
    frames = sum(len(r["frames"]) for r in out)
    ms = dt / frames * 1000
    looks_per_hour = round(frames / 72, 1)
    # Gemini 3.1 Flash-Lite list price (Dec 2026): $0.25 per 1M input tokens, $1.50 per 1M output tokens.
    # Assumption: ~260 tokens per image + ~150 prompt tokens in, ~60 tokens out per frame description.
    per_frame = (260 + 150) * 0.25e-6 + 60 * 1.5e-6
    scenarios = [
        ("Patrol keyframes only (what this prototype does)", looks_per_hour),
        ("Video at 1 frame/s, only frames that changed (~15%)", 3600 * 0.15),
        ("Video at 1 frame/s, every frame", 3600),
    ]
    return {"frames": frames, "seconds": round(dt, 2), "ms_per_frame_no_model": round(ms, 3),
            "frames_per_second_one_core": round(1000 / ms), "looks_per_drone_hour": looks_per_hour,
            "cost_per_frame_usd": round(per_frame, 6),
            "cost_per_drone_hour": [{"mode": m, "frames_per_hour": round(f), "usd_per_hour": round(f * per_frame, 4),
                                     "usd_per_month_24x7": round(f * per_frame * 24 * 30, 2)} for m, f in scenarios]}


if __name__ == "__main__":
    res = {"E1": e1(), "E2": e2(), "E3": e3()}
    with open(OUT, "w") as f:
        json.dump(res, f, indent=1)
    print("E1 What each part adds (3 days):")
    for r in res["E1"]:
        t = r["total"]
        print(f"  {r['variant']:<30} found {t['found']}/{t['expected']}  false alarms {t['false_alarms']:>2}  "
              f"avg minutes to alert {t['minutes']}  | per day FA {[d['false_alarms'] for d in r['days']]}")
    e = res["E2"]
    print(f"E2 When to alert ({e['nights']} nights, {e['visitors']} visitors, {e['loiterers']} real loiterers):")
    for r in e["rows"]:
        print(f"  second looks {('after ' + str(r['recheck_min']) + 'm') if r['second_looks'] else 'off':<9} loiter>={r['loiter_min']:>2}m: "
              f"false alarms/night {r['false_alarms_per_night']:>5}  caught {r['loiterers_caught']}/{r['loiterers']}  "
              f"median min to alert {r['median_minutes_to_alert']}  looks/night {r['looks_per_night']}")
    e = res["E3"]
    print(f"E3 {e['frames']} frames in {e['seconds']}s = {e['ms_per_frame_no_model']} ms/frame (~{e['frames_per_second_one_core']} frames/s on one core)")
    for c in e["cost_per_drone_hour"]:
        print(f"  {c['mode']:<55} {c['frames_per_hour']:>5} frames/h  ${c['usd_per_hour']}/h  ${c['usd_per_month_24x7']}/month")
