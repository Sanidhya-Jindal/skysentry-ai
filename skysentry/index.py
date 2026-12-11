"""Frame-by-frame index in SQLite (one file, no server, fits on a dock computer).

Query by time, by object ("show all truck events"), by place (zone or GPS radius), or by free text (FTS5).
"""
import json
import math
import sqlite3

from .telemetry import latlon_to_xy
from .timeutil import parse_hhmm, fmt

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames(id TEXT PRIMARY KEY, day INT, n INT, t INT, time TEXT, zone TEXT, zone_name TEXT,
  mode TEXT, reason TEXT, text TEXT, lat REAL, lon REAL, alt REAL, battery INT, wind REAL, night INT, spotlight INT, srt TEXT);
CREATE TABLE IF NOT EXISTS detections(frame_id TEXT, day INT, t INT, zone TEXT, kind TEXT, label TEXT, entity_id TEXT,
  name TEXT, attrs TEXT, action TEXT, carrying TEXT, state TEXT);
CREATE TABLE IF NOT EXISTS entities(id TEXT PRIMARY KEY, day INT, kind TEXT, label TEXT, name TEXT, attrs TEXT,
  first_seen INT, last_seen INT, visits TEXT, sightings INT, known INT, role TEXT, incidents TEXT);
CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY, day INT, t INT, time TEXT, severity TEXT, kind TEXT, rule TEXT,
  rule_name TEXT, zone TEXT, entity_id TEXT, incident_id TEXT, message TEXT, recommendation TEXT, evidence TEXT, escalated INT);
CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY, day INT, kind TEXT, zone TEXT, entity_id TEXT, start INT, last INT,
  severity TEXT, alerts TEXT, evidence TEXT, verdict TEXT, note TEXT, actions TEXT);
CREATE TABLE IF NOT EXISTS changes(day INT, t INT, time TEXT, zone TEXT, change TEXT, label TEXT, before TEXT, after TEXT,
  text TEXT, frame_id TEXT);
CREATE TABLE IF NOT EXISTS logs(day INT, t INT, time TEXT, frame_id TEXT, entity_id TEXT, text TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(id UNINDEXED, text, labels);
CREATE INDEX IF NOT EXISTS ix_det_label ON detections(label);
CREATE INDEX IF NOT EXISTS ix_det_t ON detections(day, t);
CREATE INDEX IF NOT EXISTS ix_frames_t ON frames(day, t);
CREATE INDEX IF NOT EXISTS ix_frames_zone ON frames(zone);
"""

# "show all truck events" should also find pickups, lorries and container trucks
OBJECT_GROUPS = {
    "truck": ["truck", "pickup truck", "container truck", "lorry"],
    "vehicle": ["truck", "pickup truck", "container truck", "car", "hatchback", "SUV", "scooter", "motorcycle", "forklift", "van"],
    "car": ["car", "hatchback", "SUV"], "bike": ["motorcycle", "scooter"], "person": ["person"], "people": ["person"],
    "animal": ["dog", "cat", "cow", "goat", "monkey", "animal"], "dog": ["dog"], "smoke": ["smoke", "fire"], "fire": ["fire", "smoke"],
}


class FrameIndex:
    def __init__(self, path):
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def add_day(self, res):
        d = res["day"]
        c = self.db
        c.executemany("INSERT OR REPLACE INTO frames VALUES (:id,:day,:n,:t,:time,:zone,:zone_name,:mode,:reason,:text,"
                      ":lat,:lon,:alt,:battery,:wind,:night,:spotlight,:srt)", res["frames"])
        labels = {}
        for x in res["detections"]:
            labels.setdefault(x["frame_id"], []).append(f"{x['label']} {x.get('name') or ''} {x.get('action') or ''}")
        c.executemany("INSERT INTO frames_fts VALUES (?,?,?)",
                      [(f["id"], f["text"], " ".join(labels.get(f["id"], []))) for f in res["frames"]])
        c.executemany("INSERT INTO detections VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(x["frame_id"], x["day"], x["t"], x["zone"], x["kind"], x["label"], x["entity_id"], x.get("name"),
                        json.dumps(x.get("attrs") or {}), x.get("action"), x.get("carrying"), x.get("state")) for x in res["detections"]])
        c.executemany("INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(e["id"], d, e["kind"], e["label"], e["name"], json.dumps(e["attrs"]), e["first_seen"], e["last_seen"],
                        json.dumps(e["visits"]), e["sightings"], int(e["known"]), e["role"], json.dumps(e["incidents"]))
                       for e in res["entities"]])
        c.executemany("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(a["id"], d, a["t"], a["time"], a["severity"], a["kind"], a["rule"], a["rule_name"], a["zone"],
                        a["entity_id"], a["incident_id"], a["message"], a["recommendation"], json.dumps(a["evidence"]),
                        int(a["escalated"])) for a in res["alerts"]])
        c.executemany("INSERT OR REPLACE INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      [(i["id"], d, i["kind"], i["zone"], i["entity_id"], i["start"], i["last"], i["severity"],
                        json.dumps(i["alerts"]), json.dumps(i["evidence"]), i["verdict"], i["note"], json.dumps(i["actions"]))
                       for i in res["incidents"]])
        c.executemany("INSERT INTO changes VALUES (?,?,?,?,?,?,?,?,?,?)",
                      [(x["day"], x["t"], x["time"], x["zone"], x["change"], x["label"], str(x["before"]), str(x["after"]),
                        x["text"], x["frame_id"]) for x in res["changes"]])
        c.executemany("INSERT INTO logs VALUES (?,?,?,?,?,?)",
                      [(x["day"], x["t"], x["time"], x["frame_id"], x["entity_id"], x["text"]) for x in res["logs"]])
        c.commit()

    # ---------------- queries ----------------
    def frames_by_time(self, day, start="06:00", end="05:59", zone=None, limit=200):
        q = "SELECT * FROM frames WHERE day=? AND t BETWEEN ? AND ?"
        args = [day, parse_hhmm(start), parse_hhmm(end)]
        if zone:
            q += " AND zone=?"
            args.append(zone)
        return [dict(r) for r in self.db.execute(q + " ORDER BY t LIMIT ?", args + [limit])]

    def events_by_object(self, obj, day=None, start=None, end=None, limit=200):
        """'show all truck events': detections of an object type, with their frames."""
        labels = OBJECT_GROUPS.get(obj.lower().rstrip("s"), OBJECT_GROUPS.get(obj.lower(), [obj]))
        q = (f"SELECT d.*, f.time, f.text, f.zone_name FROM detections d JOIN frames f ON f.id=d.frame_id "
             f"WHERE d.label IN ({','.join('?' * len(labels))})")
        args = list(labels)
        if day:
            q += " AND d.day=?"
            args.append(day)
        if start:
            q += " AND d.t>=?"
            args.append(parse_hhmm(start))
        if end:
            q += " AND d.t<=?"
            args.append(parse_hhmm(end))
        return [dict(r) for r in self.db.execute(q + " ORDER BY d.day, d.t LIMIT ?", args + [limit])]

    def frames_near(self, site, lat, lon, radius_m=30, day=None, limit=200):
        """Place query: frames whose GPS position is within radius_m of a point."""
        rows = self.db.execute("SELECT * FROM frames" + (" WHERE day=?" if day else ""), ([day] if day else []))
        x0, y0 = latlon_to_xy(site["origin"], lat, lon)
        out = []
        for r in rows:
            x, y = latlon_to_xy(site["origin"], r["lat"], r["lon"])
            if math.hypot(x - x0, y - y0) <= radius_m:
                out.append(dict(r))
        return sorted(out, key=lambda r: (r["day"], r["t"]))[:limit]

    def search_text(self, text, day=None, limit=50):
        words = [w for w in "".join(ch if ch.isalnum() or ch == " " else " " for ch in text).split() if len(w) > 2]
        if not words:
            return []
        match = " OR ".join(words)
        q = "SELECT f.* FROM frames_fts s JOIN frames f ON f.id=s.id WHERE frames_fts MATCH ?"
        args = [match]
        if day:
            q += " AND f.day=?"
            args.append(day)
        return [dict(r) for r in self.db.execute(q + " ORDER BY rank LIMIT ?", args + [limit])]

    def alerts(self, day=None, min_severity=None):
        sev = ["INFO", "WARNING", "CRITICAL", "EMERGENCY"]
        rows = [dict(r) for r in self.db.execute("SELECT * FROM alerts" + (" WHERE day=?" if day else "") + " ORDER BY day, t",
                                                  ([day] if day else []))]
        if min_severity:
            rows = [r for r in rows if sev.index(r["severity"]) >= sev.index(min_severity)]
        return rows

    def entity(self, eid):
        r = self.db.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
        return dict(r) if r else None

    def entities(self, day=None, kind=None):
        q, args = "SELECT * FROM entities WHERE 1=1", []
        if day:
            q += " AND day=?"
            args.append(day)
        if kind:
            q += " AND kind=?"
            args.append(kind)
        return [dict(r) for r in self.db.execute(q + " ORDER BY day, first_seen", args)]

    def changes(self, day=None, zone=None):
        q, args = "SELECT * FROM changes WHERE 1=1", []
        if day:
            q += " AND day=?"
            args.append(day)
        if zone:
            q += " AND zone=?"
            args.append(zone)
        return [dict(r) for r in self.db.execute(q + " ORDER BY day, t", args)]

    def frame(self, fid):
        r = self.db.execute("SELECT * FROM frames WHERE id=?", (fid,)).fetchone()
        return dict(r) if r else None
