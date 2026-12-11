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
ACT_TEXT = {"talk_down": "speaker warning played", "call": "police and night guard called", "hover": "drone held overhead with the spotlight",
            "notify_guard": "night guard asked to check"}
STOP = set("the a an is was were are be been to of in on at by for and or what who when where which how did do does any there this that it me my i you your tonight night day show tell about please can could would will".split())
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
        """No API key: route the question to the right tool by its wording, then write a short answer."""
        # the page adds context in brackets, e.g. "(night 1, now 01:34)" or "(about incident I1-06 ...)"
        ctx = " ".join(re.findall(r"\(([^()]*)\)\s*$", q))
        ql = q.lower()
        body = re.sub(r"\s*\([^()]*\)\s*$", "", ql).strip(" ?!.")
        t = {f.__name__: f for f in self.tools()}
        m = re.search(r"\b(?:day|night)\s*(\d)\b", body) or re.search(r"\b(?:day|night)\s*(\d)\b", ql)
        day = int(m.group(1)) if m else 0
        now = re.search(r"now (\d{1,2}:\d{2})", ql)
        now_t = parse_hhmm(now.group(1)) if now else None
        start, end = self._window(body)
        calls = []

        def call(tool_name, **kw):
            calls.append({"tool": tool_name, "args": kw})
            return json.loads(t[tool_name](**kw))

        def out(ans):
            return {"answer": ans.strip(), "tool_calls": calls, "source": "offline router (no API key)"}

        D = self._day(day or 1)
        night = f"Night {D['day']}" if D else "Tonight"
        inc_id = m_inc.group(1).upper() if (m_inc := re.search(r"incident (i\d-\d\d)", ql)) else None

        if re.fullmatch(r"(hi+|hello+|hey+|hiya|yo|namaste|good (morning|evening|afternoon|night))( there)?( skysentry)?", body):
            return out(f"Hi. I'm SkySentry AI, the analyst for the drone that guards {self.site.get('name', 'the yard')}. "
                       f"{self._one_liner(D)}\nAsk me what happened, about a place, a vehicle, a time, or what to do next.")
        if re.fullmatch(r"(thanks?|thank you|thx|ok(ay)?|cool|great|nice|got it|bye|goodbye)( you| so much| a lot)?", body):
            return out("You're welcome. I'll keep watching and flag anything new.")
        if re.search(r"\b(who|what) are you\b|\bwhat can you do\b|\bhelp\b|\bhow do (i|you) use\b|\bwhat do you do\b|\byour name\b", body):
            return out("I'm SkySentry AI. I read every frame the drone sends, remember who and what I've seen, raise alerts with a "
                       "recommended action, and ask you before the drone speaks to anyone or anyone gets called.\nTry:\n"
                       "• What happened tonight?\n• Who was near the north fence after midnight?\n• Show all truck events\n"
                       "• Any false alarms?\n• Is the drone OK?\n• What should I do now?")

        if inc_id and (re.search(r"\b(why|explain|what happened|tell me|details?|summar|who|what is this|this)\b", body) or len(body.split()) <= 3):
            return out(self._explain_incident(inc_id, call))
        if re.search(r"false alarm|wrong alert|mistake", body):
            rows = [i for i in (D or {}).get("incidents", []) if i.get("verdict") == "false_alarm"]
            calls.append({"tool": "list_alerts", "args": {"day": D["day"] if D else 0}})
            if not rows:
                return out(f"{night}: no false alarms.")
            return out(f"{night}: {len(rows)} false alarm{'s' if len(rows) != 1 else ''}. The operator explained each one, and I learned from it:\n"
                       + "\n".join(f"• {fmt(i['start'])} {self._zn(i['zone'])}: {i.get('note') or 'marked false'} [{i['evidence'][0]}]" for i in rows))
        if re.search(r"\blearn|\bknown\b|\bguard\b|\bschedule|\bteach|\btaught", body):
            mem = (D or {}).get("site_memory_after", {})
            calls.append({"tool": "site_memory", "args": {"day": D["day"] if D else 0}})
            lines = [f"• {p['garment']} = {p.get('role') or 'known person'}" for p in mem.get("known_people", [])]
            lines += [f"• {self._sig(s['signature'])} expected {s['from']}-{s['to']}" for s in mem.get("schedules", [])]
            if not lines:
                return out("Nothing learned yet. I learn from the operator's morning verdicts.")
            return out(f"What I know after {night.lower()}, from the operator's verdicts:\n" + "\n".join(lines)
                       + "\nThis only quiets alerts about these people and vehicles. A climbed fence, fire or forced entry always alerts.")
        if re.search(r"\bdrone\b|\bbattery\b|\bwind\b|\bflight|\bflying\b|\bpatrol", body) and not re.search(r"\btruck|\bcar\b|\bperson\b", body):
            return out(self._drone_status(D, now_t, calls))
        if re.search(r"what (should|do) (i|we)|recommend|advice|next step|what now|action", body):
            return out(self._what_to_do(D, now_t, call))
        if re.search(r"what happened|summar|overview|recap|brief|how was|how did|report|tonight|status|anything (unusual|happen)|all ok|any(thing)? (wrong|new)", body) \
                and not re.search(r"\b(at|near|by) the\b", body):
            return out(self._summary(D, call))
        if re.search(r"\bfire\b|\bsmoke\b|\bburn|\bflame", body):
            rows = call("object_events", obj="smoke", day=day)
            if not rows:
                return out("No smoke or fire seen" + (f" on night {day}." if day else " on any night."))
            return out(f"Smoke or fire seen {len(rows)} time{'s' if len(rows) != 1 else ''}:\n"
                       + "\n".join(f"• Night {r['day']} {r['time']} {r['zone']}: {r['what']} [{r['frame']}]" for r in rows[:6]))
        if re.search(r"what (objects|things)|what was (in|seen)|objects in the video|how many (things|objects)", body):
            rows = call("what_was_seen", day=day)
            c = Counter()
            for r in rows:
                c[r["label"]] += r["n"]
            return out("Seen: " + ", ".join(f"{n} {PLURAL.get(lab, lab + 's') if n > 1 else lab}" for lab, n in c.most_common()) + ".")
        if re.search(r"chang|new since|appeared|moved|missing|gone", body):
            zone = next((z for w, z in ZONE_WORDS.items() if w in body), "")
            rows = call("site_changes", day=day, zone=zone)
            if not rows:
                return out("No changes recorded" + (f" at the {self._zn(zone)}." if zone else "."))
            return out(f"{len(rows)} change{'s' if len(rows) != 1 else ''}" + (f" at the {self._zn(zone)}" if zone else "") + ":\n"
                       + "\n".join(f"• Night {r['day']} {r['time']}: {r['change']} [{r['frame']}]" for r in rows[:8]))
        if re.search(r"alert|incident|wrong|worry|danger|threat|critical|warning", body):
            rows = call("list_alerts", day=day, min_severity="WARNING")
            if not rows:
                return out("No warnings or critical alerts" + (f" on night {day}." if day else "."))
            return out(f"{len(rows)} alert{'s' if len(rows) != 1 else ''}" + (f" on night {day}" if day else "") + ":\n"
                       + "\n".join(f"• Night {r['day']} {r['time']} {r['severity'].lower()}: {r['message']} [{r['frames'][0]}]" for r in rows[:8]))
        if (key := next((k for k in ["f150", "ford", "hoodie", "suv", "jacket", "vest", "motorcycle", "tata", "prima", "nexon", "swift"]
                         if re.search(k.replace("150", ".?150"), body)), None)):
            name = {"f150": "F150", "ford": "F150", "prima": "Tata"}.get(key, key)
            rows = call("entity_history", name=name, day=day)
            if not rows:
                return out(f"I haven't seen a {key} " + (f"on night {day}." if day else "on any night."))
            return out("\n".join(f"• Night {r['day']}: {r['name']}, {len(r['visits'])} visit{'s' if len(r['visits']) != 1 else ''} "
                                 f"({', '.join(a if a == b else a + '-' + b for a, b in r['visits'])})"
                                 + (f", known: {r['role']}" if r["known"] else "") for r in rows))
        if re.search(r"^who\b", body) and not re.search(r"\b(truck|car|vehicle|van|bike)", body):
            body = body + " person"
        if (obj := next((o for o in ["truck", "vehicle", "car", "person", "people", "someone", "dog", "animal", "bike", "motorcycle"] if re.search(rf"\b{o}", body)), None)):
            obj = {"people": "person", "someone": "person"}.get(obj, obj)
            zone = next((z for w, z in ZONE_WORDS.items() if w in body), None)
            if zone or (obj == "person" and re.search(r"\bwho\b", body)):
                zone = zone or next((z for w, z in ZONE_WORDS.items() if w in body), None)
            if zone:
                rows = [r for r in call("frames_at_place", zone=zone, day=day, start=start, end=end) if self._mentions(r["text"], obj)]
                if not rows:
                    return out(f"No {obj} seen at the {self._zn(zone)}" + self._when(day, start, end) + ".")
                return out(f"{obj.capitalize()} at the {self._zn(zone)}{self._when(day, start, end)}: {len(rows)} frame{'s' if len(rows) != 1 else ''}.\n"
                           + "\n".join(f"• Night {r['day']} {r['time']}: {self._clean(r['text'])} [{r['frame']}]" for r in self._spread(rows)))
            rows = call("object_events", obj=obj, day=day, start=start, end=end)
            if not rows:
                return out(f"No {obj} seen{self._when(day, start, end)}.")
            seen = {}
            for r in rows:
                seen.setdefault((r["day"], r["what"]), []).append(r)
            return out(f"{len(seen)} different {PLURAL.get(obj, obj + 's') if len(seen) != 1 else obj}{self._when(day, start, end)} ({len(rows)} sightings):\n"
                       + "\n".join(f"• Night {d}: {w} at the {', '.join(sorted({x['zone'] for x in v}))}, {v[0]['time']}"
                                   + (f"-{v[-1]['time']}" if v[-1]["time"] != v[0]["time"] else "") + f" [{v[0]['frame']}]"
                                   for (d, w), v in list(seen.items())[:8]))
        if (zone := next((z for w, z in ZONE_WORDS.items() if w in body), None)):
            rows = call("frames_at_place", zone=zone, day=day, start=start, end=end)
            busy = [r for r in rows if not r["text"].rstrip(".").endswith("nothing moving")]
            if not busy:
                return out(f"Nothing moving at the {self._zn(zone)}{self._when(day, start, end)}. I checked {len(rows)} frame{'s' if len(rows) != 1 else ''} there.")
            return out(f"At the {self._zn(zone)}{self._when(day, start, end)}, {len(busy)} of {len(rows)} frames showed something:\n"
                       + "\n".join(f"• Night {r['day']} {r['time']}: {self._clean(r['text'])} [{r['frame']}]" for r in self._spread(busy)))
        words = " ".join(w for w in re.findall(r"[a-z0-9]+", body) if w not in STOP and len(w) > 2)
        rows = [r for r in call("search_frames", text=words, day=day) if not r["text"].rstrip(".").endswith("nothing moving")] if words else []
        if rows:
            return out(f"Frames that mention \"{words}\":\n" + "\n".join(f"• Night {r['day']} {r['time']} {r['zone']}: {self._clean(r['text'])} [{r['frame']}]" for r in rows[:5]))
        return out("I couldn't find that in tonight's frames. I can answer about what happened, a place (main gate, north fence, "
                   "container yard...), a vehicle or person, a time window, alerts, false alarms, the drone, or what to do next.")

    # ---------- helpers for the offline answers ----------
    def _day(self, d):
        return next((x for x in self.days if x["day"] == d), None)

    def _zn(self, z):
        return self.site["zones"].get(z, {}).get("name", str(z).replace("_", " "))

    @staticmethod
    def _sig(sig):
        if isinstance(sig, dict):
            return " ".join(str(sig[k]) for k in ("color", "make", "model", "label") if sig.get(k))
        return str(sig)

    @staticmethod
    def _window(body):
        times = [f"{int(h):02d}:{mm}" for h, mm in re.findall(r"\b(\d{1,2}):(\d{2})\b", body)]
        if len(times) >= 2:
            return times[0], times[1]
        if "after midnight" in body:
            return "00:00", "05:59"
        if re.search(r"\b(after hours|at night|overnight)\b", body):
            return "20:00", "05:59"
        if times and re.search(r"\b(after|since|from)\s+\d", body):
            return times[0], "05:59"
        if times and re.search(r"\b(before|until|till)\s+\d", body):
            return "06:00", times[0]
        return "", ""

    @staticmethod
    def _when(day, start, end):
        w = f" on night {day}" if day else ""
        if start and end:
            w += f" between {start} and {end}"
        return w

    @staticmethod
    def _mentions(text, obj):
        words = {"person": r"person|people|man|woman|men|guard|someone|figure", "vehicle": r"truck|car|van|pickup|suv|scooter|motorcycle|bike|hatchback|lorry|forklift",
                 "truck": r"truck|pickup|lorry", "car": r"\bcar|hatchback|suv", "dog": r"dog", "animal": r"dog|cat|cow|goat|monkey|animal",
                 "bike": r"bike|motorcycle|scooter", "motorcycle": r"motorcycle|bike"}
        return re.search(words.get(obj, obj), text.lower()) is not None

    @staticmethod
    def _clean(text):
        return re.sub(r"^(IR night view(, spotlight on)?|Daylight): [^.]+\.\s*", "", text).rstrip(".") or text

    @staticmethod
    def _spread(rows, n=6):
        """Pick up to n rows that skip repeats of the same description, so long stays read as one line."""
        out, last = [], None
        for r in rows:
            c = Analyst._clean(r["text"])
            if c != last:
                out.append(r)
                last = c
        return out[:n]

    def _one_liner(self, D):
        return re.sub(r"^Day \d+:\s*", f"Night {D['day']}: ", D.get("summary") or one_sentence_summary(D)[0]) if D else ""

    def _summary(self, D, call):
        if not D:
            return "No night loaded."
        rows = call("list_alerts", day=D["day"], min_severity="WARNING")
        alerts = {a["id"]: a for a in D["alerts"]}
        real = [i for i in D["incidents"] if i.get("verdict") == "confirmed"]
        fa = [i for i in D["incidents"] if i.get("verdict") == "false_alarm"]
        st = D["stats"]
        lines = [self._one_liner(D),
                 f"The drone took {st['looks']} looks, {st['rechecks']} of them second looks, and played {st['talkdowns']} speaker warnings."]
        if real:
            lines.append("Real incidents:")
            for i in sorted(real, key=lambda i: i["start"]):
                a = alerts[i["alerts"][-1]]
                lines.append(f"• {a['time']} {a['severity'].lower()}: {a['message']} [{a['evidence'][0]}]")
        if fa:
            lines.append(f"{len(fa)} false alarm{'s' if len(fa) != 1 else ''} (" + "; ".join(sorted({(i.get('note') or '').rstrip('.') for i in fa})) + ").")
        if not rows:
            lines.append("No warnings.")
        return "\n".join(lines)

    def _explain_incident(self, inc_id, call):
        D = self._day(int(inc_id[1]))
        inc = next((i for i in (D or {}).get("incidents", []) if i["id"] == inc_id), None)
        if not inc:
            return f"I don't have incident {inc_id}."
        call("list_alerts", day=D["day"], min_severity="INFO")
        alerts = {a["id"]: a for a in D["alerts"]}
        al = [alerts[x] for x in inc["alerts"]]
        acts = [a for a in D["actions"] if a["incident_id"] == inc_id]
        lines = [f"{inc_id}, {self._zn(inc['zone'])}, from {fmt(inc['start'])}:"]
        for k, a in enumerate(al):
            lines.append(f"• {a['time']} {'escalated to ' if k else ''}{a['severity'].lower()} (rule {a['rule']}, {a['rule_name'].lower()}): {a['message']} [{a['evidence'][0]}]")
        for a in acts:
            lines.append(f"• {a['time']} {ACT_TEXT.get(a['kind'], a['kind'])}" + (f", approved by the operator at {a['approved_at']}" if a["needs_approval"] else ", done automatically"))
        if al:
            lines.append(f"My recommendation: {al[-1]['recommendation']}")
        if inc.get("verdict"):
            lines.append(f"Morning verdict: {'real' if inc['verdict'] == 'confirmed' else 'false alarm'}" + (f", \"{inc['note']}\"" if inc.get("note") else "") + ".")
        return "\n".join(lines)

    def _drone_status(self, D, now_t, calls):
        if not D:
            return "No night loaded."
        calls.append({"tool": "telemetry", "args": {"day": D["day"], "time": fmt(now_t) if now_t else "end of night"}})
        frames = [f for f in D["frames"] if now_t is None or f["t"] <= now_t]
        st = D["stats"]
        if not frames:
            return "The drone hasn't flown yet tonight. It's on the dock, charged."
        f = frames[-1]
        flying = now_t is not None and now_t - f["t"] < 60
        where = f"flying a {'second look' if f['mode'] == 'recheck' else 'patrol'} over the {f['zone_name']}" if flying else f"on the dock (last frame {f['time'][:5]} at the {f['zone_name']})"
        safety = [a for a in D["alerts"] if a["kind"] == "drone_safety" and (now_t is None or a["t"] <= now_t)]
        return (f"Drone 1 is {where}. Battery {f['battery']}%, wind {f['wind']} m/s, height {round(f['alt'])} m [{f['id']}].\n"
                f"Night {D['day']} so far: {len(frames)} looks, {sum(1 for x in frames if x['mode'] == 'recheck')} second looks"
                + (f", {st['aborted_patrols']} patrols cancelled" if st.get("aborted_patrols") else "") + ".\n"
                + ("Safety: " + "; ".join(a["message"] for a in safety[-2:]) if safety else "No battery or wind problems."))

    def _what_to_do(self, D, now_t, call):
        if D and now_t is not None:
            open_ = [a for a in D["alerts"] if a["severity"] != "INFO" and now_t - 3600 < a["t"] <= now_t]
            if open_:
                a = max(open_, key=lambda a: (["INFO", "WARNING", "CRITICAL", "EMERGENCY"].index(a["severity"]), a["t"]))
                call("list_alerts", day=D["day"], min_severity="WARNING")
                return f"Right now the most serious open alert is {a['time']} {a['severity'].lower()}: {a['message']} [{a['evidence'][0]}]\nDo this: {a['recommendation']}"
        recs = patrol_recommendations(self.days, self.site) if self.days else []
        calls_txt = "\n".join(f"• {r['text']}" for r in recs[:3])
        return ("Nothing needs you right now." if now_t is not None else "Based on the confirmed incidents so far:") + ("\nFor the next patrols:\n" + calls_txt if calls_txt else "")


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
