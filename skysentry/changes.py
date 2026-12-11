"""What changed at this spot since the drone last looked at it.

A docked drone flies the same route every day, so each waypoint can be compared with the previous look:
new things (a ladder, a parked car), things gone, and state changes (gate opened, container door opened).
People and animals are left out: they move; this is about the scene itself.
"""
from .timeutil import fmt


class ChangeTracker:
    def __init__(self):
        self.last = {}   # zone -> (t, {key: description/state})

    @staticmethod
    def snapshot(parsed_dets, observations):
        snap = {}
        for d in parsed_dets:
            if d.kind == "fixture":
                snap[f"fixture:{d.label}"] = d.state
            elif d.kind == "object":
                snap[f"object:{d.label}"] = "present"
        for o in observations:
            if o.entity.kind == "vehicle" and o.det.action == "parked":
                snap[f"vehicle:{o.entity.id}"] = o.entity.name
        return snap

    def compare(self, zone, t, snap, zone_name):
        prev = self.last.get(zone)
        self.last[zone] = (t, snap)
        if prev is None:
            return []
        pt, ps = prev
        out = []
        for k, v in snap.items():
            kind, label = k.split(":", 1)
            name = v if kind == "vehicle" else label
            if k not in ps:
                out.append({"t": t, "zone": zone, "change": "appeared", "label": name, "before": None, "after": v,
                            "text": f"{name[:1].upper() + name[1:]} appeared at {zone_name} (not there at {fmt(pt)})."})
            elif ps[k] != v and kind == "fixture":
                out.append({"t": t, "zone": zone, "change": "state", "label": label, "before": ps[k], "after": v,
                            "text": f"{label[:1].upper() + label[1:]} changed from {ps[k]} to {v} at {zone_name} (since {fmt(pt)})."})
        for k, v in ps.items():
            if k not in snap:
                kind, label = k.split(":", 1)
                name = v if kind == "vehicle" else label
                out.append({"t": t, "zone": zone, "change": "gone", "label": name, "before": v, "after": None,
                            "text": f"{name[:1].upper() + name[1:]} no longer at {zone_name} (was there at {fmt(pt)})."})
        return out
