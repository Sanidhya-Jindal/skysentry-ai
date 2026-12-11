"""Behaviour tests. Run: python -m pytest -q"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from skysentry.perception import parse_frame  # noqa: E402
from skysentry.pipeline import Config, DayRun  # noqa: E402
from skysentry.memory import SiteMemory  # noqa: E402
from skysentry.rules import load_rules  # noqa: E402
from skysentry.runner import run_days, load_site, load_day, SCEN  # noqa: E402
from skysentry.telemetry import to_srt, parse_srt_block, nearest_zone, xy_to_latlon  # noqa: E402
from skysentry.timeutil import parse_hhmm  # noqa: E402
from skysentry.index import FrameIndex  # noqa: E402
from skysentry.agent import Analyst  # noqa: E402


@pytest.fixture(scope="module")
def days():
    out, mem = run_days(Config(), days=(1, 2, 3))
    return {r["day"]: r for r in out}


def run_custom(scenario, cfg=None):
    site = load_site()
    cfg = cfg or Config()
    rules = load_rules(os.path.join(SCEN, "rules.yaml"), cfg.loiter_min)
    return DayRun(scenario, site, rules, SiteMemory(site), cfg).run()


def mini(actors, fixtures=None, objects=None, weather=None, events=None):
    return {"day": 9, "date": "2026-12-20", "style": "clean", "weather": weather or [{"from": "06:00", "wind": 3}],
            "drone_events": events or [], "fixtures": fixtures or [], "objects": objects or [], "actors": actors}


# ---------- the brief's own examples ----------
def test_truck_logged_correctly(days):
    logs = [l["text"] for l in days[1]["logs"]]
    assert "Blue Ford F150 spotted at loading bay, 09:32." in logs


def test_truck_entered_twice(days):
    msgs = [a["message"] for a in days[1]["alerts"] if a["kind"] == "repeat_vehicle"]
    assert any(m.startswith("Blue Ford F150 entered twice today") for m in msgs)


def test_alert_raised_at_midnight(days):
    a = [a for a in days[1]["alerts"] if a["kind"] == "loitering" and a["zone"] == "main_gate" and "hoodie" in a["message"]]
    assert a and a[0]["time"] == "00:05" and a[0]["severity"] == "WARNING"
    assert a[0]["message"] == "Person in dark hoodie loitering at main gate, 00:05."


def test_index_query_by_object_and_time(tmp_path, days):
    ix = FrameIndex(str(tmp_path / "ix.db"))
    ix.add_day(days[1])
    trucks = ix.events_by_object("truck", day=1)
    assert {"pickup truck", "container truck"} <= {t["label"] for t in trucks}
    night = ix.frames_by_time(1, "23:55", "00:10", zone="main_gate")
    assert any("hoodie" in f["text"] for f in night)


# ---------- memory and context ----------
def test_same_person_linked_across_incidents(days):
    crit = [a for a in days[1]["alerts"] if a["severity"] == "CRITICAL"][0]
    assert "Same person as incident" in crit["message"]


def test_parked_cars_not_double_counted_when_patrols_skip(days):
    # day 2 skips two patrols for wind; the parked manager's car must still be one visit
    car = [e for e in days[2]["entities"] if e["name"] == "White Tata Nexon"][0]
    assert len(car["visits"]) == 1


def test_known_car_never_alerts(days):
    for d in days.values():
        assert not any("Nexon" in a["message"] for a in d["alerts"] if a["severity"] != "INFO")


# ---------- second looks, talk-down, learning ----------
def test_dog_resolved_by_second_look_not_alerted(days):
    assert not any(a["zone"] == "east_fence" for a in days[1]["alerts"])
    rechecks = [f for f in days[1]["frames"] if f["zone"] == "east_fence" and f["mode"] == "recheck"]
    assert rechecks and "dog" in rechecks[0]["text"]


def test_without_second_look_dog_becomes_false_alarm():
    out, _ = run_days(Config(verification=False), days=(1,))
    assert any(a["kind"] == "unidentified" and a["zone"] == "east_fence" for a in out[0]["alerts"])


def test_talk_down_makes_loiterer_leave(days):
    acts = [a for a in days[1]["actions"] if a["kind"] == "talk_down" and a["zone"] == "main_gate" and a["time"] == "00:05"]
    assert acts and acts[0]["needs_approval"]
    later = [f for f in days[1]["frames"] if f["zone"] == "main_gate" and parse_hhmm("00:10") < f["t"] < parse_hhmm("00:45")]
    assert later and all("hoodie" not in f["text"] for f in later)


def test_operator_feedback_removes_repeat_false_alarms(days):
    assert days[1]["score"]["false_alarms"] > 0
    assert days[2]["score"]["false_alarms"] == 0
    learned = " ".join(x["learned"] for x in days[2]["site_memory_before"]["learned_log"])
    assert "night guard" in learned and "22:00-23:30" in learned


def test_feedback_learns_each_lesson_once(days):
    # the guard trips four rules on night 1; memory should hold one "known person", not four
    mem = days[3]["site_memory_after"]
    assert [p["garment"] for p in mem["known_people"]] == ["hi-vis vest"]
    assert len(mem["schedules"]) == 1
    lessons = [x["learned"] for x in mem["learned_log"]]
    assert len(lessons) == len(set(lessons)) == 2
    # every false-alarm verdict still says what it taught
    assert all(v["learned"] for v in days[1]["verdicts"] if v["verdict"] == "false_alarm")


def test_feedback_never_silences_critical():
    # a 'known' guard climbing the fence must still be CRITICAL
    sc = mini([{"id": "g", "kind": "person", "attrs": {"clothing": "hi-vis vest"},
                "path": [{"from": "01:30", "to": "01:50", "zone": "north_fence", "action": "climbing over the fence"}]}])
    site = load_site()
    mem = SiteMemory(site)
    mem.known_people.append({"garment": "hi-vis vest", "role": "night guard"})
    rules = load_rules(os.path.join(SCEN, "rules.yaml"))
    res = DayRun(sc, site, rules, mem, Config()).run()
    assert any(a["severity"] == "CRITICAL" for a in res["alerts"])


def test_delivery_outside_learned_window_still_alerts(days):
    a = [a for a in days[3]["alerts"] if a["kind"] == "after_hours_vehicle" and a["zone"] == "loading_bay"]
    assert a and a[0]["time"] == "00:02"


# ---------- emergencies and dynamic inputs ----------
def test_smoke_is_emergency(days):
    a = [a for a in days[2]["alerts"] if a["kind"] == "fire_smoke"]
    assert a and a[0]["severity"] == "EMERGENCY" and "fire brigade" in a[0]["recommendation"]


def test_high_wind_aborts_patrol(days):
    assert days[2]["stats"]["aborted_patrols"] >= 1
    assert any(a["kind"] == "drone_safety" and "Wind" in a["message"] for a in days[2]["alerts"])


def test_battery_fault_returns_to_dock(days):
    a = [a for a in days[3]["alerts"] if a["kind"] == "drone_safety"]
    assert a and "returning to dock" in a[0]["message"]


def test_new_scenario_fire_at_gate_daytime():
    sc = mini([{"id": "f", "kind": "hazard", "attrs": {"label": "fire"},
                "path": [{"from": "12:00", "to": "12:40", "zone": "loading_bay", "action": "spreading near pallets"}]}])
    res = run_custom(sc)
    assert [a["severity"] for a in res["alerts"]] == ["EMERGENCY"]


def test_empty_night_produces_no_alerts():
    assert run_custom(mini([]))["alerts"] == []


# ---------- perception and telemetry ----------
@pytest.mark.parametrize("text,kind,label,action", [
    ("IR night view: main gate. man wearing black hooded top hanging around outside the gate.", "person", "person", "lingering"),
    ("day: loading bay. blue Ford F-150 pick-up stationary (plate MH14 GT 2231).", "vehicle", "pickup truck", "parked"),
    ("IR night view: south fence. someone in dark jacket kneeling at the fence, caryring cutters.", "person", "person", "crouching"),
    ("IR night view: east fence. blurry heat blob moving low along the fence.", "unclear", "unclear shape", "moving"),
])
def test_parser_handles_messy_wording(text, kind, label, action):
    d = parse_frame(text)["detections"][0]
    assert (d.kind, d.label, d.action) == (kind, label, action)


def test_garment_synonyms_match():
    a = parse_frame("IR night view: gate. person in hi-vis vest walking.")["detections"][0]
    b = parse_frame("IR night view: gate. man wearing reflective jacket walking.")["detections"][0]
    assert a.attrs["garment"] == b.attrs["garment"] == "hi-vis vest"


def test_srt_round_trip_gives_zone():
    site = load_site()
    lat, lon = xy_to_latlon(site["origin"], 160, 0)
    block = to_srt(5, "2026-12-08", parse_hhmm("03:04"), lat, lon, 40, 600, 80, 3, True)
    r = parse_srt_block(block)
    assert nearest_zone(site, r["latitude"], r["longitude"])[0] == "east_fence"
    assert r["rel_alt"] == 40.0 and r["frame_no"] == 5


# ---------- scoring and Q&A ----------
def test_scores_match_answer_key(days):
    for d in days.values():
        assert d["score"]["recall"] == 1.0


def test_offline_qa_cites_frames(tmp_path, days):
    ix = FrameIndex(str(tmp_path / "ix.db"))
    for d in days.values():
        ix.add_day(d)
    a = Analyst(ix, load_site())
    r = a.ask("What changed at the north fence?")
    assert "[D1-" in r["answer"] and "Ladder" in r["answer"]
    r = a.ask("show all truck events on day 1")
    assert "F150" in r["answer"]


def test_offline_qa_handles_chat_and_context(tmp_path, days, monkeypatch):
    monkeypatch.setattr("skysentry.llm.available", lambda: False)
    ix = FrameIndex(str(tmp_path / "ix.db"))
    for d in days.values():
        ix.add_day(d)
    a = Analyst(ix, load_site(), [days[k] for k in sorted(days)])
    assert "SkySentry" in a.ask("hi (night 1, now 01:34)")["answer"]          # small talk is not a frame search
    assert "Night 2" in a.ask("what happened tonight (night 2)")["answer"]     # "night N" picks the night
    r = a.ask("what should I do now (night 1, now 01:36)")["answer"]           # the open alert at that moment
    assert "north fence" in r and "police" in r.lower()
    r = a.ask("why was this raised? (about incident I1-06, night 1)")["answer"]
    assert "R01" in r and "Morning verdict: real" in r


def test_operator_look_flies_through_the_agent():
    from fastapi.testclient import TestClient
    from api.main import app
    c = TestClient(app)
    r = c.post("/api/command", json={"day": 1, "time": "00:06:00", "zone": "main_gate", "command": "hold"}).json()
    texts = [f["text"] for f in r["frames"]]
    assert len(texts) == 3 and "hoodie" in texts[0] and "hoodie" not in texts[-1]   # the warning at 00:05 made him leave
    assert all(f["id"].endswith("-OP") for f in r["frames"]) and any(m["from"] == "watcher" for m in r["trace"])
