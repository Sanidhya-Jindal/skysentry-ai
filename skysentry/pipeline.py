"""One watch day, end to end.

Three roles hand work to each other, and every hand-off is written to the trace:
  Watcher    - reads each frame (text description + DJI telemetry) into structured detections
  Analyst    - memory, change detection, rules -> incidents and alerts with recommendations
  Dispatcher - decides what the drone does next (second look, hover, return to dock) and asks
               the operator before anything that affects people (speaker warning, calling police)
The simulated operator approves requests during the night and gives verdicts the next morning.
"""
import heapq
import os
import random
from dataclasses import dataclass

from . import perception
from .changes import ChangeTracker
from .memory import Memory, SiteMemory
from .rules import IncidentManager, load_rules, matches, SEV
from .telemetry import xy_to_latlon, to_srt, parse_srt_block, nearest_zone
from .timeutil import DAY_START, DAY_END, fmt, fmt_s, is_after_hours, hour_of
from .world import World

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENTITY_KINDS = ("person", "vehicle", "animal", "hazard", "object")


@dataclass
class Config:
    verification: bool = True      # second looks before alerting / to measure dwell
    memory: bool = True            # entity memory across frames
    feedback: bool = True          # learn from operator verdicts of earlier days
    loiter_min: float = 5.0        # minutes on the spot before 'loitering'
    recheck_min: float = 5.0       # delay of a dwell-check second look
    unclear_recheck_min: float = 2.0
    perceiver: str = "parser"      # parser | gemini

    def label(self):
        return (f"verify={'on' if self.verification else 'off'} memory={'on' if self.memory else 'off'} "
                f"feedback={'on' if self.feedback else 'off'} loiter={self.loiter_min:g}m")


TALKDOWN = "Attention. This is a private site under video surveillance. You are being recorded. Please leave the {zone} area now."


class DayRun:
    def __init__(self, scenario, site, rules, site_memory: SiteMemory, cfg: Config):
        self.sc, self.site, self.cfg = scenario, site, cfg
        self.day = scenario["day"]
        self.world = World(scenario, site)
        self.rules = rules
        self.sitemem = site_memory
        self.memory = Memory(site_memory, self.day, enabled=cfg.memory)
        self.inc = IncidentManager(self.day)
        self.changes = ChangeTracker()
        self.frames, self.detections, self.logs, self.change_log, self.actions, self.trace = [], [], [], [], [], []
        self.rng = random.Random(self.day)
        self._seq = 0
        self.rechecks_by_zone = {}
        self.stats = {"looks": 0, "rechecks": 0, "talkdowns": 0, "aborted_patrols": 0, "llm_calls": 0}

    # ---------------- helpers ----------------
    def _t(self, t, sender, receiver, kind, content):
        self.trace.append({"day": self.day, "t": t, "time": fmt_s(t), "from": sender, "to": receiver,
                           "kind": kind, "content": content})

    def _push(self, heap, t, prio, ev):
        self._seq += 1
        heapq.heappush(heap, (t, prio, self._seq, ev))

    def zname(self, z):
        return self.site["zones"][z]["name"]

    # ---------------- main loop ----------------
    def run(self):
        route = self.site["patrol"]["route"]
        step = self.site["patrol"]["seconds_per_waypoint"]
        heap = []
        for i, T in enumerate(range(DAY_START, DAY_END, self.site["patrol"]["every_min"] * 60)):
            self._push(heap, T, 0, {"type": "patrol_start", "patrol": i})
        self.clock, self.airborne, self.docked_since, self.battery = DAY_START, False, DAY_START - 3600, 100.0
        self.aborted, self.active_patrol, self.last_look_t = set(), None, DAY_START
        self.heap = heap
        while heap:
            st, prio, _, ev = heapq.heappop(heap)
            if st >= DAY_END:
                continue
            if ev["type"] == "patrol_start":
                self._patrol_start(st, ev["patrol"], route, step)
            elif ev["type"] == "land":
                if ev.get("patrol") is not None and ev["patrol"] in self.aborted:
                    continue
                if ev.get("patrol") is not None and ev["patrol"] != self.active_patrol:
                    continue
                if self.airborne:
                    self.clock = max(st, self.clock) + step
                    self.airborne, self.docked_since, self.active_patrol = False, self.clock, None
                    self._t(self.clock, "drone", "dispatcher", "status", f"Landed in dock, battery {self.battery:.0f}%")
            elif ev["type"] == "look":
                if ev.get("patrol") is not None and ev["patrol"] in self.aborted:
                    continue
                self._do_look(st, ev, step)
        return self.results()

    def _patrol_start(self, st, pid, route, step):
        t = max(st, self.clock)
        if not self.airborne and t - self.docked_since >= 20 * 60:
            self.battery = 100.0
        wind = self.world.wind(t)
        if wind > 12:
            self.aborted.add(pid)
            self.stats["aborted_patrols"] += 1
            self._safety(t, "R16", wind=wind)
            self._t(t, "dispatcher", "drone", "command", f"Patrol {pid} cancelled: wind {wind} m/s is above the 12 m/s limit.")
            return
        if self.battery < 35:
            self.aborted.add(pid)
            self._t(t, "dispatcher", "drone", "command", f"Patrol {pid} skipped: battery {self.battery:.0f}% still charging.")
            return
        self.active_patrol, self.airborne = pid, True
        self._t(t, "dispatcher", "drone", "command", f"Start patrol {pid}: {len(route)} waypoints at {self.site['patrol']['altitude_m']} m.")
        for i, z in enumerate(route):
            self._push(self.heap, t + step * (i + 1), 2, {"type": "look", "zone": z, "mode": "patrol", "patrol": pid,
                                                          "alt": self.site["patrol"]["altitude_m"], "spotlight": False})
        self._push(self.heap, t + step * (len(route) + 1), 2, {"type": "land", "patrol": pid})

    def _do_look(self, st, ev, step):
        standalone = not self.airborne
        if standalone:
            if self.battery < 30:
                self._t(st, "dispatcher", "analyst", "status", f"Second look at {self.zname(ev['zone'])} skipped: battery {self.battery:.0f}%.")
                return
            t = max(st, self.clock) + step          # take off and fly there
            self.airborne = True
        else:
            t = max(st, self.clock + step)
        self.clock = t
        e = self.world.battery_event(self.last_look_t, t)
        if e:
            self.battery = float(e["battery"])
        self.last_look_t = t
        self.battery -= 2.5 if self.world.wind(t) > 8 else 1.5
        self._look(t, ev)
        if self.battery < 25:
            self._safety(t, "R15", battery=round(self.battery))
            if self.active_patrol is not None:
                self.aborted.add(self.active_patrol)
                self.stats["aborted_patrols"] += 1
            self._t(t, "dispatcher", "drone", "command", "Return to dock now: battery below 25%.")
            self.airborne, self.active_patrol = False, None
            self.clock = self.docked_since = t + 60
            return
        if standalone and self.active_patrol is None:
            self._push(self.heap, t + 1, 3, {"type": "land", "patrol": None})

    # ---------------- one frame ----------------
    def _look(self, t, ev):
        zone, alt = ev["zone"], ev["alt"]
        z = self.site["zones"][zone]
        night = self.world.is_night(t)
        spotlight = bool(ev.get("spotlight")) and night
        text, truth = self.world.describe(t, zone, alt, spotlight)
        jx, jy = self.rng.uniform(-3, 3), self.rng.uniform(-3, 3)
        lat, lon = xy_to_latlon(self.site["origin"], z["x"] + jx, z["y"] + jy)
        n = len(self.frames) + 1
        fid = f"D{self.day}-{n:04d}"
        wind = self.world.wind(t)
        srt = to_srt(n, self.sc["date"], t, lat, lon, alt, self.site["origin"]["ground_alt_m"] + alt,
                     max(self.battery, 0), wind, night)
        tel = parse_srt_block(srt)                                # read it back like a real SRT feed
        gps_zone, _ = nearest_zone(self.site, tel["latitude"], tel["longitude"])
        assert gps_zone == zone, (gps_zone, zone)
        self.stats["looks"] += 1
        if ev["mode"] == "recheck":
            self.stats["rechecks"] += 1
        frame = {"id": fid, "day": self.day, "n": n, "t": t, "time": fmt_s(t), "zone": gps_zone, "zone_name": z["name"],
                 "mode": ev["mode"], "reason": ev.get("reason"), "text": text, "lat": tel["latitude"],
                 "lon": tel["longitude"], "alt": tel["rel_alt"], "battery": round(max(self.battery, 0)),
                 "wind": wind, "night": night, "spotlight": spotlight, "srt": srt, "truth_actors": truth}
        self.frames.append(frame)
        self._analyze(frame)

    def _analyze(self, frame):
        """Watcher -> Analyst -> Dispatcher for one frame (also used to replay stored frames)."""
        t, fid, gps_zone, text = frame["t"], frame["id"], frame["zone"], frame["text"]
        z = self.site["zones"][gps_zone]
        night, spotlight, wind, alt = frame["night"], frame["spotlight"], frame["wind"], frame["alt"]
        self._t(t, "drone", "watcher", "frame", f"{fid} · {z['name']} · {frame['mode']} · {alt:g} m · \"{text}\"")

        # ---- Watcher ----
        parsed = self._perceive(text)
        dets = parsed["detections"]
        self._t(t, "watcher", "analyst", "detections",
                "; ".join(f"{d.kind}:{d.label}" + (f" ({d.attrs.get('clothing_raw') or d.attrs.get('color', '')})" if d.attrs else "")
                          + (f" [{d.action}]" if d.action else "") + (f" state={d.state}" if d.kind == 'fixture' else "")
                          for d in dets) or "nothing")

        # ---- Analyst: memory ----
        obs, seen = [], set()
        for d in dets:
            if d.kind in ENTITY_KINDS:
                o = self.memory.observe(d, gps_zone, t, fid)
                obs.append(o)
                seen.add(o.entity.id)
        self.memory.mark_absences(gps_zone, t, seen)
        for o in obs:
            self.detections.append({"frame_id": fid, "day": self.day, "t": t, "zone": gps_zone, "kind": o.det.kind,
                                    "label": o.det.label, "entity_id": o.entity.id, "name": o.entity.name,
                                    "attrs": o.det.attrs, "action": o.det.action, "carrying": o.det.carrying})
            if o.new_visit and o.entity.kind in ("vehicle", "person", "animal", "hazard"):
                v = len(o.entity.visits)
                extra = f" (visit {v} today)" if v > 1 else ""
                known = f" [{o.entity.role}]" if o.entity.known and o.entity.role else ""
                self.logs.append({"day": self.day, "t": t, "time": fmt(t), "frame_id": fid, "entity_id": o.entity.id,
                                  "text": f"{o.entity.name}{known} spotted at {z['name']}{extra}, {fmt(t)}."})
        for d in dets:
            if d.kind in ("fixture", "unclear"):
                self.detections.append({"frame_id": fid, "day": self.day, "t": t, "zone": gps_zone, "kind": d.kind,
                                        "label": d.label, "entity_id": None, "name": d.label, "attrs": {},
                                        "action": d.action, "carrying": None, "state": d.state})

        # ---- Analyst: what changed since the last look here ----
        snap = ChangeTracker.snapshot(dets, obs)
        for c in self.changes.compare(gps_zone, t, snap, z["name"]):
            c.update({"day": self.day, "time": fmt(t), "frame_id": fid})
            self.change_log.append(c)
            self._t(t, "analyst", "analyst", "change", c["text"])

        # ---- Analyst: rules ----
        base = {"t": t, "zone": gps_zone, "zone_name": z["name"], "zone_kind": z["kind"], "night": night,
                "after_hours": is_after_hours(t), "spotlight": spotlight, "wind": wind, "battery": frame.get("battery", 100),
                "after_close_grace": hour_of(t) >= 20.25 or hour_of(t) < 6}
        items = []
        for o in obs:
            e = o.entity
            sched = bool(self.sitemem.vehicle_scheduled(e.attrs, e.label, t)) if (e.kind == "vehicle" and self.cfg.memory) else False
            ctx = dict(base, kind=e.kind, label=e.label, action=o.det.action, carrying=o.det.carrying,
                       dwell_min=o.dwell_min, known=e.known if self.cfg.memory else False, scheduled=sched,
                       new_visit=o.new_visit, visits_today=len(e.visits), who=e.name)
            if not self.cfg.memory and o.det.action in ("lingering", "crouching"):
                ctx["dwell_min"] = self.cfg.loiter_min     # no memory: judge one frame alone
            items.append((ctx, o.entity, o))
        for d in dets:
            if d.kind == "fixture":
                items.append((dict(base, kind="fixture", label=d.label, state=d.state, who=d.label), None, None))
            elif d.kind == "unclear":
                items.append((dict(base, kind="unclear", label="unclear", who="unidentified shape"), None, None))
        for ctx, ent, o in items:
            hit = None
            for r in self.rules:
                if matches(r["when"], ctx) and (hit is None or SEV.index(r["severity"]) > SEV.index(hit["severity"])):
                    hit = r
            if hit is None:
                if ctx["kind"] == "animal" and ctx["night"]:
                    self._t(t, "analyst", "dispatcher", "note", f"{ent.name} at {z['name']}: animal, no alert.")
                continue
            if hit.get("needs_verification") and self.cfg.verification and not spotlight:
                self._t(t, "analyst", "dispatcher", "request",
                        f"{hit['name']} at {z['name']}: not sure what it is from {alt} m. Need a closer look before alerting.")
                self._recheck(t, gps_zone, self.cfg.unclear_recheck_min, "closer look at unclear shape")
                continue
            alert = self.inc.apply(hit, ctx, fid, ent)
            if alert:
                self._t(t, "analyst", "operator", "alert", f"{alert['severity']}: {alert['message']}")
                self._dispatch(t, hit, alert, gps_zone, ent)

    def replay(self, frames, upto_t):
        """Rebuild memory from stored frames before `upto_t` (no drone, no second looks)."""
        self.heap = []
        for f in frames:
            if f["t"] < upto_t:
                self.frames.append(f)
                self._analyze(f)

    def _perceive(self, text):
        if self.cfg.perceiver == "gemini":
            from .llm import parse_frame_llm
            self.stats["llm_calls"] += 1
            out = parse_frame_llm(text)
            if out is not None:
                return out
        return perception.parse_frame(text)

    # ---------------- Dispatcher ----------------
    def _recheck(self, t, zone, delay_min, reason):
        key = (zone, int(t // 1800))
        if self.rechecks_by_zone.get(key, 0) >= 3:
            self._t(t, "dispatcher", "analyst", "status", f"No more second looks at {self.zname(zone)} this half hour (limit 3).")
            return
        self.rechecks_by_zone[key] = self.rechecks_by_zone.get(key, 0) + 1
        at = t + delay_min * 60
        self._push(self.heap, at, 1, {"type": "look", "zone": zone, "mode": "recheck", "patrol": None,
                                      "alt": self.site["patrol"]["recheck_altitude_m"], "spotlight": True, "reason": reason})
        self._t(t, "dispatcher", "drone", "command",
                f"Second look at {self.zname(zone)} at {fmt_s(at)}: {self.site['patrol']['recheck_altitude_m']} m, spotlight on ({reason}).")

    def _action(self, t, kind, zone, text, needs_approval, incident_id):
        a = {"day": self.day, "t": t, "time": fmt(t), "kind": kind, "zone": zone, "text": text,
             "needs_approval": needs_approval, "status": "auto" if not needs_approval else "approved",
             "approved_at": fmt(t + 30) if needs_approval else None, "incident_id": incident_id}
        self.actions.append(a)
        inc = self.inc.get(incident_id)
        if inc:
            inc.actions.append(f"{fmt(t)} {kind}: {text}")
        return a

    def _dispatch(self, t, rule, alert, zone, ent):
        kind, sev = rule["kind"], rule["severity"]
        if kind == "watch":
            if self.cfg.verification:
                self._t(t, "analyst", "dispatcher", "request", f"{alert['message']} Check again to see if they stay.")
                self._recheck(t, zone, self.cfg.recheck_min, "does the person stay?")
            return
        if ent is not None and ent.kind == "person" and sev == "WARNING":
            msg = TALKDOWN.format(zone=self.zname(zone))
            self._t(t, "dispatcher", "operator", "approval", f"Play speaker warning at {self.zname(zone)}? Draft: \"{msg}\"")
            self._t(t + 30, "operator", "dispatcher", "approval", "Approved.")
            self._action(t, "talk_down", zone, msg, True, alert["incident_id"])
            left = self.world.talk_down(zone, t + 30)
            self.stats["talkdowns"] += 1
            self._t(t + 30, "dispatcher", "drone", "command", f"Speaker: \"{msg}\"")
            if self.cfg.verification:
                self._recheck(t, zone, self.cfg.recheck_min, "did they leave after the warning?")
        elif sev in ("CRITICAL", "EMERGENCY") and kind != "drone_safety":
            who = "fire brigade" if kind == "fire_smoke" else "police and night guard"
            self._t(t, "dispatcher", "operator", "approval", f"Call {who} for {alert['message']}")
            self._t(t + 30, "operator", "dispatcher", "approval", "Approved.")
            self._action(t, "call", zone, f"Call {who}", True, alert["incident_id"])
            self._action(t, "hover", zone, "Hover, spotlight on, keep recording", False, alert["incident_id"])
            if self.cfg.verification:
                self._recheck(t, zone, 3, "keep eyes on the incident")
        elif kind in ("after_hours_vehicle", "gate_open", "door_open"):
            self._action(t, "notify_guard", zone, f"Ask night guard to check: {alert['message']}", False, alert["incident_id"])

    def _safety(self, t, rule_id, **kw):
        rule = next(r for r in self.rules if r["id"] == rule_id)
        ctx = {"t": t, "zone": "dock", "zone_name": "drone dock", "who": "drone"} | kw
        alert = self.inc.apply(rule, ctx, self.frames[-1]["id"] if self.frames else "none")
        if alert:
            self._t(t, "analyst", "operator", "alert", f"{alert['severity']}: {alert['message']}")

    # ---------------- output ----------------
    def results(self):
        return {"day": self.day, "date": self.sc["date"], "style": self.sc.get("style"), "config": self.cfg.label(),
                "frames": self.frames, "detections": self.detections, "logs": self.logs,
                "alerts": self.inc.alerts, "incidents": [i.to_dict() for i in self.inc.incidents],
                "entities": [e.to_dict() for e in self.memory.entities], "changes": self.change_log,
                "actions": self.actions, "trace": self.trace, "stats": self.stats}
