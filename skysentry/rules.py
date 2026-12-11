"""Rule engine + incident manager.

Rules come from rules.yaml. Each rule hit is folded into an incident (per person/vehicle or per zone),
so a person who loiters, then climbs the fence, produces one escalating story instead of ten alerts.
"""
from dataclasses import dataclass, field

import yaml

from .timeutil import fmt

SEV = ["INFO", "WARNING", "CRITICAL", "EMERGENCY"]
INCIDENT_GAP = 90 * 60     # a new incident if nothing happened on this key for 90 min

DOING = {"climbing": "climbing the fence", "cutting": "cutting the fence", "opening": "opening a container",
         "lingering": "lingering", "crouching": "crouching at the fence", "moving": "moving", "checking": "checking"}


def sev_ge(a, b):
    return SEV.index(a) >= SEV.index(b)


def load_rules(path, loiter_min=5):
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    rules = cfg["rules"]
    for r in rules:
        for k, v in r["when"].items():
            if v == "LOITER_MIN":
                r["when"][k] = loiter_min
    return rules


def matches(when: dict, ctx: dict) -> bool:
    for key, want in when.items():
        if key.endswith("_not_in"):
            if ctx.get(key[:-7]) in want:
                return False
        elif key.endswith("_in"):
            if ctx.get(key[:-3]) not in want:
                return False
        elif key.endswith("_gte"):
            v = ctx.get(key[:-4])
            if v is None or v < want:
                return False
        elif key.endswith("_lt"):
            v = ctx.get(key[:-3])
            if v is None or not v < want:
                return False
        elif key.endswith("_gt"):
            v = ctx.get(key[:-3])
            if v is None or not v > want:
                return False
        elif key.endswith("_has"):
            if want not in str(ctx.get(key[:-4], "")):
                return False
        else:
            if ctx.get(key) != want:
                return False
    return True


def render(template: str, ctx: dict) -> str:
    who = ctx.get("who", "something")
    vt = {1: "once", 2: "twice"}.get(ctx.get("visits_today", 0), f"{ctx.get('visits_today')} times")
    values = dict(ctx, who=who, who_lower=who[:1].lower() + who[1:], who_cap=who[:1].upper() + who[1:],
                  doing=DOING.get(ctx.get("action"), ctx.get("action") or "seen"),
                  time=fmt(ctx["t"]), visits_text=vt, carrying=ctx.get("carrying") or "")
    return template.format(**values)


@dataclass
class Incident:
    id: str
    key: tuple
    kind: str
    zone: str
    entity_id: str | None
    start: int
    last: int
    severity: str
    alerts: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    status: str = "open"            # open | resolved
    verdict: str | None = None      # confirmed | false_alarm (operator)
    note: str | None = None
    actions: list = field(default_factory=list)

    def to_dict(self):
        return {k: getattr(self, k) for k in ("id", "kind", "zone", "entity_id", "start", "last", "severity",
                                              "alerts", "evidence", "status", "verdict", "note", "actions")} | \
               {"key": list(self.key)}


class IncidentManager:
    def __init__(self, day):
        self.day = day
        self.incidents: list[Incident] = []
        self.alerts: list[dict] = []

    def _open(self, key, t):
        for inc in reversed(self.incidents):
            if inc.key == key and t - inc.last <= INCIDENT_GAP:
                return inc
        return None

    def apply(self, rule: dict, ctx: dict, frame_id: str, entity=None):
        """Fold one rule hit into incidents. Returns the new alert dict, or None if it only updated."""
        t = ctx["t"]
        key = ("subject", entity.id) if rule["group"] == "subject" and entity else ("zone", rule["kind"], ctx["zone"])
        if rule["group"] == "zone" and rule["kind"] in ("intrusion", "theft"):
            key = ("zone", "breach", ctx["zone"])      # climbing, tools and left-behind ladders are one story
        if rule["kind"] == "drone_safety":
            key = ("zone", "drone_safety", "drone")
        inc = self._open(key, t)
        sev = rule["severity"]
        msg = render(rule["message"], ctx)
        if inc is None:
            inc = Incident(f"I{self.day}-{len(self.incidents) + 1:02d}", key, rule["kind"], ctx["zone"],
                           entity.id if entity else None, t, t, sev)
            self.incidents.append(inc)
            if entity is not None:
                earlier = [i for i in entity.incidents if i != inc.id]
                if earlier and rule["kind"] not in ("repeat_vehicle", "watch"):
                    prev = self.get(earlier[-1])
                    msg += f" Same {entity.kind} as incident {prev.id} ({prev.kind.replace('_', ' ')} at {prev.zone.replace('_', ' ')}, {fmt(prev.start)})."
                entity.incidents.append(inc.id)
            alert = self._alert(inc, rule, ctx, msg, frame_id, escalated=False)
        elif SEV.index(sev) > SEV.index(inc.severity):
            inc.severity, inc.kind = sev, rule["kind"]
            alert = self._alert(inc, rule, ctx, msg, frame_id, escalated=True)
        else:
            alert = None
        inc.last = t
        if frame_id not in inc.evidence:
            inc.evidence.append(frame_id)
        return alert

    def _alert(self, inc, rule, ctx, msg, frame_id, escalated):
        a = {"id": f"A{self.day}-{len(self.alerts) + 1:03d}", "day": self.day, "t": ctx["t"], "time": fmt(ctx["t"]),
             "severity": rule["severity"], "kind": rule["kind"], "rule": rule["id"], "rule_name": rule["name"],
             "zone": ctx["zone"], "entity_id": inc.entity_id, "incident_id": inc.id, "message": msg,
             "recommendation": rule["recommend"], "evidence": [frame_id], "escalated": escalated}
        self.alerts.append(a)
        inc.alerts.append(a["id"])
        return a

    def get(self, iid):
        for i in self.incidents:
            if i.id == iid:
                return i
        return None
