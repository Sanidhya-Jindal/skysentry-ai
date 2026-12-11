"""Analyst memory: entities (people, vehicles, animals, objects), their visits and dwell time.

A visit ends only when the drone looks at the entity's last zone again and it is gone
(coverage-aware), so a skipped patrol never splits one visit into two.
"""
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .perception import Detection

VEHICLE_KEYS = ("label", "color", "make", "model")


@dataclass
class Entity:
    id: str
    kind: str
    label: str
    attrs: dict
    first_seen: int
    last_seen: int
    last_zone: str
    stay_start: int                # start of the current stay at last_zone
    visits: list = field(default_factory=list)   # [[start, end]]
    sightings: list = field(default_factory=list)  # [(t, zone, frame_id)]
    gone: bool = False             # absence confirmed at last_zone
    known: bool = False
    role: str | None = None
    incidents: list = field(default_factory=list)

    @property
    def name(self):
        a = self.attrs
        if self.kind == "person":
            c = a.get("clothing_raw") or a.get("garment") or "unknown clothing"
            return f"Person in {c}"
        if self.kind == "vehicle":
            return " ".join(x for x in [a.get("color", "").capitalize(), a.get("make"), a.get("model"),
                                        None if a.get("model") else self.label] if x)
        return self.label.capitalize()

    def to_dict(self):
        return {"id": self.id, "kind": self.kind, "label": self.label, "name": self.name, "attrs": self.attrs,
                "first_seen": self.first_seen, "last_seen": self.last_seen, "visits": self.visits,
                "sightings": len(self.sightings), "known": self.known, "role": self.role,
                "incidents": self.incidents}


@dataclass
class Observation:
    entity: Entity
    det: Detection
    new_visit: bool
    dwell_min: float
    frame_id: str


class SiteMemory:
    """Long-lived knowledge about the site: known people/vehicles, schedules, zone notes.
    Seeded from site.yaml, grown by operator feedback."""

    def __init__(self, site):
        k = site.get("known", {})
        self.known_vehicles = list(k.get("vehicles", []))
        self.known_people = list(k.get("people", []))
        self.schedules = list(k.get("schedules", []))
        self.zone_notes = {}
        self.learned_log = []

    def person_known(self, attrs):
        for p in self.known_people:
            if p.get("garment") and p["garment"] == attrs.get("garment"):
                return p
        return None

    def vehicle_known(self, attrs, label):
        for v in self.known_vehicles:
            if all(v.get(k) is None or v.get(k) == (label if k == "label" else attrs.get(k)) for k in VEHICLE_KEYS):
                return v
        return None

    def vehicle_scheduled(self, attrs, label, t):
        from .timeutil import parse_hhmm
        for s in self.schedules:
            sig = s["signature"]
            if all(sig.get(k) is None or sig.get(k) == (label if k == "label" else attrs.get(k)) for k in VEHICLE_KEYS):
                if parse_hhmm(s["from"]) <= t <= parse_hhmm(s["to"]):
                    return s
        return None

    def to_dict(self):
        return {"known_vehicles": self.known_vehicles, "known_people": self.known_people,
                "schedules": self.schedules, "zone_notes": self.zone_notes, "learned_log": self.learned_log}


class Memory:
    def __init__(self, site_memory: SiteMemory, day: int, enabled: bool = True):
        self.site = site_memory
        self.day = day
        self.enabled = enabled
        self.entities: list[Entity] = []
        self._n = 0

    # ----- matching -----
    def _match(self, det: Detection, zone: str):
        for e in self.entities:
            if e.kind != det.kind:
                continue
            if det.kind == "vehicle":
                if det.attrs.get("plate") and e.attrs.get("plate") and "not visible" not in (det.attrs["plate"], e.attrs["plate"]):
                    if det.attrs["plate"] == e.attrs["plate"]:
                        return e
                    continue
                if e.label != det.label:
                    continue
                if all(det.attrs.get(k) is None or e.attrs.get(k) is None or det.attrs[k] == e.attrs[k]
                       for k in ("color", "make", "model")):
                    return e
            elif det.kind == "person":
                if det.count > 1 or e.attrs.get("count", 1) > 1:
                    if det.count > 1 and e.attrs.get("count", 1) > 1 and det.attrs.get("garment") == e.attrs.get("garment"):
                        return e
                    continue
                g1, g2 = det.attrs.get("garment"), e.attrs.get("garment")
                c1, c2 = det.attrs.get("color"), e.attrs.get("color")
                if g1 and g1 == g2 and (c1 is None or c2 is None or c1 == c2):
                    return e
                r1, r2 = det.attrs.get("clothing_raw", ""), e.attrs.get("clothing_raw", "")
                if r1 and r2 and SequenceMatcher(None, r1, r2).ratio() > 0.8:
                    return e
            elif det.kind in ("animal", "hazard", "object"):
                if e.label == det.label and e.last_zone == zone:
                    return e
        return None

    def mark_absences(self, zone: str, t: int, seen_ids: set):
        """The drone looked at `zone` at time t. Anything last seen here and not seen now has left."""
        for e in self.entities:
            if e.last_zone == zone and e.id not in seen_ids and not e.gone and e.last_seen < t:
                e.gone = True
                if e.visits:
                    e.visits[-1][1] = e.last_seen

    def observe(self, det: Detection, zone: str, t: int, frame_id: str) -> Observation:
        if det.kind in ("fixture", "unclear"):
            raise ValueError("fixtures/unclear are not entities")
        e = self._match(det, zone) if self.enabled else None
        new_visit = False
        if e is None:
            self._n += 1
            prefix = {"person": "P", "vehicle": "V", "animal": "A", "hazard": "H", "object": "O"}[det.kind]
            attrs = dict(det.attrs)
            if det.count > 1:
                attrs["count"] = det.count
            e = Entity(f"D{self.day}-{prefix}{self._n:03d}", det.kind, det.label, attrs, t, t, zone, t)
            e.visits.append([t, t])
            new_visit = True
            if det.kind == "person" and self.site.person_known(attrs):
                e.known, e.role = True, self.site.person_known(attrs).get("role")
            if det.kind == "vehicle" and self.site.vehicle_known(attrs, det.label):
                e.known, e.role = True, self.site.vehicle_known(attrs, det.label).get("role")
            self.entities.append(e)
        else:
            for k, v in det.attrs.items():   # fill in details seen later (e.g. a plate in daylight)
                e.attrs.setdefault(k, v)
            if e.gone:                         # came back after a confirmed absence
                e.visits.append([t, t])
                new_visit = True
                e.gone = False
                e.stay_start = t
            elif e.last_zone != zone:
                e.stay_start = t
            e.visits[-1][1] = t
        e.last_seen, e.last_zone = t, zone
        e.sightings.append((t, zone, frame_id))
        dwell = (t - e.stay_start) / 60 if self.enabled else 0.0
        return Observation(e, det, new_visit, dwell, frame_id)

    def get(self, eid):
        for e in self.entities:
            if e.id == eid:
                return e
        return None
