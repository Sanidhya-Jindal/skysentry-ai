"""Follow-up questions, one-sentence summaries, spoken briefings and next-patrol advice.

Answers come only from tools over the frame index, and cite frame ids. With a Gemini key the model
picks the tools; without one, a small router does. Answers say which one produced them.
"""
import json
import re
from collections import Counter

from . import llm
from .timeutil import fmt, parse_hhmm

ZONE_WORDS = {"gate": "main_gate", "main gate": "main_gate", "parking": "parking", "office": "office",
              "loading": "loading_bay", "warehouse": "warehouse", "container": "storage_yard", "storage": "storage_yard",
              "diesel": "fuel_tank", "fuel": "fuel_tank", "tank": "fuel_tank", "north fence": "north_fence",
              "east fence": "east_fence", "south fence": "south_fence", "west fence": "west_fence"}
PLURAL = {"person": "people", "smoke": "smoke sightings", "fence cut": "fence cuts", "SUV": "SUVs"}
KIND_TEXT = {"fire_smoke": "smoke", "after_hours_vehicle": "unknown vehicle after hours", "after_hours_person": "unknown person after hours",
             "gate_open": "gate left open", "door_open": "container door open", "theft": "container break-in"}
SYSTEM = ("You are SkySentry AI, the analyst for a security drone that patrols Kestrel Logistics Yard. Answer the "
          "operator's question using ONLY the tools. Be short and concrete, give times as HH:MM, and cite frame ids "
          "in square brackets like [D1-0412]. If the tools return nothing, say so. Days: 1, 2, 3.")


class Analyst:
    def __init__(self, index, site, days_results=None):
        self.ix, self.site = index, site
        self.days = days_results or []

    # ---------- tools (plain functions: also handed to Gemini) ----------
    def tools(self):
        ix = self.ix

        def search_frames(text: str, day: int = 0) -> str:
            """Free-text search over frame descriptions. day=0 means all days."""
            rows = ix.search_text(text, day or None, limit=12)
            return json.dumps([{"frame": r["id"], "day": r["day"], "time": r["time"][:5], "zone": r["zone_name"],
                                "text": r["text"]} for r in rows])

        def object_events(obj: str, day: int = 0, start: str = "", end: str = "") -> str:
            """All sightings of an object type (truck, vehicle, car, person, dog, smoke...). Times HH:MM, optional."""
            rows = ix.events_by_object(obj, day or None, start or None, end or None, limit=60)
            return json.dumps([{"frame": r["frame_id"], "day": r["day"], "time": r["time"][:5], "zone": r["zone_name"],
                                "what": r["name"], "action": r["action"]} for r in rows])

        def frames_at_place(zone: str, day: int = 0, start: str = "", end: str = "") -> str:
            """Frames taken at a zone id: main_gate, parking, office, loading_bay, warehouse, storage_yard, fuel_tank,
            north_fence, east_fence, south_fence, west_fence."""
            out = []
            for d in ([day] if day else [1, 2, 3]):
                out += ix.frames_by_time(d, start or "06:00", end or "05:59", zone=zone, limit=60)
            return json.dumps([{"frame": r["id"], "day": r["day"], "time": r["time"][:5], "text": r["text"]} for r in out[:60]])

        def list_alerts(day: int = 0, min_severity: str = "INFO") -> str:
            """Alerts raised, with recommendation. min_severity: INFO, WARNING, CRITICAL, EMERGENCY."""
            rows = ix.alerts(day or None, min_severity)
            return json.dumps([{"alert": r["id"], "day": r["day"], "time": r["time"], "severity": r["severity"],
                                "message": r["message"], "recommendation": r["recommendation"],
                                "frames": json.loads(r["evidence"])} for r in rows])

        def entity_history(name: str, day: int = 0) -> str:
            """Everything remembered about a person or vehicle, e.g. 'F150', 'hoodie', 'grey SUV'."""
            out = []
            for e in ix.entities(day or None):
                if all(w.lower() in (e["name"] + " " + e["attrs"]).lower() for w in name.split()):
                    out.append({"id": e["id"], "day": e["day"], "name": e["name"], "known": bool(e["known"]),
                                "role": e["role"], "visits": [[fmt(a), fmt(b)] for a, b in json.loads(e["visits"])],
                                "sightings": e["sightings"], "incidents": json.loads(e["incidents"])})
            return json.dumps(out[:20])

        def site_changes(day: int = 0, zone: str = "") -> str:
            """What changed at each spot since the drone last looked (new objects, gates/doors opened, cars parked)."""
            rows = ix.changes(day or None, zone or None)
            return json.dumps([{"day": r["day"], "time": r["time"], "zone": r["zone"], "change": r["text"],
                                "frame": r["frame_id"]} for r in rows][:60])

        def what_was_seen(day: int = 0) -> str:
            """Counts of every kind of object seen, per day."""
            q = "SELECT day, kind, label, COUNT(DISTINCT entity_id) n, COUNT(*) sightings FROM detections WHERE entity_id IS NOT NULL"
            rows = ix.db.execute(q + (" AND day=?" if day else "") + " GROUP BY day, kind, label", ([day] if day else []))
            return json.dumps([dict(r) for r in rows])

        return [search_frames, object_events, frames_at_place, list_alerts, entity_history, site_changes, what_was_seen]

    # ---------- answering ----------
    def ask(self, question: str):
        if llm.available():
            out = llm.answer_with_tools(question, self.tools(), SYSTEM)
            if out and out["answer"]:
                out["source"] = f"Gemini ({out['model']}) with tools"
                return out
        return self._offline(question)

    def _offline(self, q):
        ql = q.lower()
        t = {f.__name__: f for f in self.tools()}
        day = int(m.group(1)) if (m := re.search(r"day\s*(\d)", ql)) else 0
        times = re.findall(r"(\d{1,2}):(\d{2})", ql)
        start, end = (f"{int(times[0][0]):02d}:{times[0][1]}", f"{int(times[1][0]):02d}:{times[1][1]}") if len(times) >= 2 else ("", "")
        calls = []

        def call(tool_name, **kw):
            calls.append({"tool": tool_name, "args": kw})
            return json.loads(t[tool_name](**kw))

        if re.search(r"what (objects|things)|what was (in|seen)|objects in the video", ql):
            rows = call("what_was_seen", day=day)
            c = Counter()
            for r in rows:
                c[r["label"]] += r["n"]
            ans = "Seen: " + ", ".join(f"{n} {PLURAL.get(lab, lab + 's') if n > 1 else lab}" for lab, n in c.most_common()) + "."
        elif re.search(r"chang|new since|appeared", ql):
            zone = next((z for w, z in ZONE_WORDS.items() if w in ql), "")
            rows = call("site_changes", day=day, zone=zone)
            ans = " ".join(f"Day {r['day']} {r['time']}: {r['change']} [{r['frame']}]" for r in rows[:8]) or "No changes recorded."
        elif re.search(r"alert|incident|wrong|worry|danger|threat", ql):
            rows = call("list_alerts", day=day, min_severity="WARNING")
            ans = " ".join(f"Day {r['day']} {r['time']} {r['severity']}: {r['message']} [{r['frames'][0]}]" for r in rows[:8]) or "No alerts."
        elif re.search(r"f.?150|ford|hoodie|suv|jacket|motorcycle|tata|nexon", ql):
            key = next(k for k in ["f150", "ford", "hoodie", "suv", "jacket", "motorcycle", "tata", "nexon"] if re.search(k.replace("150", ".?150"), ql))
            rows = call("entity_history", name="F150" if key in ("f150", "ford") else key, day=day)
            ans = " ".join(f"Day {r['day']}: {r['name']} — {len(r['visits'])} visit(s) ({', '.join(a + '-' + b for a, b in r['visits'])})"
                           + (f", known as {r['role']}" if r["known"] else "") + "." for r in rows) or "Not seen."
        elif (obj := next((o for o in ["truck", "vehicle", "car", "person", "people", "dog", "animal", "smoke", "bike"] if o in ql), None)):
            rows = call("object_events", obj=obj, day=day, start=start, end=end)
            seen = {}
            for r in rows:
                seen.setdefault((r["day"], r["what"]), []).append(r)
            ans = f"{len(rows)} {obj} sightings. " + " ".join(
                f"Day {d}: {w} at {', '.join(sorted({x['zone'] for x in v}))} ({v[0]['time']}-{v[-1]['time']}) [{v[0]['frame']}]."
                for (d, w), v in list(seen.items())[:10])
        elif (zone := next((z for w, z in ZONE_WORDS.items() if w in ql), None)):
            rows = call("frames_at_place", zone=zone, day=day, start=start, end=end)
            busy = [r for r in rows if not r["text"].rstrip(".").endswith("nothing moving")]
            ans = " ".join(f"Day {r['day']} {r['time']}: {r['text']} [{r['frame']}]" for r in busy[:6]) or "Nothing recorded there."
        else:
            rows = call("search_frames", text=q, day=day)
            ans = " ".join(f"Day {r['day']} {r['time']} {r['zone']}: {r['text']} [{r['frame']}]" for r in rows[:5]) or \
                "I couldn't match that to anything in the index. Try asking about alerts, a vehicle, a place or a time."
        return {"answer": ans, "tool_calls": calls, "source": "offline router (no API key)"}


# ---------- summaries, briefings, recommendations ----------
def day_facts(res):
    real = [i for i in res["incidents"] if i.get("verdict") == "confirmed"]
    alerts = {a["id"]: a for a in res["alerts"]}
    parts = [f"Day {res['day']} ({res['date']})."]
    for i in real:
        a = alerts[i["alerts"][-1]]
        parts.append(f"{a['severity']}: {a['message']}")
    rep = [a for a in res["alerts"] if a["kind"] == "repeat_vehicle"]
    parts += [a["message"] for a in rep]
    fa = [i for i in res["incidents"] if i.get("verdict") == "false_alarm"]
    if fa:
        parts.append(f"{len(fa)} false alarm(s) marked by the operator: " + "; ".join(sorted({i['note'] for i in fa})))
    return " ".join(parts)


def one_sentence_summary(res):
    facts = day_facts(res)
    s = llm.one_sentence(facts)
    if s:
        return s, "Gemini"
    real = [i for i in res["incidents"] if i.get("verdict") == "confirmed"]
    alerts = {a["id"]: a for a in res["alerts"]}
    bits = []
    for i in sorted(real, key=lambda i: ["INFO", "WARNING", "CRITICAL", "EMERGENCY"].index(i["severity"]), reverse=True)[:3]:
        a = alerts[i["alerts"][-1]]
        bits.append(f"{KIND_TEXT.get(i['kind'], i['kind'].replace('_', ' '))} at the {a['zone'].replace('_', ' ')} ({a['time']})")
    rep = [a for a in res["alerts"] if a["kind"] == "repeat_vehicle"]
    s = f"Day {res['day']}: {len(real)} real incident{'s' if len(real) != 1 else ''}" + (f" — {', '.join(bits)}" if bits else "")
    if rep:
        s += f"; {rep[0]['message'].split(' (')[0]}"
    fa = len([i for i in res["incidents"] if i.get("verdict") == "false_alarm"])
    s += f"; {fa} false alarm{'s' if fa != 1 else ''}." if fa else "; no false alarms."
    return s[0].upper() + s[1:], "template"


def briefing(alert):
    """Short text for the guard's speaker or phone (read aloud by the browser)."""
    lead = {"EMERGENCY": "Emergency.", "CRITICAL": "Critical alert.", "WARNING": "Warning.", "INFO": "Note."}[alert["severity"]]
    rec = alert["recommendation"].split(". ")[0].rstrip(".") + "."
    return f"{lead} {alert['message']} Recommended: {rec}"


def patrol_recommendations(days_results, site):
    """Where to add passes, from confirmed night incidents across days. Times are randomised by the dock scheduler."""
    by = {}
    for res in days_results:
        for i in res["incidents"]:
            if i.get("verdict") != "confirmed" or i["kind"] in ("drone_safety", "repeat_vehicle", "fire_smoke"):
                continue
            h = int(i["start"] % 86400 // 3600)
            by.setdefault((i["zone"], h), []).append((res["day"], i))
    recs = []
    for (zone, h), items in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0][1])):
        zname = site["zones"][zone]["name"]
        kinds = ", ".join(sorted({x[1]["kind"].replace("_", " ") for x in items}))
        days = ", ".join(sorted({f"day {d}" for d, _ in items}))
        recs.append({"zone": zone, "window": f"{h:02d}:00-{(h + 2) % 24:02d}:00", "count": len(items),
                     "text": f"Add an extra pass over the {zname} between {h:02d}:00 and {(h + 2) % 24:02d}:00 ({kinds}; {days})."})
    animals = sorted({z for res in days_results for z, n in res.get("site_memory_after", {}).get("zone_notes", {}).items()})
    for z in animals:
        recs.append({"zone": z, "window": "night", "count": 0,
                     "text": f"{site['zones'][z]['name'].capitalize()}: animals are common at night. Keep second looks there (cheap), but don't send the guard without one."})
    recs.append({"zone": "all", "window": "all", "count": 0,
                 "text": "Shift each patrol's start by a random 0-10 minutes so the timing can't be learned from outside the fence."})
    return recs
