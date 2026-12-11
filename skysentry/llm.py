"""Gemini wrapper: one place for model choice, caching and fallbacks.

Everything here is optional. With no GEMINI_API_KEY every caller falls back to offline code,
so the demo, tests and the deployed site never break on a quota or network error.
Free-tier note (Dec 2026): Flash-Lite models allow far more daily requests than Flash, so they are the default.
"""
import hashlib
import json
import os
import threading

from .perception import Detection

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.1-flash-lite")
VISION_MODEL = os.environ.get("GEMINI_VISION_MODEL", MODEL)
CACHE_PATH = os.environ.get("LLM_CACHE", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "llm_cache.json"))
_lock = threading.Lock()
_cache = None
_client = None


def available():
    return bool(os.environ.get("GEMINI_API_KEY"))


def client():
    global _client
    if _client is None and available():
        from google import genai
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


def _load_cache():
    global _cache
    if _cache is None:
        try:
            with open(CACHE_PATH, encoding="utf-8") as f:
                _cache = json.load(f)
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save_cache():
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(_cache, f)
    except OSError:
        pass   # read-only hosting: keep the in-memory cache only


def _key(*parts):
    return hashlib.sha256("||".join(str(p) for p in parts).encode()).hexdigest()[:24]


def generate(prompt, system=None, model=None, json_schema=None, image=None, temperature=0.2):
    """Cached text (or JSON) generation. Returns None if no key or on any error."""
    model = model or MODEL
    k = _key(model, system, prompt, json.dumps(json_schema, sort_keys=True) if json_schema else "",
             hashlib.sha256(image).hexdigest() if image else "")
    with _lock:
        c = _load_cache()
        if k in c:
            return c[k]
    cl = client()
    if cl is None:
        return None
    from google.genai import types
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    if json_schema:
        cfg.response_mime_type = "application/json"
        cfg.response_schema = json_schema
    contents = [prompt] if image is None else [types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt]
    try:
        r = cl.models.generate_content(model=model, contents=contents, config=cfg)
        out = json.loads(r.text) if json_schema else (r.text or "").strip()
    except Exception as e:  # quota, network, bad JSON: caller falls back
        print(f"[llm] {model} failed: {type(e).__name__}: {str(e)[:120]}")
        return None
    with _lock:
        _cache[k] = out
        _save_cache()
    return out


DET_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "night": {"type": "BOOLEAN"}, "spotlight": {"type": "BOOLEAN"},
        "detections": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
            "kind": {"type": "STRING", "enum": ["person", "vehicle", "animal", "hazard", "object", "fixture", "unclear"]},
            "label": {"type": "STRING", "description": "person | pickup truck | container truck | car | SUV | motorcycle | dog | smoke | ladder | main gate ..."},
            "color": {"type": "STRING"}, "make": {"type": "STRING"}, "model": {"type": "STRING"}, "plate": {"type": "STRING"},
            "clothing": {"type": "STRING"},
            "action": {"type": "STRING", "enum": ["climbing", "cutting", "opening", "crouching", "tampering", "checking",
                                                  "lingering", "working", "parked", "entering", "leaving", "moving", "none"]},
            "carrying": {"type": "STRING"}, "state": {"type": "STRING", "description": "for gates/doors: open or closed"},
            "count": {"type": "INTEGER"}},
            "required": ["kind", "label"]}}},
    "required": ["detections"],
}

PERCEPTION_SYSTEM = ("You read one drone camera frame description from a security patrol and list what is in it. "
                     "Never guess details that are not stated. A named model implies its make (F150 -> Ford). "
                     "Use kind 'unclear' when the text says the shape is unclear.")


def parse_frame_llm(text):
    from .perception import canonical_garment, parse_frame
    out = generate(text, system=PERCEPTION_SYSTEM, json_schema=DET_SCHEMA, temperature=0)
    if out is None:
        return None
    base = parse_frame(text)        # night/spotlight flags are reliable from the header
    dets = []
    for d in out.get("detections", []):
        attrs = {k: d[k] for k in ("color", "make", "model", "plate") if d.get(k)}
        if d.get("clothing"):
            attrs["clothing_raw"] = d["clothing"].lower()
            g = canonical_garment(attrs["clothing_raw"])
            if g:
                attrs["garment"] = g
        act = None if d.get("action") in (None, "none") else d["action"]
        dets.append(Detection(d["kind"], d["label"].lower() if d["kind"] != "vehicle" else d["label"], attrs, act,
                              (d.get("carrying") or None), d.get("state"), int(d.get("count") or 1), raw=text))
    return {"night": base["night"], "spotlight": base["spotlight"], "detections": dets, "notes": []}


CAPTION_SYSTEM = ("You are the camera analyst of a security drone flying over a logistics yard. Describe this aerial "
                  "frame in one line, in this exact style: '<Daylight|IR night view>: <place>. <item>; <item>.' "
                  "Items are people (with clothing and what they are doing), vehicles (colour, type, parked/moving), "
                  "animals, smoke or fire, open gates or doors, and objects like ladders. Say 'unclear shape' if you "
                  "cannot tell what something is. Do not guess makes, plates or intentions you cannot see.")


def caption_frame(jpeg_bytes, place="site"):
    return generate(f"Place: {place}. Describe the frame.", system=CAPTION_SYSTEM, image=jpeg_bytes,
                    model=VISION_MODEL, temperature=0)


def one_sentence(facts: str):
    return generate("Write ONE plain sentence (max 35 words) summarising this drone security log for the property owner. "
                    "Lead with what matters most. No preamble.\n\n" + facts, temperature=0.3)


def answer_with_tools(question, tools, system):
    """Tool-calling Q&A: the SDK runs our Python functions and feeds results back to the model."""
    cl = client()
    if cl is None:
        return None
    from google.genai import types
    try:
        r = cl.models.generate_content(
            model=MODEL, contents=question,
            config=types.GenerateContentConfig(system_instruction=system, tools=tools, temperature=0.1,
                                               automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=6)))
        calls = []
        for h in (r.automatic_function_calling_history or []):
            for p in (h.parts or []):
                if getattr(p, "function_call", None):
                    calls.append({"tool": p.function_call.name, "args": dict(p.function_call.args or {})})
        return {"answer": (r.text or "").strip(), "tool_calls": calls, "model": MODEL}
    except Exception as e:
        print(f"[llm] tool answer failed: {type(e).__name__}: {str(e)[:120]}")
        return None
