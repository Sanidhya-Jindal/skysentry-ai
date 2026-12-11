"""Scoring against the answer key, and the simulated operator's morning feedback.

An expected alert is found if an alert of an allowed kind, in an allowed zone, at or above the expected
severity, is raised inside the expected time window. A false alarm is an incident at WARNING or above
that matches no expected alert. Extra incidents that match an already-found alert count as duplicates.
"""
from .rules import SEV
from .timeutil import parse_hhmm, fmt


def _alert_matches(a, exp):
    zones = exp["zone"]
    zone_ok = zones == "any" or a["zone"] in zones
    return (a["kind"] in exp["kind"] and zone_ok and SEV.index(a["severity"]) >= SEV.index(exp["severity"])
            and parse_hhmm(exp["from"]) <= a["t"] <= parse_hhmm(exp["to"]))


def score_day(result, scenario):
    expected = scenario["truth"]["alerts"]
    must_not = scenario["truth"].get("must_not", [])
    alerts = {a["id"]: a for a in result["alerts"]}
    found, delays = {}, []
    for exp in expected:
        hits = [a for a in result["alerts"] if _alert_matches(a, exp)]
        if hits:
            first = min(hits, key=lambda a: a["t"])
            found[exp["id"]] = first
            delays.append((first["t"] - parse_hhmm(exp["from"])) / 60)
    tp, fp, dup, fps = 0, 0, 0, []
    matched_expected = set()
    for inc in result["incidents"]:
        if SEV.index(inc["severity"]) < SEV.index("WARNING"):
            continue
        hit_exp = [e["id"] for e in expected for aid in inc["alerts"] if _alert_matches(alerts[aid], e)]
        if hit_exp:
            if set(hit_exp) <= matched_expected:
                dup += 1
            else:
                tp += 1
                matched_expected |= set(hit_exp)
        else:
            fp += 1
            first = alerts[inc["alerts"][0]]
            reason = next((m["note"] for m in must_not
                           if (inc["zone"] in (m["zone"] if isinstance(m["zone"], list) else [m["zone"]]))
                           and parse_hhmm(m["from"]) <= inc["start"] <= parse_hhmm(m["to"])), "not in the answer key")
            fps.append({"incident": inc["id"], "time": fmt(inc["start"]), "message": first["message"], "reason": reason})
    n_exp = len(expected)
    recall = len(found) / n_exp if n_exp else 1.0
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    return {"day": result["day"], "expected": n_exp, "found": len(found), "missed": [e["id"] for e in expected if e["id"] not in found],
            "false_alarms": fp, "duplicates": dup, "precision": round(precision, 3), "recall": round(recall, 3),
            "f1": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
            "mean_minutes_to_alert": round(sum(delays) / len(delays), 1) if delays else None,
            "found_detail": {k: {"alert": v["id"], "time": v["time"], "message": v["message"]} for k, v in found.items()},
            "false_alarm_detail": fps}


def operator_feedback(result, scenario, world_actors, site_memory, apply=True):
    """Simulated operator, next morning: marks each WARNING+ incident confirmed or false alarm.
    False alarms caused by an actor with a `feedback` field teach the site memory something."""
    expected = scenario["truth"]["alerts"]
    alerts = {a["id"]: a for a in result["alerts"]}
    frames = {f["id"]: f for f in result["frames"]}
    entities = {e["id"]: e for e in result["entities"]}
    actor_fb = {a.id: a.feedback for a in world_actors if a.feedback}
    verdicts = []
    for inc in result["incidents"]:
        if SEV.index(inc["severity"]) < SEV.index("WARNING") or inc["kind"] == "drone_safety":
            continue
        real = any(_alert_matches(alerts[aid], e) for e in expected for aid in inc["alerts"])
        if real:
            inc["verdict"] = "confirmed"
            verdicts.append({"incident": inc["id"], "verdict": "confirmed", "note": "Real incident."})
            continue
        fb = None
        for fid in inc["evidence"]:
            for aid in frames[fid]["truth_actors"]:
                if aid in actor_fb:
                    fb = actor_fb[aid]
                    break
            if fb:
                break
        inc["verdict"] = "false_alarm"
        inc["note"] = fb["note"] if fb else "Operator marked it a false alarm."
        v = {"incident": inc["id"], "verdict": "false_alarm", "note": inc["note"], "learned": None}
        ent = entities.get(inc["entity_id"]) if inc["entity_id"] else None
        if fb and apply:
            # Several false alarms can teach the same lesson (the guard trips four rules in one night).
            # Each verdict still names the lesson; site memory and its log store it once.
            new = False
            if fb["learn"] == "known_person" and ent and ent["attrs"].get("garment"):
                g = ent["attrs"]["garment"]
                v["learned"] = f"Known person: anyone in a {g} is the {fb.get('role')}"
                if not any(p.get("garment") == g for p in site_memory.known_people):
                    site_memory.known_people.append({"garment": g, "role": fb.get("role"),
                                                     "learned_day": result["day"], "note": fb["note"]})
                    new = True
            elif fb["learn"] == "schedule" and ent:
                sig = {k: (ent["label"] if k == "label" else ent["attrs"].get(k)) for k in ("label", "color", "make", "model")}
                v["learned"] = f"Schedule: {' '.join(x for x in sig.values() if x)} expected {fb['from']}-{fb['to']}"
                if not any(s["signature"] == sig and s["from"] == fb["from"] and s["to"] == fb["to"] for s in site_memory.schedules):
                    site_memory.schedules.append({"signature": sig, "from": fb["from"], "to": fb["to"],
                                                  "learned_day": result["day"], "note": fb["note"]})
                    new = True
            elif fb["learn"] == "zone_animals":
                v["learned"] = f"Zone note for {inc['zone']}: {fb['note']}"
                if site_memory.zone_notes.get(inc["zone"]) != fb["note"]:
                    site_memory.zone_notes[inc["zone"]] = fb["note"]
                    new = True
            if new:
                site_memory.learned_log.append({"day": result["day"], "incident": inc["id"], "learned": v["learned"]})
        verdicts.append(v)
    return verdicts
