"""Watcher: turns one frame description into structured detections.

Offline parser (no API key needed) with synonym groups and typo repair. When GEMINI_API_KEY is set,
`llm.parse_frame_llm` can be used instead; both return the same Detection schema, so nothing
downstream cares which one ran.
"""
import difflib
import re
from dataclasses import dataclass, field, asdict

COLORS = ["white", "black", "blue", "red", "green", "grey", "gray", "silver", "yellow", "dark", "orange", "brown"]
MAKES = {"ford": "Ford", "tata": "Tata", "maruti": "Maruti", "honda": "Honda", "toyota": "Toyota", "mahindra": "Mahindra"}
MODELS = {"f150": "F150", "f-150": "F150", "nexon": "Nexon", "swift": "Swift", "activa": "Activa", "prima": "Prima"}
VEHICLES = [  # (words, canonical label) - longest first
    (["container truck", "trailer truck", "trailer lorry"], "container truck"),
    (["pickup truck", "pick-up truck", "pick-up", "pickup"], "pickup truck"),
    (["motorcycle", "motorbike", "motor bike", "bike"], "motorcycle"),
    (["hatchback"], "hatchback"), (["suv"], "SUV"), (["scooter"], "scooter"), (["forklift"], "forklift"),
    (["lorry", "truck"], "truck"), (["van"], "van"), (["sedan", "car"], "car"),
]
ANIMALS = ["dog", "cat", "cow", "goat", "monkey", "deer", "animal", "jackal", "boar"]
PEOPLE = ["people", "person", "man", "woman", "someone", "figure", "guard", "worker", "intruder"]
HAZARDS = {"smoke": "smoke", "fire": "fire", "flames": "fire", "spill": "spill", "leak": "leak"}
UNCLEAR = ["unclear", "blurry", "heat blob", "warm shape", "unidentified", "unknown shape"]
OBJECTS = {"ladder": "ladder", "bolt cutters": "bolt cutters", "cutters": "bolt cutters",
           "cut in the fence": "fence cut", "hole in the fence": "fence cut", "bag": "bag", "crowbar": "crowbar"}
GARMENTS = [  # synonym groups -> canonical garment
    (["hi-vis vest", "high-vis vest", "reflective jacket", "reflective vest", "safety vest", "hi vis"], "hi-vis vest"),
    (["hoodie", "hooded top", "hooded sweatshirt", "hooded jacket"], "hoodie"),
    (["overalls", "boiler suit"], "overalls"), (["crash helmet", "helmet"], "helmet"),
    (["jacket", "coat", "parka"], "jacket"), (["shirt"], "shirt"), (["uniform"], "uniform"),
]
ACTIONS = [  # (phrases, canonical action) - checked in order
    (["climbing", "going over", "scaling", "jumping the fence"], "climbing"),
    (["cutting"], "cutting"),
    (["opening a container", "opening the container", "forcing", "breaking"], "opening"),
    (["crouching", "kneeling", "crouched"], "crouching"),
    (["trying the gate", "tampering", "pulling the gate"], "tampering"),
    (["checking"], "checking"),
    (["standing", "hanging around", "loitering", "lingering", "pacing", "walking up and down", "waiting", "idling", "looking in", "sniffing"], "lingering"),
    (["unloading", "loading", "moving pallets", "working"], "working"),
    (["parked", "stationary"], "parked"),
    (["entering", "driving in", "coming in"], "entering"),
    (["leaving", "driving out"], "leaving"),
    (["walking", "moving", "running", "rising"], "moving"),
]
EMPTY = ["nothing moving", "all quiet", "clear", "no activity"]

VOCAB = sorted({w for group in [COLORS, list(MAKES), list(MODELS), ANIMALS, PEOPLE, list(HAZARDS), list(OBJECTS)]
                for w in group if " " not in w}
               | {w for ws, _ in VEHICLES + GARMENTS + ACTIONS for p in ws for w in p.split() if len(w) >= 4}
               | {"carrying", "fence", "container", "gate", "closed", "open", "spotlight", "night", "view",
                  "torch", "boxes", "between", "outside", "along", "pallets", "diesel", "tank"})


@dataclass
class Detection:
    kind: str                 # person | vehicle | animal | hazard | object | fixture | unclear
    label: str
    attrs: dict = field(default_factory=dict)
    action: str | None = None
    carrying: str | None = None
    state: str | None = None
    count: int = 1
    raw: str = ""

    def to_dict(self):
        return asdict(self)


def fix_typos(text: str) -> str:
    def repl(m):
        w = m.group(0)
        if w.lower() in VOCAB or len(w) < 5:
            return w
        for c in difflib.get_close_matches(w.lower(), VOCAB, n=3, cutoff=0.8):
            # accept swapped letters, or a near-exact match; reject real words like leaning->leaving
            if sorted(c) == sorted(w.lower()) or difflib.SequenceMatcher(None, c, w.lower()).ratio() >= 0.92:
                return c
        return w
    return re.sub(r"[A-Za-z][A-Za-z\-]+", repl, text)


def _first(text, phrases):
    for p in phrases:
        if re.search(rf"\b{re.escape(p)}\b", text):
            return p
    return None


def canonical_garment(text):
    for words, canon in GARMENTS:
        if _first(text, words):
            return canon
    return None


def _action(text):
    for phrases, canon in ACTIONS:
        if _first(text, phrases):
            return canon
    return None


def _carrying(text):
    m = re.search(r"carrying (?:an? )?([a-z\- ]+)", text)
    if not m:
        return None
    obj = m.group(1).strip()
    for k, v in OBJECTS.items():
        if k in obj:
            return v
    return obj.split()[0] if obj else None


def _vehicle(item):
    for words, canon in VEHICLES:
        if _first(item, words):
            attrs = {}
            col = _first(item, COLORS)
            if col:
                attrs["color"] = "grey" if col == "gray" else col
            for k, v in MAKES.items():
                if re.search(rf"\b{k}\b", item):
                    attrs["make"] = v
            for k, v in MODELS.items():
                if k in item:
                    attrs["model"] = v
                    if v == "F150":
                        attrs.setdefault("make", "Ford")
            m = re.search(r"plate ([a-z0-9 ]+)\)", item)
            if m:
                attrs["plate"] = m.group(1).upper().strip()
            if "no plate" in item:
                attrs["plate"] = "not visible"
            return Detection("vehicle", canon, attrs, _action(item), raw=item)
    return None


def _person(item):
    if not _first(item, PEOPLE):
        return None
    attrs = {}
    m = re.search(r"\b(?:in|wearing)\s+(?:a |an )?([a-z\- ]+?)(?=\s+(?:" +
                  "|".join(p for ps, _ in ACTIONS for p in ps) + r")\b|,|$)", item)
    clothing = m.group(1).strip() if m else ""
    if clothing:
        attrs["clothing_raw"] = clothing
        g = canonical_garment(clothing)
        if g:
            attrs["garment"] = g
        col = _first(clothing, COLORS)
        if col:
            attrs["color"] = "black" if col == "dark" else col
    count = 1
    m = re.match(r"(\d+) people", item)
    if m:
        count = int(m.group(1))
    return Detection("person", "person", attrs, _action(item), _carrying(item), count=count, raw=item)


def parse_frame(text: str) -> dict:
    """Return {'night': bool, 'spotlight': bool, 'detections': [Detection], 'notes': [str]}."""
    t = fix_typos(text).lower().strip()
    head, _, body = t.partition(": ")
    if not body:
        head, body = "", t
    night = any(k in head for k in ["ir", "night", "thermal"])
    spotlight = "spotlight" in head
    body = body.split(". ", 1)[1] if ". " in body else ""   # drop the zone name
    body = body.rstrip(". ")
    dets, notes = [], []
    for item in [i.strip() for i in body.split(";") if i.strip()]:
        if _first(item, EMPTY):
            continue
        if "gust" in item or "shaky" in item:
            notes.append("high wind, image shaky")
            continue
        if _first(item, UNCLEAR):
            dets.append(Detection("unclear", "unclear shape", {}, _action(item), raw=item))
            continue
        if re.search(r"\b(gate|door)\b", item) and re.search(r"\b(open|closed|shut|ajar)\b", item) \
                and not _first(item, PEOPLE):
            state = "open" if re.search(r"\b(open|ajar)\b", item) else "closed"
            label = re.sub(r"\s+(open|closed|shut|ajar)\b.*", "", item).strip()
            label = re.sub(r"\b([a-z])-(\d+)\b", lambda m: f"{m.group(1).upper()}-{m.group(2)}", label)
            dets.append(Detection("fixture", label, {}, state=state, raw=item))
            continue
        hz = _first(item, list(HAZARDS))
        if hz:
            dets.append(Detection("hazard", HAZARDS[hz], {}, _action(item), raw=item))
            continue
        p = _person(item)
        if p:
            dets.append(p)
            continue
        an = _first(item, ANIMALS)
        if an:
            dets.append(Detection("animal", an, {}, _action(item), raw=item))
            continue
        v = _vehicle(item)
        if v:
            dets.append(v)
            continue
        ob = _first(item, list(OBJECTS))
        if ob:
            dets.append(Detection("object", OBJECTS[ob], {}, state=item, raw=item))
            continue
        notes.append(item)
    return {"night": night, "spotlight": spotlight, "detections": dets, "notes": notes}
