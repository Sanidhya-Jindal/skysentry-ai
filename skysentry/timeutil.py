"""Time helpers. A 'watch day' runs 06:00 -> 06:00 next morning.
Times are seconds since midnight of the day's date; after-midnight times are > 86400."""

DAY_START = 6 * 3600
DAY_END = DAY_START + 24 * 3600


def parse_hhmm(s: str) -> int:
    h, m = (int(x) for x in str(s).split(":")[:2])
    t = h * 3600 + m * 60
    if h < 6:  # belongs to the next morning
        t += 24 * 3600
    return t


def fmt(t: float) -> str:
    t = int(t) % 86400
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}"


def fmt_s(t: float) -> str:
    t = int(t) % 86400
    return f"{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}"


def hour_of(t: float) -> float:
    return (t % 86400) / 3600


def is_after_hours(t: float, open_h: float = 6.0, close_h: float = 20.0) -> bool:
    h = hour_of(t)
    return h < open_h or h >= close_h


def in_window(t: float, start: str, end: str) -> bool:
    return parse_hhmm(start) <= t <= parse_hhmm(end)
