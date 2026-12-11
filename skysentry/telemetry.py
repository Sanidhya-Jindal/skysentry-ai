"""Drone telemetry in DJI's per-frame SRT format (the sidecar file DJI drones record with video).

Real DJI SRT blocks carry FrameCnt, a timestamp and [latitude] [longitude] [rel_alt abs_alt].
Battery and wind are not in DJI's SRT; a dock reports them separately, so we keep them in
an extra bracket pair that a DJI parser simply ignores.
"""
import math
import re

M_PER_DEG_LAT = 111_320.0


def xy_to_latlon(origin, x, y):
    lat = origin["lat"] + y / M_PER_DEG_LAT
    lon = origin["lon"] + x / (M_PER_DEG_LAT * math.cos(math.radians(origin["lat"])))
    return round(lat, 6), round(lon, 6)


def latlon_to_xy(origin, lat, lon):
    y = (lat - origin["lat"]) * M_PER_DEG_LAT
    x = (lon - origin["lon"]) * M_PER_DEG_LAT * math.cos(math.radians(origin["lat"]))
    return x, y


def nearest_zone(site, lat, lon):
    x, y = latlon_to_xy(site["origin"], lat, lon)
    best, bd = None, 1e9
    for zid, z in site["zones"].items():
        d = math.hypot(z["x"] - x, z["y"] - y)
        if d < bd:
            best, bd = zid, d
    return best, bd


def _ts(date, t):
    t = int(t)
    day_add = t // 86400
    y, m, d = (int(x) for x in date.split("-"))
    d += day_add  # simple: our dates never cross a month end
    t %= 86400
    return f"{y:04d}-{m:02d}-{d:02d} {t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}.000"


def to_srt(frame_no, date, t, lat, lon, rel_alt, abs_alt, battery, wind, ir):
    ms = frame_no * 33
    start = f"{ms // 3600000:02d}:{(ms // 60000) % 60:02d}:{(ms // 1000) % 60:02d},{ms % 1000:03d}"
    end_ms = ms + 33
    end = f"{end_ms // 3600000:02d}:{(end_ms // 60000) % 60:02d}:{(end_ms // 1000) % 60:02d},{end_ms % 1000:03d}"
    iso = 3200 if ir else 100
    return (f"{frame_no}\n{start} --> {end}\n"
            f"<font size=\"28\">FrameCnt: {frame_no}, DiffTime: 33ms\n"
            f"{_ts(date, t)}\n"
            f"[iso: {iso}] [shutter: 1/60.0] [fnum: 2.8] [ev: 0] [focal_len: 24.00] "
            f"[latitude: {lat:.6f}] [longitude: {lon:.6f}] [rel_alt: {rel_alt:.3f} abs_alt: {abs_alt:.3f}] "
            f"[battery: {battery:.0f}] [wind: {wind:.1f}] </font>\n")


_NUM = r"(-?\d+(?:\.\d+)?)"


def parse_srt_block(block: str) -> dict:
    """Parse one DJI SRT block into a dict. Unknown fields are ignored."""
    out = {}
    m = re.search(r"FrameCnt:\s*(\d+)", block)
    if m:
        out["frame_no"] = int(m.group(1))
    m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", block)
    if m:
        out["timestamp"] = m.group(1)
    for key in ("latitude", "longitude", "rel_alt", "abs_alt", "iso", "battery", "wind"):
        m = re.search(rf"\[?{key}:\s*{_NUM}", block)
        if m:
            out[key] = float(m.group(1))
    return out
