"""Run the three watch days with the shipped settings and write everything the dashboard serves:
data/index.db (frame index), data/results.json, data/dayN.SRT (telemetry in DJI format)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from skysentry.agent import one_sentence_summary, briefing, patrol_recommendations, Analyst  # noqa: E402
from skysentry.index import FrameIndex  # noqa: E402
from skysentry.pipeline import Config, HERE  # noqa: E402
from skysentry.runner import run_days, load_site  # noqa: E402

DATA = os.path.join(HERE, "data")


def main():
    os.makedirs(DATA, exist_ok=True)
    db_path = os.path.join(DATA, "index.db")
    if os.path.exists(db_path):
        os.remove(db_path)
    site = load_site()
    days, sitemem = run_days(Config())
    ix = FrameIndex(db_path)
    out = {"site": site, "config": Config().label(), "days": []}
    for res in days:
        ix.add_day(res)
        with open(os.path.join(DATA, f"day{res['day']}.SRT"), "w", encoding="utf-8") as f:
            f.write("\n".join(fr["srt"] for fr in res["frames"]))
        summary, src = one_sentence_summary(res)
        for a in res["alerts"]:
            a["briefing"] = briefing(a)
        frames = [{k: v for k, v in fr.items() if k not in ("srt", "truth_actors")} for fr in res["frames"]]
        out["days"].append({k: res[k] for k in ("day", "date", "style", "alerts", "incidents", "entities", "changes",
                                                 "actions", "logs", "stats", "score", "verdicts",
                                                 "site_memory_before", "site_memory_after")}
                           | {"frames": frames, "summary": summary, "summary_source": src, "trace": res["trace"]})
    out["recommendations"] = patrol_recommendations(days, site)
    out["site_memory"] = sitemem.to_dict()
    with open(os.path.join(DATA, "results.json"), "w", encoding="utf-8") as f:
        json.dump(out, f)
    for d in out["days"]:
        s = d["score"]
        print(f"day {d['day']}: frames={len(d['frames'])} alerts={len(d['alerts'])} found {s['found']}/{s['expected']} "
              f"false_alarms={s['false_alarms']} | {d['summary']}")
    print("recommendations:", *[r["text"] for r in out["recommendations"]], sep="\n  ")


if __name__ == "__main__":
    main()
