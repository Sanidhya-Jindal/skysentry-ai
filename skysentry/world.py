"""Simulated world: who/what is where over time, and what the drone camera would describe.

The world reacts to the agent: a talk-down makes some people leave, and a low, lit second look
turns an 'unclear warm shape' into a clear description. The agent never reads the hidden
`truth_actors` field; it is only used for scoring and for the simulated operator.
"""
import random
import re
from dataclasses import dataclass, field

import yaml

from .timeutil import parse_hhmm, hour_of

MESSY = [  # wording used on the held-out day
    ("hi-vis vest", "reflective jacket"), ("dark hoodie", "black hooded top"),
    ("pacing outside the gate", "walking up and down outside the gate"),
    ("standing outside", "hanging around outside"), ("pickup truck", "pick-up"), ("F150", "F-150"),
    ("container truck", "trailer truck"), ("parked", "stationary"), ("unclear warm shape", "blurry heat blob"),
    ("motorcycle", "motorbike"), ("IR night view", "night cam (IR)"), ("Daylight", "day"),
    ("nothing moving", "all quiet"), ("crouching", "kneeling"), ("bolt cutters", "cutters"),
    ("walking between containers", "moving between the boxes"), ("stray dog", "dog"),
    ("black helmet", "black crash helmet"), ("waiting at the gate", "idling at gate"),
]


@dataclass
class Segment:
    start: int
    end: int
    zone: str
    action: str
    carrying: str | None = None
    returning: bool = False


@dataclass
class Actor:
    id: str
    kind: str
    attrs: dict
    path: list
    count: int = 1
    small: bool = False
    on_warning: str | None = None
    feedback: dict | None = None
    warned_at: int | None = None


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


class World:
    def __init__(self, scenario: dict, site: dict, seed: int = 7):
        self.sc = scenario
        self.site = site
        self.style = scenario.get("style", "clean")
        self.rng = random.Random(seed + scenario["day"])
        self.actors = []
        for a in scenario["actors"]:
            segs = [Segment(parse_hhmm(p["from"]), parse_hhmm(p["to"]), p["zone"], p["action"],
                            p.get("carrying"), bool(p.get("returning"))) for p in a["path"]]
            self.actors.append(Actor(a["id"], a["kind"], a.get("attrs", {}), segs, a.get("count", 1),
                                     bool(a.get("small")), a.get("on_warning"), a.get("feedback")))
        self.fixtures = scenario.get("fixtures", [])
        self.objects = scenario.get("objects", [])
        self.weather = [(parse_hhmm(w["from"]), w["wind"]) for w in scenario.get("weather", [])]
        self.drone_events = [(parse_hhmm(e["at"]), e) for e in scenario.get("drone_events", [])]

    # ---------- state queries ----------
    def wind(self, t):
        w = 3
        for start, v in self.weather:
            if t >= start:
                w = v
        return w

    def is_night(self, t):
        h = hour_of(t)
        sh, sm = (int(x) for x in self.site["sunset"].split(":"))
        rh, rm = (int(x) for x in self.site["sunrise"].split(":"))
        return h >= sh + sm / 60 or h < rh + rm / 60

    def fixture_state(self, fx, t):
        state = None
        for s in fx["states"]:
            if t >= parse_hhmm(s["from"]):
                state = s["state"]
        return state

    def present(self, t, zone):
        out = []
        for a in self.actors:
            for s in a.path:
                if s.zone == zone and s.start <= t < s.end:
                    if a.warned_at is not None and t > a.warned_at + 60 and not s.returning:
                        continue
                    out.append((a, s))
        return out

    def talk_down(self, zone, t):
        """Speaker warning at a zone. People set to leave on warning will leave within a minute."""
        left = []
        for a, s in self.present(t, zone):
            if a.on_warning == "leave" and a.warned_at is None:
                a.warned_at = t
                left.append(a.id)
        return left

    def battery_event(self, t0, t1):
        for at, e in self.drone_events:
            if t0 < at <= t1:
                return e
        return None

    # ---------- camera description ----------
    def _actor_phrase(self, a, s, vague):
        at = a.attrs
        if vague:
            where = "moving low along the fence" if "fence" in s.zone else "low to the ground"
            return f"unclear warm shape {where}"
        if a.kind == "person":
            who = f"{a.count} people in {at['clothing']}" if a.count > 1 else f"person in {at['clothing']}"
            p = f"{who} {s.action}"
            if s.carrying:
                p += f", carrying {'a ' if not s.carrying.endswith('s') else ''}{s.carrying}"
            elif at.get("carrying"):
                p += f", carrying a {at['carrying']}"
            return p
        if a.kind == "vehicle":
            name = " ".join(x for x in [at.get("color"), at.get("make"), at.get("model"), at.get("label")] if x)
            return f"{name} {s.action}"
        if a.kind == "animal":
            return f"{at['label']} {s.action}"
        if a.kind == "hazard":
            return f"{at['label']} {s.action}"
        return s.action

    def describe(self, t, zone, altitude, spotlight=False):
        """Return (text, truth_actor_ids)."""
        night = self.is_night(t)
        prefix = "Daylight"
        if night:
            prefix = "IR night view, spotlight on" if spotlight else "IR night view"
        items, truth = [], []
        for a, s in self.present(t, zone):
            vague = night and altitude > 25 and a.small and not spotlight
            p = self._actor_phrase(a, s, vague)
            if a.kind == "vehicle" and not night and a.attrs.get("plate") and altitude < 45:
                plate = a.attrs["plate"]
                p += " (no plate visible)" if plate == "not visible" else f" (plate {plate})"
            items.append(p)
            truth.append(a.id)
        for o in self.objects:
            if o["zone"] == zone and parse_hhmm(o["from"]) <= t < parse_hhmm(o["to"]):
                items.append(f"{o['label']} {o.get('state', '')}".strip())
                truth.append(o["id"])
        for fx in self.fixtures:
            if fx["zone"] == zone:
                items.append(f"{fx['label']} {self.fixture_state(fx, t)}")
        if self.wind(t) > 10:
            items.append("strong gusts, image shaky")
        zname = self.site["zones"][zone]["name"]
        body = "; ".join(items) if items else "nothing moving"
        text = f"{prefix}: {zname}. {body}."
        if self.style == "messy":
            text = self._messy(text)
        return text, truth

    def _messy(self, text):
        for a, b in MESSY:
            text = text.replace(a, b)
        text = re.sub(r"\bperson in\b", lambda _: self.rng.choice(["someone in", "man wearing", "figure in"]), text)
        if self.rng.random() < 0.12:  # occasional typo
            words = [w for w in re.findall(r"[a-z]{6,}", text)]
            if words:
                w = self.rng.choice(words)
                i = self.rng.randint(1, len(w) - 3)
                text = text.replace(w, w[:i] + w[i + 1] + w[i] + w[i + 2:], 1)
        return text
