/* SkySentry AI operations console. Plain JS, no build step.
   Pages: Live · Incidents · Search · Report · Under the hood. Data comes from the FastAPI backend;
   footage is stock video standing in for the drone camera (see Under the hood › Media & sources). */
"use strict";
const S = { ov: null, cfg: null, man: null, days: {}, day: 1, page: null, sub: null, t: {}, ir: "auto", cam: "video", maps: [], cleanup: [], styleUrl: undefined, chat: [], q: { object: "person" }, verdicts: {} };
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (p, opt) => { const r = await fetch(p, opt); if (!r.ok) throw new Error((await r.text()) || r.status); return r.json(); };
const post = (p, body) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const DAY_START = 21600, DAY_END = 108000, SUNSET = 65700, SUNRISE = 24300;
const SEVS = ["INFO", "WARNING", "CRITICAL", "EMERGENCY"];
const SEV_LABEL = { INFO: "Info", WARNING: "Warning", CRITICAL: "Critical", EMERGENCY: "Emergency" };
const sev = (s) => `<span class="sev ${s}">${SEV_LABEL[s] || s}</span>`;
const pad = (n) => String(n).padStart(2, "0");
const hhmm = (t) => { t = Math.floor(t) % 86400; return `${pad(Math.floor(t / 3600))}:${pad(Math.floor((t % 3600) / 60))}`; };
const hhmmss = (t) => { t = Math.floor(t) % 86400; return `${hhmm(t)}:${pad(t % 60)}`; };
const toT = (s) => { const [h, m] = String(s).split(":").map(Number); return (h < 6 ? h + 24 : h) * 3600 + (m || 0) * 60; };
const isNight = (t) => (t % 86400) >= SUNSET || (t % 86400) < SUNRISE;
const zname = (z) => S.ov.site.zones[z]?.name || z;
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const KIND = { loitering: "Loitering", intrusion: "Fence intrusion", after_hours_person: "Person after hours", after_hours_vehicle: "Vehicle after hours",
  repeat_vehicle: "Vehicle came back", theft: "Theft from container", fire_smoke: "Smoke or fire", gate_open: "Gate left open", door_open: "Door left open",
  drone_safety: "Drone safety", tampering: "Attempted entry" };
const kindName = (k) => KIND[k] || cap(String(k).replace(/_/g, " "));
const dateOf = (D, t) => { const [y, m, d] = D.date.split("-").map(Number); const x = new Date(Date.UTC(y, m - 1, d + (t >= 86400 ? 1 : 0))); return x.toISOString().slice(0, 10); };
const shortDate = (iso) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const firstSentence = (m) => { const i = m.indexOf(". "); return i > 0 ? m.slice(0, i + 1) : m; };
const restSentences = (m) => { const i = m.indexOf(". "); return i > 0 ? m.slice(i + 2) : ""; };
const ICON = {
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.5l13 7.5-13 7.5z"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M6.5 4.5h4v15h-4zM13.5 4.5h4v15h-4z"/></svg>',
  speak: '<svg viewBox="0 0 24 24"><path d="M4 9.5v5h4l5 4v-13l-5 4z"/><path d="M16.5 9a4.2 4.2 0 0 1 0 6"/></svg>',
  next: '<svg viewBox="0 0 24 24"><path d="M5 5l9 7-9 7zM16 5v14"/></svg>',
  fit: '<svg viewBox="0 0 24 24"><path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M20 20l-4.8-4.8"/></svg>',
  mic: '<svg viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21"/></svg>',
  expand: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/></svg>',
  print: '<svg viewBox="0 0 24 24"><path d="M7 9V4h10v5M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2"/><path d="M7 14h10v6H7z"/></svg>',
  drone: '<svg viewBox="0 0 24 24"><circle cx="5" cy="5" r="3"/><circle cx="19" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/><rect x="9" y="9" width="6" height="6" rx="1.5"/></svg>',
};

function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on"); clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("on"), 2600); }
function speak(text) {
  if (!("speechSynthesis" in window)) return toast("This browser can't speak.");
  speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text.replace(/\[D\d-\d{4}\]/g, ""));
  u.rate = 1.03; speechSynthesis.speak(u);
}
async function getDay(d) { if (!S.days[d]) { S.days[d] = await api(`/api/day/${d}`); S.days[d].fidx = Object.fromEntries(S.days[d].frames.map((f) => [f.id, f])); } return S.days[d]; }
const frameCache = {};
const getFrame = async (fid) => (frameCache[fid] ||= api(`/api/frame/${fid}`));

/* ================= footage: which picture stands in for a frame ================= */
const PERSON_RE = /\b(person|people|man|woman|men|someone|guard|figure|intruder|rider|worker|loiter\w*)\b/i;
const VEHICLE_RE = /\b(car|cars|truck|van|vehicle|pickup|scooter|motorcycle|bike|tanker|forklift|suv|hatchback|lorry|jeep|nexon|swift|activa|f150|prima)\b/i;
function sceneFor(f) {
  const z = S.man.zones[f.zone] || S.man.zones.dock;
  const night = f.night ?? isNight(f.t);
  let key = PERSON_RE.test(f.text || "") ? z.person : VEHICLE_RE.test(f.text || "") ? z.vehicle : (!night && z.day ? z.day : z.default);
  if (!night && z.day && key === z.default) key = z.day;
  const vs = S.man.variants?.[key];
  if (vs) key = vs[[...String(f.id || f.t)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % vs.length];
  const scene = S.man.scenes[key];
  // play the scene's own clip, unless the clip shows people and the frame says nobody is there
  const c = scene.clip && S.man.clips[scene.clip];
  const clip = c && (PERSON_RE.test(f.text || "") || !c.tracks.some((t) => t.label === "person")) ? scene.clip : null;
  return { key, scene, clip, night, focus: PERSON_RE.test(f.text || "") };
}
function irOn(f, scene, override) {
  const mode = override || S.ir;
  if (scene?.ir_native) return false;           // already a thermal picture
  if (mode === "rgb") return false;
  if (mode === "ir") return true;
  const night = f ? (f.night ?? isNight(f.t)) : false;
  return night && !scene?.night;                 // real night footage stays as it is
}
const thumbFor = (f) => { const { scene } = sceneFor(f); return { src: scene.thumb, ir: irOn(f, scene) }; };

class MediaView {
  constructor(el) {
    this.el = el; el.classList.add("media");
    el.innerHTML = `<div class="layer stage"></div><div class="boxes"></div><div class="hud"></div>`;
    this.stage = $(".stage", el); this.boxes = $(".boxes", el); this.hudEl = $(".hud", el);
    this.nat = null; this.tracks = null; this.raf = null; this.cur = null;
    this.ro = new ResizeObserver(() => this.layout()); this.ro.observe(el);
  }
  still(scene, { ir = false, kb = false, focus = false } = {}) {
    const key = "s:" + scene.src + (focus ? ":f" : "");
    this.el.classList.toggle("ir", ir);
    if (this.cur === key) return;
    this.setFocus(focus ? scene.boxes.filter((b) => b.label === "person").map((b) => b.box) : []);
    this.stopClip(); this.cur = key;
    this.stage.innerHTML = `<img class="frame${kb ? " kb" : ""}" src="${scene.src}" alt="${esc(scene.description)}">`;
    this.nat = { w: scene.w, h: scene.h }; this.tracks = null;
    this.drawBoxes(scene.boxes);
    this.layout();
  }
  clip(id, { ir = false, focus = false } = {}) {
    const c = S.man.clips[id], key = "c:" + id + (focus ? ":f" : "");
    this.el.classList.toggle("ir", ir);
    if (this.cur === key) return;
    this.setFocus(focus ? c.tracks.filter((t) => t.label === "person").flatMap((t) => t.pts.map((p) => p.slice(1))) : []);
    this.stopClip(); this.cur = key;
    this.stage.innerHTML = `<video class="frame" src="${c.src}" poster="${c.poster}" muted loop playsinline autoplay preload="auto" aria-label="${esc(c.description)}"></video>`;
    this.video = $("video", this.stage); this.nat = { w: 1280, h: 720 }; this.tracks = c.tracks;
    this.video.play().catch(() => {});
    this.boxes.innerHTML = ""; this.layout();
    const tick = () => { this.drawTracks(); this.raf = requestAnimationFrame(tick); };
    this.raf = requestAnimationFrame(tick);
  }
  setFocus(boxes) {
    // zoom toward the people the detector found, like a gimbal zoom; boxes are [x, y, w, h] in 0..1
    if (!boxes.length) { this.fx = 0.5; this.fy = 0.5; this.zoom = 1; return; }
    const x0 = Math.min(...boxes.map((b) => b[0])), y0 = Math.min(...boxes.map((b) => b[1]));
    const x1 = Math.max(...boxes.map((b) => b[0] + b[2])), y1 = Math.max(...boxes.map((b) => b[1] + b[3]));
    this.fx = (x0 + x1) / 2; this.fy = (y0 + y1) / 2;
    this.zoom = Math.max(1, Math.min(2.2, 0.55 / Math.max(x1 - x0, y1 - y0, 0.05)));
  }
  stopClip() { if (this.raf) cancelAnimationFrame(this.raf); this.raf = null; if (this.video) { this.video.pause(); this.video.removeAttribute("src"); this.video.load(); this.video = null; } }
  layout() {
    if (!this.nat) return;
    const W = this.el.clientWidth, H = this.el.clientHeight, s = Math.max(W / this.nat.w, H / this.nat.h) * (this.zoom || 1);
    const w = this.nat.w * s, h = this.nat.h * s;
    const l = Math.min(0, Math.max(W - w, W / 2 - (this.fx ?? 0.5) * w)), t = Math.min(0, Math.max(H - h, H / 2 - (this.fy ?? 0.5) * h));
    const css = `left:${l}px;top:${t}px;width:${w}px;height:${h}px`;
    const m = $(".frame", this.stage); if (m) m.style.cssText = css;
    this.boxes.style.cssText = css; this.bw = w;
  }
  box(b, id = "") {
    const [x, y, w, h] = b.box, tiny = w * (this.bw || 600) < 34;
    return `<div class="bx ${b.label === "person" ? "person" : ""}${tiny ? " tiny" : ""}" data-id="${id}" style="left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%"><b>${b.label} ${b.conf.toFixed(2)}</b></div>`;
  }
  drawBoxes(list) { this.boxes.innerHTML = (list || []).map((b) => this.box(b)).join(""); }
  drawTracks() {
    if (!this.video || !this.tracks) return;
    const tc = this.video.currentTime, out = [];
    for (const tr of this.tracks) {
      const p = tr.pts; if (tc < p[0][0] || tc > p[p.length - 1][0] + 0.2) continue;
      let k = p.findIndex((q) => q[0] > tc); if (k === -1) k = p.length - 1;
      const a = p[Math.max(0, k - 1)], b = p[k], f = b[0] === a[0] ? 0 : Math.min(1, Math.max(0, (tc - a[0]) / (b[0] - a[0])));
      out.push({ label: tr.label, conf: tr.conf, box: [1, 2, 3, 4].map((i) => a[i] + (b[i] - a[i]) * f), id: tr.id });
    }
    this.boxes.innerHTML = out.map((b) => this.box(b, b.id)).join("");
  }
  hud(html) { this.hudEl.innerHTML = html; }
  destroy() { this.stopClip(); this.ro.disconnect(); }
}
function showFrame(mv, f, irMode) {
  const sc = sceneFor(f); mv.still(sc.scene, { ir: irOn(f, sc.scene, irMode), focus: sc.focus }); return sc;
}

/* ================= map ================= */
const FALLBACK_STYLE = { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#0c1117" } }] };
async function styleUrl() {
  if (S.styleUrl !== undefined) return S.styleUrl;
  S.styleUrl = null;
  const k = S.cfg?.maptiler_key;
  if (!k) return null;
  for (const id of [...new Set([S.cfg.map_style || "satellite-v4", "satellite", "hybrid"])]) {
    const u = `https://api.maptiler.com/maps/${id}/style.json?key=${encodeURIComponent(k)}`;
    try { const r = await fetch(u); if (r.ok) { S.styleUrl = u; break; } } catch (e) { /* offline */ }
  }
  return S.styleUrl;
}
const LABEL_SIDE = { main_gate: "left", west_fence: "left", office: "left", fuel_tank: "bottom", parking: "right", loading_bay: "right" };
const zoneLL = (z) => S.ov.geo.zones[z] || S.ov.geo.center;
function siteBounds() {
  const c = S.ov.geo.perimeter.geometry.coordinates[0];
  return [[Math.min(...c.map((p) => p[0])), Math.min(...c.map((p) => p[1]))], [Math.max(...c.map((p) => p[0])), Math.max(...c.map((p) => p[1]))]];
}
async function makeMap(el, { compact = false, labels = true, onIncident } = {}) {
  const geo = S.ov.geo, url = await styleUrl();
  if (typeof maplibregl === "undefined") { el.innerHTML = '<div class="map-note">Map library failed to load.</div>'; return null; }
  const map = new maplibregl.Map({ container: el, style: url || FALLBACK_STYLE, bounds: siteBounds(), fitBoundsOptions: { padding: compact ? 18 : 46 },
    minZoom: 12, maxZoom: 19.4, attributionControl: false, dragRotate: false, pitchWithRotate: false, renderWorldCopies: false });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.AttributionControl({ compact: true, customAttribution: 'Yard outline © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors · yard, events and drone simulated' }), "bottom-right");
  if (!compact) map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  const host = el.parentElement;
  if (url) host.insertAdjacentHTML("beforeend", `<a class="mt-logo" href="https://www.maptiler.com" target="_blank" rel="noopener"><img src="https://api.maptiler.com/resources/logo.svg" alt="MapTiler logo"></a>`);
  else host.insertAdjacentHTML("beforeend", S.cfg?.maptiler_key ? `<div class="map-note">Satellite imagery could not load.<br><span class="muted">Check the network and the MapTiler key's allowed domains. Overlays still show.</span></div>` : `<div class="map-note">Satellite imagery needs a MapTiler key.<br><span class="muted">Set <span class="mono">MAPTILER_API_KEY</span> (see <span class="mono">.env.example</span>). Overlays still show.</span></div>`);
  let tileErr = 0;
  map.on("error", (e) => { if (++tileErr === 6 && url) host.insertAdjacentHTML("beforeend", `<div class="map-note">Satellite tiles are not loading.<br><span class="muted">Check the MapTiler key and its allowed domains.</span></div>`); });
  map.on("load", () => {
    const fc = (feats) => ({ type: "FeatureCollection", features: feats });
    map.addSource("perimeter", { type: "geojson", data: geo.perimeter });
    map.addSource("buildings", { type: "geojson", data: fc(geo.buildings) });
    map.addSource("road", { type: "geojson", data: geo.access_road });
    const route = ["dock", ...S.ov.site.patrol.route, "dock"].map(zoneLL);
    map.addSource("route", { type: "geojson", data: { type: "Feature", geometry: { type: "LineString", coordinates: route } } });
    map.addLayer({ id: "perim-fill", type: "fill", source: "perimeter", paint: { "fill-color": "#60A5FA", "fill-opacity": 0.06 } });
    map.addLayer({ id: "perim-glow", type: "line", source: "perimeter", paint: { "line-color": "#60A5FA", "line-width": 7, "line-opacity": 0.16, "line-blur": 3 } });
    map.addLayer({ id: "perim", type: "line", source: "perimeter", paint: { "line-color": "#FFFFFF", "line-width": 2, "line-dasharray": [3, 1.6] } });
    map.addLayer({ id: "bld", type: "line", source: "buildings", paint: { "line-color": "#ffffff", "line-width": 1.1, "line-opacity": 0.55 } });
    map.addLayer({ id: "road", type: "line", source: "road", paint: { "line-color": "#f6b544", "line-width": 1.6, "line-opacity": 0.7, "line-dasharray": [2, 2] } });
    map.addLayer({ id: "route", type: "line", source: "route", paint: { "line-color": "#67E8F9", "line-width": 1.4, "line-opacity": 0.75, "line-dasharray": [1, 2.2] } });
  });
  const mk = (html, ll, anchor = "center") => { const d = document.createElement("div"); d.innerHTML = html; const m = new maplibregl.Marker({ element: d.firstElementChild, anchor }).setLngLat(ll).addTo(map); return m; };
  if (labels) {
    for (const [z, ll] of Object.entries(geo.zones)) {
      if (z === "dock") continue;
      const k = S.ov.site.zones[z]?.kind || "internal", side = LABEL_SIDE[z] || "right";
      mk(`<div class="zm ${k} ${side}" title="${esc(zname(z))}"><i></i><span>${esc(cap(zname(z)))}</span></div>`, ll, { right: "left", left: "right", top: "bottom", bottom: "top" }[side]);
    }
    for (const b of geo.buildings) {
      const c = b.geometry.coordinates[0].slice(0, -1), ll = [c.reduce((a, p) => a + p[0], 0) / c.length, c.reduce((a, p) => a + p[1], 0) / c.length];
      mk(`<div class="bm">${esc(b.properties.name)}</div>`, ll);
    }
  }
  const box = map.getContainer();
  const lbl = () => { const zm = map.getZoom(); box.classList.toggle("nolabels", zm < (compact ? 15.6 : 14.9)); box.classList.toggle("nobld", zm < 16.9); };
  map.on("zoom", lbl); lbl();
  const dockM = mk(`<div class="zm entry" title="Drone dock"><i style="background:#0b1f1d;border-color:#60A5FA"></i><span>Dock</span></div>`, zoneLL("dock"), "left");
  let drone = null, incs = [];
  const api_ = {
    map,
    drone(z, show = true) {
      if (!show) { if (drone) { drone.remove(); drone = null; } return; }
      if (!drone) drone = mk(`<div class="dm"><span class="halo"></span><span class="core">${ICON.drone}</span></div>`, zoneLL(z));
      drone.setLngLat(zoneLL(z));
    },
    incidents(list) {
      incs.forEach((m) => m.remove());
      incs = list.map((a) => {
        const m = mk(`<div class="im ${a.severity}${a.old ? " old" : ""}" title="${esc(a.time + " · " + firstSentence(a.message))}"><span class="p"></span><span class="c">!</span></div>`, zoneLL(a.zone));
        if (onIncident) m.getElement().onclick = (e) => { e.stopPropagation(); onIncident(a); };
        return m;
      });
    },
    focus(z, zoom = 17.6) { map.easeTo({ center: zoneLL(z), zoom, duration: 700 }); },
    fit() { map.fitBounds(siteBounds(), { padding: compact ? 18 : 46, duration: 600 }); },
  };
  S.maps.push(map);
  return api_;
}

Object.assign(ICON, {
  spark: '<svg viewBox="0 0 24 24"><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg>',
  x: '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>',
  right: '<svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  left: '<svg viewBox="0 0 24 24"><path d="M15 6l-6 6 6 6"/></svg>',
  redo: '<svg viewBox="0 0 24 24"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5"/></svg>',
  hand: '<svg viewBox="0 0 24 24"><path d="M8 13V5.5a1.5 1.5 0 0 1 3 0V11M11 10.5V4a1.5 1.5 0 0 1 3 0v7M14 10.5V5.5a1.5 1.5 0 0 1 3 0V14c0 4-2.5 7-6.5 7S5 18 4 15l-1.5-3.5a1.5 1.5 0 0 1 2.6-1.4L8 13"/></svg>',
  home: '<svg viewBox="0 0 24 24"><path d="M3 11l9-7 9 7M5 10v10h14V10"/></svg>',
  report: '<svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="2.5"/><path d="M9 8h6M9 12h6M9 16h3.5"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  minus: '<svg viewBox="0 0 24 24"><path d="M5 12h14"/></svg>',
  pin: '<svg viewBox="0 0 24 24"><path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  eye: '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  target: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 1v3M12 20v3M1 12h3M20 12h3"/></svg>',
  share: '<svg viewBox="0 0 24 24"><path d="M12 3v12M7 8l5-5 5 5M5 14v5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-5"/></svg>',
  brain: '<svg viewBox="0 0 24 24"><path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V5a2 2 0 0 0-3-1zM15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1"/></svg>',
  flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4M5 4h11l-2 4 2 4H5"/></svg>',
});
const SEV_DOT = { INFO: "#98A2B3", WARNING: "#F79009", CRITICAL: "#D92D20", EMERGENCY: "#9E1A1A" };
const local = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
const setLocal = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } };
const ACT_LABEL = (a) => a.kind === "talk_down" ? "speaker warning" : a.kind === "call" ? "call police and guard" : a.kind === "hover" ? "hold overhead" : "ask the guard to check";
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function listen(onText) {
  if (!SR) return toast("Voice input needs Chrome or Edge.");
  const r = new SR(); r.lang = "en-IN"; r.onresult = (e) => onText(e.results[0][0].transcript); r.start(); toast("Listening…");
}

/* ================= aerial site view (default map) ================= */
class Aerial {
  constructor(el, opt = {}) {
    this.el = el; this.o = { controls: true, labels: true, route: true, fence: true, toggle: true, ...opt };
    const A = S.aer; this.W = A.size[0]; this.H = A.size[1];
    this.fx = (opt.focus || A.focus)[0]; this.fy = (opt.focus || A.focus)[1]; this.z = opt.zoom || 1;
    const pts = (arr) => arr.map((p) => p.join(",")).join(" ");
    const route = ["dock", ...S.ov.site.patrol.route, "dock"].map((z) => A.zones[z]).filter(Boolean);
    el.classList.add("aerial");
    el.innerHTML = `<div class="aer-layer"><img src="/static/media/aerial.jpg" alt="Aerial view of the site" draggable="false"><div class="aer-shade"></div>
      <svg viewBox="0 0 ${this.W} ${this.H}" preserveAspectRatio="none" aria-hidden="true">
        ${this.o.fence ? `<polyline class="fence" points="${pts(A.fence)}"/><polyline class="fence" points="${pts(A.west_fence)}"/>` : ""}
        ${this.o.route ? `<polyline class="route" points="${pts(route)}"/>` : ""}<g class="links"></g></svg>
      <div class="aer-pins"></div><div class="aer-dyn"></div></div>
      ${this.o.controls ? `<div class="aer-ctl"><div class="stackbtn"><button data-z="1" aria-label="Zoom in">${ICON.plus}</button><button data-z="-1" aria-label="Zoom out">${ICON.minus}</button></div>
        <button class="round" aria-label="North up" title="North up"><svg viewBox="0 0 30 30"><circle cx="15" cy="15" r="13" fill="none" stroke="#D0D5DD"/><path d="M15 3l4 12h-8z" fill="#D92D20"/><path d="M15 27l4-12h-8z" fill="#667085"/></svg></button>
        <button class="single" data-fit aria-label="Show the whole site" title="Show the whole site">${ICON.target}</button></div>` : ""}
      ${this.o.toggle ? `<div class="aer-mode" role="group" aria-label="Map type"><button class="on" data-m="aerial">Aerial</button><button data-m="sat">Satellite</button></div>` : ""}
      <div class="aer-credit">${esc(A.credit.split(".")[0])}</div>`;
    this.layer = $(".aer-layer", el); this.pinsEl = $(".aer-pins", el); this.dyn = $(".aer-dyn", el);
    if (this.o.labels) this.labels(this.o.labels === true ? null : this.o.labels);
    this.ro = new ResizeObserver(() => this.layout()); this.ro.observe(el);
    $$(".aer-ctl [data-z]", el).forEach((b) => (b.onclick = () => { this.z = Math.max(1, Math.min(2.6, this.z * (+b.dataset.z > 0 ? 1.3 : 1 / 1.3))); this.layout(); }));
    const fit = $(".aer-ctl [data-fit]", el); if (fit) fit.onclick = () => { this.z = 1; [this.fx, this.fy] = A.focus; this.layout(); };
    // drag to pan, wheel to zoom
    el.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button,.pin,.aer-mode,.inc")) return;
      const sx = e.clientX, sy = e.clientY, fx = this.fx, fy = this.fy; el.setPointerCapture(e.pointerId); el.classList.add("dragging");
      el.onpointermove = (ev) => { this.fx = fx - (ev.clientX - sx) / this.s; this.fy = fy - (ev.clientY - sy) / this.s; this.layout(); };
      el.onpointerup = () => { el.onpointermove = null; el.classList.remove("dragging"); };
    });
    el.addEventListener("wheel", (e) => { if (!this.o.controls) return; e.preventDefault(); this.z = Math.max(1, Math.min(2.6, this.z * (e.deltaY < 0 ? 1.12 : 1 / 1.12))); this.layout(); }, { passive: false });
    $$(".aer-mode button", el).forEach((b) => (b.onclick = () => this.mode(b.dataset.m)));
    this.layout();
  }
  layout() {
    const W = this.el.clientWidth, H = this.el.clientHeight; if (!W || !H) return;
    const s = Math.max(W / this.W, H / this.H) * this.z; this.s = s;
    const dw = this.W * s, dh = this.H * s;
    const ox = Math.min(Math.max(this.fx * s - W / 2, 0), dw - W), oy = Math.min(Math.max(this.fy * s - H / 2, 0), dh - H);
    this.fx = (ox + W / 2) / s; this.fy = (oy + H / 2) / s;
    this.layer.style.cssText = `width:${dw}px;height:${dh}px;transform:translate(${-ox}px,${-oy}px)`;
  }
  at(z) { const p = S.aer.zones[z]; return p ? `left:${(p[0] / this.W) * 100}%;top:${(p[1] / this.H) * 100}%` : "display:none"; }
  labels(only) {
    const zs = Object.keys(S.aer.zones).filter((z) => z !== "dock" && (!only || only.includes(z)));
    this.pinsEl.innerHTML = zs.map((z) => `<div class="pin lbl" data-z="${z}" style="${this.at(z)}"><i></i><span>${esc(cap(zname(z)))}</span></div>`).join("")
      + `<div class="pin dock" style="${this.at("dock")}" title="Drone dock">${ICON.home}</div>`;
  }
  hideLabels(zs) { $$(".pin.lbl", this.pinsEl).forEach((p) => (p.hidden = zs.includes(p.dataset.z))); }
  render({ drone, droneLabel, incidents = [], counts = null, link = null } = {}) {
    let h = "";
    for (const a of incidents) {
      const card = a.label ? `<div class="icard ${a.severity}"><b>${esc(a.label)}</b><span>${esc(a.sub || "")}</span></div>` : "";
      h += `<div class="inc ${a.severity}${a.old ? " old" : ""}" style="${this.at(a.zone)}" data-inc="${a.incident_id || ""}" title="${esc(a.title || a.label || "")}"><span class="ring"></span><span class="dot">!</span>${card}</div>`;
    }
    if (counts) for (const [z, n] of Object.entries(counts)) h += `<button class="count${counts._hot === z ? " hot" : ""}" data-z="${z}" style="${this.at(z)}"><b>${n}</b><span>${esc(cap(zname(z)))}</span></button>`;
    if (drone) h += `<div class="dronepin" style="${this.at(drone)}"><span class="core">${ICON.drone}</span>${droneLabel ? `<div class="dlabel">${droneLabel}</div>` : ""}</div>`;
    this.dyn.innerHTML = h;
    this.hideLabels([...incidents.map((a) => a.zone), ...(counts ? Object.keys(counts) : [])]);
    const g = $("svg .links", this.layer);
    if (link) { const [p, q] = [S.aer.zones[link[0]], S.aer.zones[link[1]]]; g.innerHTML = `<path class="link" d="M${p[0]},${p[1]} Q${(p[0] + q[0]) / 2 - 40},${(p[1] + q[1]) / 2 - 30} ${q[0]},${q[1]}"/>`; } else g.innerHTML = "";
    if (this.o.onIncident) $$(".inc", this.dyn).forEach((el) => (el.onclick = () => el.dataset.inc && this.o.onIncident(el.dataset.inc)));
    if (this.o.onZone) $$(".count", this.dyn).forEach((el) => (el.onclick = () => this.o.onZone(el.dataset.z)));
  }
  async mode(m) {
    $$(".aer-mode button", this.el).forEach((b) => b.classList.toggle("on", b.dataset.m === m));
    $(".sat-host", this.el)?.remove();
    if (m !== "sat") return;
    const host = document.createElement("div"); host.className = "sat-host"; host.innerHTML = '<div class="map"></div>';
    this.el.insertBefore(host, $(".aer-mode", this.el));
    this.sat = await makeMap($(".map", host), { onIncident: this.o.onIncident ? (a) => this.o.onIncident(a.incident_id) : null });
    if (this.sat && this.last) { this.sat.incidents(this.last.incidents || []); if (this.last.drone) this.sat.drone(this.last.drone); }
  }
  update(args) { this.last = args; this.render(args); if (this.sat && $(".sat-host", this.el)) { this.sat.incidents(args.incidents || []); if (args.drone) this.sat.drone(args.drone); } }
  focusZone(z, zoom = 1.6) { const p = S.aer.zones[z]; if (!p) return; [this.fx, this.fy] = p; this.z = zoom; this.layout(); }
  destroy() { this.ro.disconnect(); }
}

/* ================= router ================= */
const PAGES = { live: pageLive, incidents: pageIncidents, search: pageSearch, report: pageReport, hood: pageHood };
const CRUMBS = { live: ["Live"], incidents: ["Incidents"], search: ["Search"], report: ["Reports", "Night report"], hood: ["Under the hood"] };
function cleanup() {
  S.cleanup.forEach((f) => { try { f(); } catch (e) { /* ignore */ } }); S.cleanup = [];
  S.maps.forEach((m) => { try { m.remove(); } catch (e) { /* ignore */ } }); S.maps = [];
  if (S.live?.timer) clearInterval(S.live.timer); S.live = null;
  speechSynthesis?.cancel?.();
}
async function route() {
  const [page, sub] = (location.hash.slice(1) || "live").split("/");
  const p = PAGES[page] ? page : "live";
  cleanup();
  S.page = p; S.sub = sub ? decodeURIComponent(sub) : null;
  if (!$("#drawer").hidden) $("#drawer-x").click();
  $$(".rail a[data-page]").forEach((a) => a.classList.toggle("active", a.dataset.page === p));
  $("#crumbs").innerHTML = CRUMBS[p].map((c, i, a) => `<span class="${i === a.length - 1 ? "cur" : ""}">${c}</span>`).join('<span class="sep">/</span>');
  document.body.dataset.page = p;
  if (p !== "live") headerStatus();
  $("#view").innerHTML = '<div class="empty">Loading…</div>';
  try { await PAGES[p](S.sub); } catch (e) { console.error(e); $("#view").innerHTML = `<div class="page"><div class="card pad">Something went wrong: ${esc(e.message)}</div></div>`; }
}
const go = (h) => { if (location.hash.slice(1) === h) route(); else location.hash = h; };
function dayPicker() {
  const sel = $("#daypick");
  sel.innerHTML = S.ov.days.map((d) => `<option value="${d.day}"${d.day === S.day ? " selected" : ""}>Night ${d.day} · ${d.day === 3 ? "held out" : shortDate(d.date)}</option>`).join("");
  sel.onchange = () => { S.day = +sel.value; setLocal("as-day", S.day); navBadge(); go(S.page === "incidents" ? "incidents" : S.page); };
}
async function navBadge() {
  const D = await getDay(S.day);
  const real = D.incidents.filter((i) => i.severity !== "INFO");
  const b = $("#nav-badge"); b.hidden = !real.length; b.textContent = real.length;
}
async function headerStatus() {
  const D = await getDay(S.day), sc = D.score;
  const el = $("#status"); el.className = "status ok";
  el.innerHTML = `<i></i>${sc.found} of ${sc.expected} real incidents found`;
  el.title = `Scored against the answer key written before the agent was built · ${sc.false_alarms} false alarms`;
}
function seg(id, items, cur) { return `<div class="seg" id="${id}" role="group">${items.map(([v, l]) => `<button data-v="${v}" class="${v === cur ? "on" : ""}">${l}</button>`).join("")}</div>`; }
function bindSeg(id, fn) { $$(`#${id} button`).forEach((b) => (b.onclick = () => { $$(`#${id} button`).forEach((x) => x.classList.toggle("on", x === b)); fn(b.dataset.v); })); }
function chatHtml(list) {
  return list.map((m) => m.who === "me" ? `<div class="bubble me">${esc(m.text)}</div>` : `<div class="bubble">${m.html || esc(m.text)}</div>`).join("");
}
async function askAgent(q, ctx = "") {
  const r = await post("/api/ask", { question: q + ctx });
  const ids = [...new Set((r.answer.match(/D\d-\d{4}/g) || []))];
  return { q, a: r.answer, ids, tools: r.tool_calls, src: r.source, html: esc(r.answer).replace(/\[?(D\d-\d{4})\]?/g, `<a data-f="$1">$1</a>`) };
}
const bindFrameLinks = (root) => $$("[data-f]", root).forEach((b) => (b.onclick = (e) => { e.preventDefault(); openFrame(b.dataset.f); }));

/* ================= LIVE ================= */
const pct = (t) => ((t - DAY_START) / (DAY_END - DAY_START)) * 100;
const sevColor = (s) => SEV_DOT[s];
function headingTo(a, b) {
  if (!a || !b || a.zone === b.zone) return 0;
  const p = zoneLL(a.zone), q = zoneLL(b.zone);
  const dx = (q[0] - p[0]) * Math.cos((p[1] * Math.PI) / 180), dy = q[1] - p[1];
  return Math.round(((Math.atan2(dx, dy) * 180) / Math.PI + 360) % 360);
}
function detChips(dets) {
  const d = (dets || []).filter((x) => x.kind !== "fixture" || x.state);
  if (!d.length) return '<span class="muted">Nothing of interest</span>';
  return d.map((x) => `<span class="tag ${x.kind === "person" ? "warn" : x.kind === "fixture" ? "" : "accent"}">${esc(x.kind === "fixture" ? `${x.label}: ${x.state}` : (x.name || x.label) + (x.action ? " · " + x.action : "") + (x.carrying ? " · carrying " + x.carrying : ""))}</span>`).join("");
}
function flights(frames) {
  const out = []; let cur = null;
  for (const f of frames) { if (!cur || f.t - cur.end > 600) { cur = { start: f.t, end: f.t, recheck: f.mode === "recheck" }; out.push(cur); } else { cur.end = f.t; cur.recheck ||= f.mode === "recheck"; } }
  return out;
}
function compass(hdg) {
  const ticks = Array.from({ length: 24 }, (_, i) => i * 15).map((a) => `<line x1="40" y1="${a % 90 ? 8 : 6}" x2="40" y2="12" stroke="#fff" stroke-opacity="${a % 90 ? 0.5 : 0.95}" stroke-width="${a % 90 ? 1 : 1.6}" transform="rotate(${a - hdg} 40 40)"/>`).join("");
  const letters = [[0, "N"], [90, "E"], [180, "S"], [270, "W"]].map(([a, L]) => `<text x="40" y="22" text-anchor="middle" font-size="9" font-weight="700" fill="${L === "N" ? "#F97066" : "#fff"}" font-family="Inter" transform="rotate(${a - hdg} 40 40)">${L}</text>`).join("");
  return `<div class="rose"><svg viewBox="0 0 80 80" aria-label="Heading ${hdg}°"><circle cx="40" cy="40" r="36" fill="rgba(255,255,255,.06)" stroke="rgba(255,255,255,.35)"/>${ticks}${letters}<path d="M40 27 L47 48 L40 44 L33 48 Z" fill="#22D3EE"/><circle cx="40" cy="40" r="2" fill="#fff"/></svg><span class="hdg">${pad(hdg).padStart(3, "0")}°</span></div>`;
}
const readout = (k, v, u = "") => `<div class="ro"><span>${k}</span><b>${v}<small>${u}</small></b></div>`;

async function pageLive() {
  const D = await getDay(S.day);
  const firstAlert = D.alerts.find((a) => SEVS.indexOf(a.severity) >= 2) || D.alerts.find((a) => a.severity !== "INFO");
  const t0 = S.t[S.day] ?? (firstAlert ? firstAlert.t + 15 : 20 * 3600);
  const V = Object.fromEntries(D.verdicts.map((v) => [v.incident, v]));
  // timeline layers (static for the night)
  const hours = Array.from({ length: 13 }, (_, i) => DAY_START + i * 7200).map((t) => `<span style="left:${pct(t)}%">${pad(Math.floor((t % 86400) / 3600))}</span>`).join("");
  const sky = `linear-gradient(90deg, #8DA3E8 0%, #F6CF85 ${pct(24300)}%, #BFDBFE ${pct(31000)}%, #BFDBFE ${pct(60500)}%, #F4B26B ${pct(65700)}%, #24356E ${pct(69500)}%, #0C1534 ${pct(90000)}%, #24356E ${pct(103000)}%, #8DA3E8 100%)`;
  const evThumb = (a) => { const f = D.fidx[a.evidence?.[0]]; return f ? thumbFor(f) : null; };
  const thumbs = D.alerts.filter((a) => a.severity !== "INFO").filter((a, i, arr) => !arr.slice(0, i).some((b) => Math.abs(b.t - a.t) < 5400)).map((a) => { const th = evThumb(a); return th ? `<button class="tthumb ${a.severity}" style="left:${pct(a.t)}%" data-t="${a.t}" title="${esc(a.time + " · " + firstSentence(a.message))}"><img class="${th.ir ? "ir" : ""}" src="${th.src}" alt=""></button>` : ""; }).join("");
  const marks = D.alerts.map((a) => `<span class="dia ${a.severity}" style="left:${pct(a.t)}%" data-t="${a.t}" title="${esc(a.time + " · " + firstSentence(a.message))}"></span>`).join("");
  const BIN = 1800, nb = Math.ceil((DAY_END - DAY_START) / BIN), bins = new Array(nb).fill(0);
  D.frames.forEach((f) => { if (PERSON_RE.test(f.text) || VEHICLE_RE.test(f.text)) bins[Math.min(nb - 1, Math.floor((f.t - DAY_START) / BIN))]++; });
  const mx = Math.max(1, ...bins), X = (i) => ((i + 0.5) / nb) * 300, Y = (v) => 30 - (v / mx) * 27;
  const line = bins.map((v, i) => i ? `S${(X(i) - 300 / nb / 2).toFixed(1)},${Y(v).toFixed(1)} ${X(i).toFixed(1)},${Y(v).toFixed(1)}` : `M${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
  const act = `<svg viewBox="0 0 300 30" preserveAspectRatio="none"><defs><linearGradient id="ga" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#2563EB" stop-opacity=".42"/><stop offset="1" stop-color="#2563EB" stop-opacity="0"/></linearGradient></defs><path d="M0,30 ${line.replace(/^M/, "L")} L300,30 Z" fill="url(#ga)"/><path d="${line}" fill="none" stroke="#2563EB" stroke-width="1.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
  const FL = flights(D.frames);
  const pat = FL.map((f) => `<span class="flight${f.recheck ? " rc" : ""}" style="left:${pct(f.start)}%;width:max(4px,${pct(f.end) - pct(f.start)}%)" title="${hhmm(f.start)}–${hhmm(f.end)}${f.recheck ? " · second look" : ""}"></span>`).join("");
  const real = D.verdicts.filter((v) => v.verdict === "confirmed").length;

  $("#view").innerHTML = `
  <div class="live">
    <aside class="card queue" aria-label="Needs your attention">
      <div class="qhead"><h2>Needs your attention</h2><span class="qcount" id="q-count">0</span></div>
      <div class="qlist" id="qlist"></div>
      <section class="agentcard" aria-label="Ask the agent">
        <div class="ah">${ICON.spark}Ask the agent<button class="icon-btn mini" id="say-line" title="Read aloud" aria-label="Read aloud">${ICON.speak}</button></div>
        <div class="chat" id="chat"></div>
        <form id="chatf"><input class="glassw" id="chatq" placeholder="Ask anything about tonight…" autocomplete="off" aria-label="Ask the agent"><button class="sendbtn" aria-label="Send">${ICON.right}</button></form>
      </section>
    </aside>
    <section class="hero" aria-label="Site">
      <div id="aer"></div>
      <div class="sitechip"><i></i>${esc(S.ov.site.name || "Kestrel Logistics Yard")}</div>
      <div class="legend"><span><i class="lf"></i>Fence</span><span><i class="lr"></i>Patrol route</span></div>
    </section>
    <section class="card cam" aria-label="Drone camera">
      <div class="cam-head"><span class="recdot" id="rec"></span><h2>Drone 1</h2><span class="where" id="cam-where"></span><div class="top-gap"></div>
        ${seg("seg-ir", [["auto", "Auto"], ["rgb", "RGB"], ["ir", "Thermal"]], S.ir)}
        <button class="icon-btn" id="cam-mode" title="Switch between video and keyframe" aria-label="Video or keyframe">${ICON.play}</button>
        <button class="icon-btn" id="cam-open" title="Inspect this frame" aria-label="Inspect this frame">${ICON.expand}</button></div>
      <div class="cam-view" id="cam"></div>
      <div class="instr"><img id="instr-bg" alt=""><div class="instr-row" id="instr-row"></div></div>
      <div class="cam-actions"><button class="btn" id="act-look">${ICON.redo}Look again</button><button class="btn" id="act-hold">${ICON.hand}Hold</button><div class="top-gap"></div><button class="btn primary glow" id="act-dock">${ICON.home}Return to dock</button></div>
    </section>
    <section class="card tlcard" aria-label="Night timeline">
      <div class="tl-row">
        <button class="play" id="play" aria-label="Play">${ICON.play}</button>
        <div class="tl-time" id="tl-time">--:--</div>
        <select id="speed" aria-label="Replay speed"><option value="60">1 min/s</option><option value="300" selected>5 min/s</option><option value="900">15 min/s</option><option value="3600">1 h/s</option></select>
        <div class="top-gap"></div>
        <button class="btn ghost small" id="next-alert">Next alert${ICON.right}</button>
        <label class="fl small" title="Speak new alerts while playing"><input type="checkbox" id="voice"> Speak</label>
      </div>
      <div class="tlb" id="track">
        <div class="hrs">${hours}</div>
        <div class="sky" style="background:${sky}"></div>
        <div class="lanes">
          <div class="lane"><span class="ln">Alerts</span><div class="lv al">${thumbs}${marks}</div></div>
          <div class="lane"><span class="ln">Activity</span><div class="lv act">${act}</div></div>
          <div class="lane"><span class="ln">Patrols</span><div class="lv pat">${pat}</div></div>
          <div class="fut" id="fut"></div><div class="head" id="head"><span id="head-t">--:--</span></div>
        </div>
      </div>
      <div class="tl-foot"><span><b>${D.alerts.filter((a) => a.severity !== "INFO").length}</b> alerts</span><span><b>${real}</b> real</span><span><b>${D.score.false_alarms}</b> false alarms</span><span><b>${FL.length}</b> flights</span><span><b>${D.stats.rechecks}</b> second looks</span></div>
    </section>
  </div>`;
  const L = (S.live = { D, t: t0, timer: null, qKey: null, lastFrame: null, alertsSeen: D.alerts.filter((a) => a.t <= t0).length, chat: S.liveChat || (S.liveChat = []) });
  const mv = new MediaView($("#cam")); S.cleanup.push(() => mv.destroy());
  const M = new Aerial($("#aer"), { focus: [306, 285], labels: ["warehouse", "loading_bay", "parking", "office", "storage_yard", "fuel_tank", "main_gate", "north_fence"], onIncident: (id) => go(`incidents/${id}`) });
  S.cleanup.push(() => M.destroy());
  bindSeg("seg-ir", (v) => { S.ir = v; L.lastFrame = null; render(); });
  const camBtn = () => { $("#cam-mode").innerHTML = S.cam === "video" ? ICON.pause : ICON.play; $("#cam-mode").title = S.cam === "video" ? "Showing video · switch to keyframe" : "Showing keyframe · switch to video"; };
  camBtn(); $("#cam-mode").onclick = () => { S.cam = S.cam === "video" ? "frame" : "video"; camBtn(); L.lastFrame = null; render(); };
  const sim = (what) => toast(`${what}: sent to the Dispatcher (simulated in this replay).`);
  $("#act-look").onclick = () => sim("Second look"); $("#act-hold").onclick = () => sim("Hold position"); $("#act-dock").onclick = () => sim("Return to dock");
  const frames = D.frames;
  const at = (t) => { let lo = 0, hi = frames.length - 1, i = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (frames[m].t <= t) { i = m; lo = m + 1; } else hi = m - 1; } return i; };
  const actionsBy = {}; D.actions.forEach((a) => (actionsBy[a.incident_id] ||= []).push(a));
  const apprT = (a) => Math.max(toT(a.approved_at || a.time), a.t + 30);
  const dismissed = new Set();
  $("#chatf").onsubmit = async (e) => {
    e.preventDefault(); const q = $("#chatq").value.trim(); if (!q) return; $("#chatq").value = "";
    L.chat.push({ who: "me", text: q }, { who: "agent", text: "Thinking…" }); drawChat();
    try { const r = await askAgent(q, ` (night ${S.day})`); L.chat[L.chat.length - 1] = { who: "agent", html: r.html, text: r.a }; } catch (err) { L.chat[L.chat.length - 1] = { who: "agent", text: "Error: " + err.message }; }
    drawChat();
  };
  function drawChat() { const c = $("#chat"); if (!c) return; c.innerHTML = `<div class="bubble liveline" id="agent-line">${L.line || ""}</div>` + chatHtml(L.chat.slice(-4)); bindFrameLinks(c); c.scrollTop = c.scrollHeight; }
  $("#say-line").onclick = () => speak($("#agent-line")?.textContent || "");

  function render() {
    const t = L.t; S.t[S.day] = t;
    const i = at(t), f = i >= 0 ? frames[i] : null, nextF = frames[i + 1];
    const flying = f && t - f.t < 60;
    $("#tl-time").textContent = hhmmss(t); $("#head-t").textContent = hhmm(t);
    const hx = `calc(60px + (100% - 60px) * ${pct(t) / 100})`; $("#head").style.left = hx; $("#fut").style.left = hx;
    const z = flying ? f.zone : "dock";
    // camera
    $("#rec").classList.toggle("on", !!flying);
    $("#cam-where").textContent = f ? (flying ? `${f.mode === "recheck" ? "Second look" : "Patrol"} · ${cap(f.zone_name)}` : `Docked · last frame ${hhmm(f.t)}`) : "Not flown yet";
    const fkey = (f ? f.id : "none") + "|" + flying + "|" + S.ir + "|" + S.cam;
    if (f && fkey !== L.lastFrame) {
      L.lastFrame = fkey;
      const sc = sceneFor(f), ir = irOn(f, sc.scene);
      const usingClip = flying && S.cam === "video" && sc.clip;
      if (usingClip) mv.clip(sc.clip, { ir: irOn(f, S.man.clips[sc.clip]), focus: sc.focus }); else mv.still(sc.scene, { ir, kb: flying, focus: sc.focus });
      $("#cam").style.opacity = flying ? 1 : 0.6;
      const irShown = usingClip ? irOn(f, S.man.clips[sc.clip]) : ir;
      const hdg = headingTo(frames[i - 1], f);
      mv.hud(`<div class="tl"><span class="chipx rec">${flying ? "● " + f.time.slice(0, 8) : "Idle"}</span><span class="chipx">${sc.scene.ir_native ? "Thermal" : irShown ? "Thermal (sim.)" : f.night ? "Night RGB" : "RGB"}</span>${f.mode === "recheck" ? `<span class="chipx look">Second look${f.spotlight ? " · light" : ""}</span>` : ""}</div>
        <div class="tr"><span class="chipx sim">Simulated feed</span></div>
        <div class="bl cap"><span class="chipx caption">${ICON.spark}<span>${esc(f.text)}</span></span></div>`);
      const bg = $("#instr-bg"); bg.src = sc.scene.thumb || sc.scene.src; bg.className = irShown ? "ir" : "";
      $("#instr-row").innerHTML = readout("Height", Math.round(f.alt), " m") + readout("Wind", f.wind, " m/s") + compass(hdg) + readout("Battery", f.battery, "%") + readout("GPS", `${f.lat.toFixed(4)}`, `, ${f.lon.toFixed(4)}`);
      $("#cam-open").onclick = () => openFrame(f.id);
    } else if (!f) { mv.hud(""); $("#instr-row").innerHTML = '<span class="muted-w">The drone has not flown yet tonight.</span>'; }
    // alerts and queue
    const seen = D.alerts.filter((a) => a.t <= t);
    if (L.timer && seen.length > L.alertsSeen && $("#voice").checked) { const a = seen[seen.length - 1]; if (a.severity !== "INFO") speak(a.briefing); }
    L.alertsSeen = seen.length;
    const latest = {}; seen.forEach((a) => { latest[a.incident_id] = a; });
    const items = Object.values(latest).filter((a) => !dismissed.has(a.incident_id)).filter((a) => a.severity !== "INFO" || t - a.t < 900).map((a) => {
      const acts = (actionsBy[a.incident_id] || []).filter((x) => x.t <= t);
      const waiting = acts.find((x) => x.needs_approval && apprT(x) > t);
      return { a, acts, waiting, old: t - a.t > 3600 };
    }).sort((x, y) => (x.old - y.old) || (!!y.waiting - !!x.waiting) || (SEVS.indexOf(y.a.severity) - SEVS.indexOf(x.a.severity)) || (y.a.t - x.a.t));
    const open = items.filter((x) => !x.old && x.a.severity !== "INFO");
    const top = open.reduce((m, x) => (SEVS.indexOf(x.a.severity) > SEVS.indexOf(m) ? x.a.severity : m), "INFO");
    const st = $("#status"), waitingN = open.filter((x) => x.waiting).length;
    if (open.length) { st.className = "status " + top; st.innerHTML = `<i></i>${waitingN ? `${waitingN} decision${waitingN === 1 ? "" : "s"} waiting` : `${open.length} need${open.length === 1 ? "s" : ""} attention`}`; }
    else { st.className = "status ok"; st.innerHTML = `<i></i>All clear`; }
    const incPins = Object.values(latest).filter((a) => a.severity !== "INFO").map((a) => ({ ...a, old: t - a.t > 3600, label: t - a.t < 1800 ? kindName(a.kind) : "", sub: `${a.time}${t - a.t < 120 ? " · now" : ""}`, title: a.time + " · " + firstSentence(a.message) }));
    // keep only the newest pin per place
    const byZone = {}; incPins.forEach((p) => { if (!byZone[p.zone] || byZone[p.zone].t < p.t) byZone[p.zone] = p; });
    M.update({ drone: z, droneLabel: flying ? `Drone 1 · ${f.mode === "recheck" ? "second look" : "patrol"}<em>${Math.round(f.alt)} m · ${f.battery}%</em>` : "", incidents: Object.values(byZone) });
    const qKey = items.map((x) => x.a.id + (x.waiting ? "w" : "") + x.acts.length + (x.old ? "o" : "")).join(",");
    if (qKey !== L.qKey) {
      L.qKey = qKey;
      const cnt = $("#q-count"); cnt.textContent = open.length; cnt.classList.toggle("hot", SEVS.indexOf(top) >= 2);
      const lead = items.find((x) => !x.old && x.a.severity !== "INFO");
      $("#qlist").innerHTML = (lead ? leadCard(lead) : "") + items.filter((x) => x !== lead).slice(0, lead ? 2 : 5).map(queueRow).join("") || `<div class="empty small">Nothing needs you. The drone flies the route every 30 minutes and checks each spot against its last look.</div>`;
      $$("#qlist [data-inc]").forEach((el) => (el.onclick = (e) => { if (e.target.closest("button")) return; go(`incidents/${el.dataset.inc}`); }));
      $$("#qlist [data-open]").forEach((b) => (b.onclick = () => go(`incidents/${b.dataset.open}`)));
      $$("#qlist [data-dismiss]").forEach((b) => (b.onclick = () => { dismissed.add(b.dataset.dismiss); L.qKey = null; render(); toast("Dismissed from this view. It stays in the incident log."); }));
      $$("#qlist [data-approve]").forEach((b) => (b.onclick = () => toast(`Approved. In this replay the operator approved at ${b.dataset.approve}.`)));
      $$("#qlist [data-say]").forEach((b) => (b.onclick = () => speak(D.alerts.find((a) => a.id === b.dataset.say).briefing)));
    }
    const fresh = items.find((x) => !x.old && x.a.severity !== "INFO");
    const line = fresh ? esc(fresh.waiting ? `${firstSentence(fresh.a.message)} I'm asking before I ${fresh.waiting.kind === "talk_down" ? "play a speaker warning" : fresh.waiting.text.toLowerCase().replace(/\.$/, "")}.` : fresh.a.briefing.replace(/^(Critical|Warning|Emergency) alert\. /, ""))
      : flying ? `Patrolling. ${esc(cap(f.zone_name))} checked against its last look${nextF ? `; next frame ${hhmm(nextF.t)}` : ""}.` : `Quiet. Drone docked${nextF ? `, next patrol around ${hhmm(nextF.t)}` : ""}.`;
    if (line !== L.line) { L.line = line; drawChat(); }
    function leadCard(x) {
      const a = x.a, f2 = D.fidx[a.evidence?.[0]], th = f2 ? thumbFor(f2) : null;
      const doneActs = x.acts.filter((c) => c !== x.waiting).map((c) => `<span class="tag ${c.kind === "call" ? "warn" : "accent"}">${c.kind === "talk_down" ? "Warning played" : c.kind === "call" ? "Police and guard called" : c.kind === "hover" ? "Holding overhead" : "Guard asked"}</span>`).join("");
      return `<article class="lead ${a.severity}" data-inc="${a.incident_id}">
        <div class="lead-img">${th ? `<img class="${th.ir ? "ir" : ""}" src="${th.src}" alt="">` : ""}${sev(a.severity)}<span class="ltime">${a.time}</span></div>
        <div class="lead-body"><div class="ttl">${esc(firstSentence(a.message).replace(/, \d\d:\d\d\.$/, "."))}</div>${restSentences(a.message) ? `<div class="sub">${esc(restSentences(a.message))}</div>` : ""}
        ${doneActs ? `<div class="chips">${doneActs}</div>` : ""}
        ${x.waiting ? `<div class="rec-line">${ICON.spark}Agent asks to ${esc(ACT_LABEL(x.waiting))}</div><button class="btn danger wide" data-approve="${x.waiting.approved_at || ""}">${ICON.check}Approve: ${esc(cap(ACT_LABEL(x.waiting)))}</button>`
          : `<div class="rec-line">${ICON.spark}${esc(a.recommendation || "Agent is watching")}</div>`}
        <div class="row2"><button class="btn" data-open="${a.incident_id}">${ICON.right}Open</button><button class="btn" data-dismiss="${a.incident_id}">${ICON.x}Dismiss</button></div></div></article>`;
    }
    function queueRow(x) {
      const a = x.a, f2 = D.fidx[a.evidence?.[0]], th = f2 ? thumbFor(f2) : null;
      return `<article class="qrow${x.old ? " old" : ""}" data-inc="${a.incident_id}">${th ? `<img class="${th.ir ? "ir" : ""}" src="${th.src}" alt="">` : "<span></span>"}
        <div><div class="meta">${sev(a.severity)}<span class="mono">${a.time}</span></div><div class="ttl">${esc(kindName(a.kind))}</div><div class="sub">${esc(cap(zname(a.zone)))}${x.waiting ? " · waiting for you" : ""}</div></div>
        <button class="icon-btn mini" data-say="${a.id}" title="Read the briefing aloud" aria-label="Read aloud">${ICON.speak}</button></article>`;
    }
  }
  const stop = () => { clearInterval(L.timer); L.timer = null; $("#play").innerHTML = ICON.play; $("#play").setAttribute("aria-label", "Play"); };
  const playToggle = () => {
    if (L.timer) return stop();
    if (L.t >= DAY_END - 60) L.t = DAY_START;
    $("#play").innerHTML = ICON.pause; $("#play").setAttribute("aria-label", "Pause");
    L.timer = setInterval(() => { L.t += +$("#speed").value / 10; if (L.t >= DAY_END) { L.t = DAY_END - 1; stop(); } render(); }, 100);
  };
  const seek = (t) => { L.t = Math.max(DAY_START, Math.min(DAY_END - 1, t)); render(); };
  $("#play").onclick = playToggle;
  $("#next-alert").onclick = () => { const n = D.alerts.find((a) => a.t > L.t + 20 && a.severity !== "INFO"); if (n) seek(n.t); else toast("No more alerts this night."); };
  const track = $("#track .lanes");
  const tFromX = (x) => { const r = $("#track .lv").getBoundingClientRect(); return DAY_START + Math.max(0, Math.min(1, (x - r.left) / r.width)) * (DAY_END - DAY_START); };
  track.onpointerdown = (e) => { const th = e.target.closest("[data-t]"); if (th) return seek(+th.dataset.t - 30); track.setPointerCapture(e.pointerId); seek(tFromX(e.clientX)); track.onpointermove = (ev) => seek(tFromX(ev.clientX)); };
  track.onpointerup = () => { track.onpointermove = null; };
  const key = (e) => {
    if (e.target.closest("input,select,textarea,button")) return;
    if (e.code === "Space") { e.preventDefault(); playToggle(); }
    else if (e.key === "ArrowRight") seek(L.t + 300);
    else if (e.key === "ArrowLeft") seek(L.t - 300);
  };
  document.addEventListener("keydown", key); S.cleanup.push(() => document.removeEventListener("keydown", key));
  render();
}

/* ================= INCIDENTS ================= */
function cropStyle(scene, box, aspect = 1.75) {
  const W = scene.w || 1280, H = scene.h || 720;
  let [x, y, w, h] = box; let bw = w * W * 1.5, bh = h * H * 1.5;
  if (bw / bh < aspect) bw = bh * aspect; else bh = bw / aspect;
  bw = Math.min(bw, W); bh = Math.min(bh, H);
  const cx = (x + w / 2) * W, cy = (y + h / 2) * H;
  const x0 = Math.max(0, Math.min(W - bw, cx - bw / 2)), y0 = Math.max(0, Math.min(H - bh, cy - bh / 2));
  const fw = bw / W, fh = bh / H, fx = x0 / W, fy = y0 / H;
  return `background-image:url('${scene.src}');background-size:${100 / fw}% ${100 / fh}%;background-position:${fw < 1 ? (fx / (1 - fw)) * 100 : 50}% ${fh < 1 ? (fy / (1 - fh)) * 100 : 50}%`;
}
async function pageIncidents(id) {
  const D = await getDay(S.day);
  const A = Object.fromEntries(D.alerts.map((a) => [a.id, a]));
  const V = Object.fromEntries(D.verdicts.map((v) => [v.incident, v]));
  const incs = [...D.incidents].sort((a, b) => a.start - b.start);
  if (!incs.length) { $("#view").innerHTML = `<div class="page"><div class="card empty">No incidents on night ${S.day}.</div></div>`; return; }
  const inc = incs.find((i) => i.id === id) || incs.find((i) => SEVS.indexOf(i.severity) >= 2) || incs[0];
  const filt = S.incFilter || "all";
  const pass = (i) => filt === "all" || (filt === "real" ? V[i.id]?.verdict === "confirmed" : filt === "false" ? V[i.id]?.verdict === "false_alarm" : filt === "CRITICAL" ? SEVS.indexOf(i.severity) >= 2 : i.severity === filt);
  const count = (fn) => incs.filter(fn).length;
  const chips = [["all", "All", incs.length], ["CRITICAL", "Critical", count((i) => SEVS.indexOf(i.severity) >= 2)], ["WARNING", "Warning", count((i) => i.severity === "WARNING")], ["real", "Real", count((i) => V[i.id]?.verdict === "confirmed")], ["false", "False alarm", count((i) => V[i.id]?.verdict === "false_alarm")]].filter((c) => c[2] || c[0] === "all");
  const al = inc.alerts.map((x) => A[x]), last = al[al.length - 1];
  const ev = inc.evidence.map((x) => D.fidx[x]).filter(Boolean).slice(0, 8);
  const v = V[inc.id], mine = local("as-verdicts", {})[`${S.day}:${inc.id}`];
  const acts = D.actions.filter((a) => a.incident_id === inc.id);
  const chrono = [...al.map((a, k) => ({ t: a.t, c: sevColor(a.severity), h: `${k ? "Escalated: " : ""}${kindName(a.kind)}`, d: firstSentence(a.message) })),
    ...acts.map((a) => ({ t: a.t + 1, c: "#2563EB", h: a.kind === "talk_down" ? "Speaker warning" : a.kind === "call" ? "Police and guard called" : a.kind === "hover" ? "Drone holds overhead" : "Guard asked to check", d: a.needs_approval ? `You approved at ${a.approved_at}` : "Done automatically" })),
    ...(v ? [{ t: DAY_END + 600, c: v.verdict === "confirmed" ? "#067647" : "#98A2B3", h: `Morning: ${v.verdict === "confirmed" ? "real incident" : "false alarm"}`, d: v.note }] : [])].sort((a, b) => a.t - b.t);
  const linked = (inc.alerts.map((x) => A[x]).find((a) => /Same person as incident (I\d-\d\d)/.exec(a.message)) || {}).message?.match(/incident (I\d-\d\d)/)?.[1];
  const linkInc = linked && D.incidents.find((i) => i.id === linked);
  const why = ["Watcher", "Analyst", "Dispatcher", "Operator"];
  $("#view").innerHTML = `
  <div class="incpage">
    <aside class="card ilist" aria-label="Incident list">
      <h2>Incidents tonight</h2>
      <div class="chips">${chips.map(([k, l, n]) => `<button class="chip${filt === k ? " on" : ""}" data-f="${k}">${l}<span class="n">×${n}</span></button>`).join("")}</div>
      <div class="irows">${incs.filter(pass).map((i) => { const f = D.fidx[i.evidence[0]], th = f ? thumbFor(f) : null, vv = V[i.id];
        return `<a class="irow${i.id === inc.id ? " on" : ""}" href="#incidents/${i.id}">${th ? `<img class="${th.ir ? "ir" : ""}" src="${th.src}" alt="">` : "<span></span>"}
        <div><div class="t1"><span class="sdot" style="background:${SEV_DOT[i.severity]}"></span>${esc(kindName(i.kind))}</div>
        <div class="t2"><span class="mono">${hhmm(i.start)}</span> · ${esc(cap(zname(i.zone)))}${vv ? ` <span class="tag ${vv.verdict === "confirmed" ? "ok" : "bad"}">${vv.verdict === "confirmed" ? "Real" : "False alarm"}</span>` : ""}</div></div></a>`; }).join("") || '<div class="empty small">None</div>'}</div>
      <div class="gtip">${ICON.spark}Alerts about the same person or place fold into one incident.</div>
    </aside>
    <div class="icol">
      <div class="ihead">
        <div class="grow"><div class="chips">${sev(inc.severity)}<span class="tag blue">${inc.id}</span>${v ? `<span class="tag ${v.verdict === "confirmed" ? "ok" : "bad"}">${v.verdict === "confirmed" ? "Real" : "False alarm"}</span>` : ""}</div>
          <h1>${esc(kindName(inc.kind))} at the ${esc(zname(inc.zone))}</h1>
          <div class="imeta"><span>${ICON.clock}${hhmm(inc.start)}${inc.last > inc.start ? " – " + hhmm(inc.last) : ""}</span><span>${ICON.pin}${esc(cap(zname(inc.zone)))}</span><span>${ICON.eye}${inc.evidence.length} frame${inc.evidence.length === 1 ? "" : "s"}</span>${acts.length ? `<span>${ICON.drone}${acts.length} action${acts.length === 1 ? "" : "s"}</span>` : ""}</div></div>
        <div class="hbtns no-print"><button class="btn" id="i-replay">${ICON.play}Replay</button><button class="btn" id="i-say">${ICON.speak}Briefing</button><button class="btn primary" id="i-report">${ICON.report}Add to report</button></div>
      </div>
      <div class="igrid">
        <div class="ileft">
          <section class="card evidence" aria-label="Evidence">
            <div class="vbar"><h2>Evidence</h2><span class="muted" id="ev-cap"></span><div class="top-gap"></div>${seg("ev-ir", [["auto", "Auto"], ["rgb", "RGB"], ["ir", "Thermal"]], "auto")}<button class="icon-btn" id="ev-open" title="Inspect frame" aria-label="Inspect frame">${ICON.expand}</button></div>
            <div class="evmedia" id="ev-media"><div class="pop" id="pop" hidden></div></div>
            <div class="player"><button class="pbtn" id="ev-play" aria-label="Play evidence">${ICON.play}</button><span class="mono" id="ev-t0"></span>
              <div class="pbar" id="ev-bar"><i id="ev-fill"></i><b id="ev-knob"></b></div><span class="mono dim" id="ev-t1"></span><div class="pro" id="ev-ro"></div></div>
            <div class="film" id="film">${ev.map((f, k) => { const th = thumbFor(f); return `<button data-k="${k}" class="${k ? "" : "on"}"><img class="${th.ir ? "ir" : ""}" src="${th.src}" alt=""><span><b>${f.time.slice(0, 5)}</b> ${f.mode === "recheck" ? "Second look" : "Patrol"}</span></button>`; }).join("")}</div>
            <div class="evread" id="ev-read"></div>
          </section>
          <section class="card steps" aria-label="What happened"><h2>What happened</h2>
            <div class="stepline">${chrono.map((c) => `<div class="step"><span class="mono">${c.t > DAY_END ? "Morning" : hhmm(c.t)}</span><i style="background:${c.c}"></i><b>${esc(c.h)}</b><small>${esc(c.d || "")}</small></div>`).join("")}</div></section>
        </div>
        <div class="iright">
          <section class="card minimap" aria-label="Location"><div id="imap"></div></section>
          <section class="card why" aria-label="Why the agent raised this"><div class="band">${ICON.spark}<h2>Why the agent raised this</h2></div>
            <div class="whybody"><ul id="why"><li class="muted">Reading the agent trace…</li></ul>
            <form class="askrow" id="i-ask"><input id="i-q" placeholder="Ask about this incident…" autocomplete="off" aria-label="Ask about this incident"><a href="#hood/trace">Full trace ${ICON.right}</a></form><div id="i-ans"></div></div></section>
          <section class="card verdict" aria-label="Your verdict"><h2>Your verdict</h2>
            <div class="row2"><button class="btn vbtn${mine?.verdict === "confirmed" ? " on" : ""}" data-v="confirmed">${ICON.check}Real incident</button><button class="btn vbtn${mine?.verdict === "false_alarm" ? " on" : ""}" data-v="false_alarm">${ICON.x}False alarm</button></div>
            <div class="notebox"><textarea id="v-note" placeholder="A note the agent can learn from, e.g. 'that's our night guard on his rounds'">${esc(mine?.note || "")}</textarea><button class="micbtn" id="v-mic" type="button" aria-label="Speak a note">${ICON.mic}</button></div>
            <div class="vfoot"><span class="muted" id="v-state">${mine ? `Saved: ${mine.verdict === "confirmed" ? "real" : "false alarm"}` : v ? `Operator said: ${v.verdict === "confirmed" ? "real" : "false alarm"}. "${esc(v.note)}"` : "Informational. No verdict needed."}</span><button class="btn primary" id="v-save">Save verdict</button></div>
            ${v?.learned ? `<div class="learned">${ICON.brain}<span><b>Agent learned:</b> ${esc(v.learned)}. Safety rules always stay on.</span></div>` : ""}</section>
        </div>
      </div>
    </div>
  </div>`;
  $$(".ilist .chip").forEach((b) => (b.onclick = () => { S.incFilter = b.dataset.f; route(); }));
  $("#i-replay").onclick = () => { S.t[S.day] = inc.start - 120; go("live"); };
  $("#i-say").onclick = () => speak(last.briefing);
  $("#i-report").onclick = () => { const k = `as-report-${S.day}`, sel = new Set(local(k, null) || []); ev.slice(0, 2).forEach((f) => sel.add(f.id)); setLocal(k, [...sel]); toast("Added to tonight's report."); };
  let k = 0, irMode = "auto", mv = null, timer = null;
  const host = document.createElement("div"); host.className = "mvhost"; $("#ev-media").prepend(host);
  mv = new MediaView(host); S.cleanup.push(() => { mv.destroy(); clearInterval(timer); });
  const showEv = () => {
    const f = ev[k]; if (!f) { $("#ev-media").innerHTML = '<div class="empty">No evidence frames</div>'; return; }
    const sc = showFrame(mv, f, irMode);
    mv.hud(`<div class="tl"><span class="chipx">${f.time.slice(0, 8)}</span><span class="chipx">${esc(cap(f.zone_name))}</span><span class="chipx">${Math.round(f.alt)} m</span>${f.mode === "recheck" ? '<span class="chipx look">Second look</span>' : ""}</div><div class="tr"><span class="chipx sim">Stock footage · YOLOX boxes</span></div>`);
    $("#ev-cap").textContent = `${f.time.slice(0, 5)} · ${f.mode === "recheck" ? "second look" : "patrol pass"}`;
    $("#ev-read").innerHTML = `${ICON.spark}<span><b>Agent read:</b> ${esc(f.text)}</span>`;
    $("#ev-open").onclick = () => openFrame(f.id);
    $$("#film button").forEach((b) => b.classList.toggle("on", +b.dataset.k === k));
    const p = ev.length > 1 ? (k / (ev.length - 1)) * 100 : 100;
    $("#ev-fill").style.width = p + "%"; $("#ev-knob").style.left = p + "%";
    $("#ev-t0").textContent = f.time.slice(0, 8); $("#ev-t1").textContent = ev[ev.length - 1].time.slice(0, 8);
    $("#ev-ro").innerHTML = `<span>Height<b>${Math.round(f.alt)} m</b></span><span>Wind<b>${f.wind} m/s</b></span><span>Battery<b>${f.battery}%</b></span>`;
    // detection card for the main object, Verkos-style
    const boxes = sc.scene.boxes || [], b = boxes.find((x) => x.label === "person") || boxes[0], pop = $("#pop");
    if (b) {
      pop.hidden = false;
      pop.innerHTML = `<button class="px" aria-label="Close">${ICON.x}</button><div class="crop${irOn(f, sc.scene, irMode) ? " ir" : ""}" style="${cropStyle(sc.scene, b.box)}"></div>
        <div class="ph"><b>${esc(cap(b.label))}</b><span>${Math.round(b.conf * 100)}%</span></div>
        <button data-a="report">${ICON.report}Add to report</button><button data-a="similar">${ICON.search}Search similar</button><button data-a="watch">${ICON.eye}Add to watchlist</button>`;
      $(".px", pop).onclick = () => (pop.hidden = true);
      $$("[data-a]", pop).forEach((x) => (x.onclick = () => {
        if (x.dataset.a === "report") { const kk = `as-report-${S.day}`, sel = new Set(local(kk, null) || []); sel.add(f.id); setLocal(kk, [...sel]); toast("Frame added to the report."); }
        else if (x.dataset.a === "similar") { S.q = { object: b.label, zone: "" }; go("search"); }
        else toast(`${cap(b.label)} added to the watchlist (simulated).`);
      }));
    } else pop.hidden = true;
  };
  $$("#film button").forEach((b) => (b.onclick = () => { k = +b.dataset.k; showEv(); }));
  $("#ev-bar").onclick = (e) => { const r = e.currentTarget.getBoundingClientRect(); k = Math.round(((e.clientX - r.left) / r.width) * (ev.length - 1)); showEv(); };
  $("#ev-play").onclick = () => { if (timer) { clearInterval(timer); timer = null; $("#ev-play").innerHTML = ICON.play; return; } $("#ev-play").innerHTML = ICON.pause; timer = setInterval(() => { k = (k + 1) % ev.length; showEv(); }, 1400); };
  bindSeg("ev-ir", (m) => { irMode = m; showEv(); });
  showEv();
  $$(".verdict .vbtn").forEach((b) => (b.onclick = () => { $$(".verdict .vbtn").forEach((x) => x.classList.toggle("on", x === b)); }));
  $("#v-mic").onclick = () => listen((t) => { $("#v-note").value = ($("#v-note").value + " " + t).trim(); });
  $("#v-save").onclick = () => {
    const sel = $(".verdict .vbtn.on"); if (!sel) return toast("Pick real incident or false alarm first.");
    const all = local("as-verdicts", {}); all[`${S.day}:${inc.id}`] = { verdict: sel.dataset.v, note: $("#v-note").value }; setLocal("as-verdicts", all);
    $("#v-state").textContent = `Saved: ${sel.dataset.v === "confirmed" ? "real" : "false alarm"} (this browser)`; toast("Verdict saved. The agent learns from notes like this.");
  };
  $("#i-ask").onsubmit = async (e) => {
    e.preventDefault(); const q = $("#i-q").value.trim(); if (!q) return;
    $("#i-ans").innerHTML = `<div class="bubble me">${esc(q)}</div><div class="bubble">Thinking…</div>`;
    try { const r = await askAgent(q, ` (about incident ${inc.id}, ${kindName(inc.kind)} at the ${zname(inc.zone)}, ${hhmm(inc.start)}, night ${S.day})`); $("#i-ans").innerHTML = `<div class="bubble me">${esc(q)}</div><div class="bubble">${r.html}</div>`; bindFrameLinks($("#i-ans")); }
    catch (err) { $("#i-ans").innerHTML = `<div class="bubble">Error: ${esc(err.message)}</div>`; }
  };
  const IM = new Aerial($("#imap"), { controls: false, toggle: false, labels: [], route: false, focus: S.aer.zones[inc.zone], zoom: 1.3 });
  S.cleanup.push(() => IM.destroy());
  IM.update({ incidents: [{ ...last, label: kindName(inc.kind), sub: hhmm(inc.start) }, ...(linkInc ? [{ zone: linkInc.zone, severity: linkInc.severity, label: kindName(linkInc.kind), sub: hhmm(linkInc.start) }] : [])], link: linkInc ? [linkInc.zone, inc.zone] : null });
  try {
    const wins = al.slice(0, 3).map((a) => api(`/api/day/${S.day}/trace?start=${hhmm(a.t - 120)}&end=${hhmm(a.t + 240)}&kinds=detections,change,alert,approval,command,request`));
    const zn = zname(inc.zone), evs = new Set(inc.evidence);
    const rows = (await Promise.all(wins)).flat()
      .filter((m) => m.content.includes(zn) || [...evs].some((x) => m.content.includes(x)) || (m.kind === "approval" && m.from === "operator"))
      .filter((m, i, a) => a.findIndex((n) => n.time === m.time && n.content === m.content) === i).slice(0, 7);
    $("#why").innerHTML = rows.map((m) => `<li><span class="who ${m.from}">${cap(m.from)}</span><span>${esc(m.content)}</span></li>`).join("") || '<li class="muted">No trace in this window.</li>';
  } catch (e) { $("#why").innerHTML = `<li class="muted">Trace unavailable: ${esc(e.message)}</li>`; }
}

/* ================= SEARCH ================= */
async function pageSearch() {
  const zs = Object.entries(S.ov.site.zones).filter(([z]) => z !== "dock").map(([z, v]) => `<option value="${z}">${esc(cap(v.name))}</option>`).join("");
  const tries = ["Who was near the north fence after midnight?", "Show all truck events", "Did the blue Ford F150 come more than once?", "What changed at the container yard?"];
  $("#view").innerHTML = `
  <div class="page searchpage">
    <section class="card qcard" aria-label="Search">
      <form class="askbar" id="askf">${ICON.search}<input id="askq" placeholder="Ask in your own words, e.g. who was at the main gate between 23:30 and 00:30?" autocomplete="off" aria-label="Ask a question">
        <button type="button" class="icon-btn" id="mic" title="Ask by voice" aria-label="Ask by voice">${ICON.mic}</button><button class="btn primary" type="submit">Ask</button></form>
      <div class="filters">
        <label class="fl">${ICON.pin}<select id="f-zone" aria-label="Place"><option value="">Anywhere on site</option>${zs}</select></label>
        <label class="fl">${ICON.clock}<input id="f-from" placeholder="From 20:00" value="${esc(S.q.start || "")}" aria-label="From time"></label>
        <label class="fl"><input id="f-to" placeholder="To 06:00" value="${esc(S.q.end || "")}" aria-label="To time"></label>
        <label class="fl">${ICON.search}<input id="f-text" placeholder="Words, e.g. ladder" value="${esc(S.q.text || "")}" aria-label="Text"></label>
        <button class="linkbtn" id="f-clear" type="button">Clear all</button>
      </div>
    </section>
    <div class="objrow"><div class="chips" id="objchips"></div></div>
    <div class="sgrid">
      <div class="scol">
        <section class="agentcard wide" aria-label="Ask the agent" id="answer"></section>
        <div class="rhead2"><h2 id="res-title">Results</h2><span class="muted" id="res-sub"></span></div>
        <div class="grid-res" id="results"></div>
      </div>
      <aside class="card wherecard" aria-label="Where they were">
        <div class="whead"><h2>Where they were</h2><span class="muted">Tap a number to filter</span></div>
        <div class="wmap" id="smap"></div>
        <div class="busy" id="busy"></div>
      </aside>
    </div>
  </div>`;
  $("#f-zone").value = S.q.zone || "";
  const objs = await api(`/api/objects?day=${S.day}`);
  const drawChips = () => { $("#objchips").innerHTML = objs.map((o) => `<button class="chip${S.q.object === o.object ? " on" : ""}" data-o="${esc(o.object)}"><i class="cdot ${o.object === "person" ? "p" : /truck|car|van|vehicle|bike|tanker|pickup|scooter/.test(o.object) ? "v" : "o"}"></i>${esc(cap(o.object))}<span class="n">×${o.frames}</span></button>`).join(""); $$("#objchips .chip").forEach((b) => (b.onclick = () => { S.q.object = S.q.object === b.dataset.o ? "" : b.dataset.o; S.q.text = ""; $("#f-text").value = ""; drawChips(); runSearch(); })); };
  drawChips();
  ["f-zone", "f-from", "f-to", "f-text"].forEach((id) => ($("#" + id).onchange = () => { S.q.zone = $("#f-zone").value; S.q.start = $("#f-from").value; S.q.end = $("#f-to").value; S.q.text = $("#f-text").value; if (S.q.text) { S.q.object = ""; drawChips(); } runSearch(); }));
  $("#f-clear").onclick = () => { S.q = { object: "person" }; ["f-zone", "f-from", "f-to", "f-text"].forEach((id) => ($("#" + id).value = "")); drawChips(); runSearch(); };
  $("#askf").onsubmit = (e) => { e.preventDefault(); ask($("#askq").value); };
  $("#mic").onclick = () => listen((q) => { $("#askq").value = q; ask(q); });
  S.smap = new Aerial($("#smap"), { controls: false, labels: [], route: false, fence: false, focus: [306, 320], onZone: (z) => { S.q.zone = S.q.zone === z ? "" : z; $("#f-zone").value = S.q.zone; runSearch(); } });
  S.cleanup.push(() => S.smap.destroy());
  S.tries = tries;
  if (S.chat.length) drawAnswer(S.chat[S.chat.length - 1]); else drawTries();
  if (S.pendingAsk) { const q = S.pendingAsk; S.pendingAsk = null; $("#askq").value = q; ask(q); }
  runSearch();
}
function drawTries() {
  $("#answer").innerHTML = `<div class="ah">${ICON.spark}Ask the agent</div><div class="tries">${S.tries.map((q) => `<button type="button" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>`;
  $$("#answer [data-q]").forEach((b) => (b.onclick = () => { $("#askq").value = b.dataset.q; ask(b.dataset.q); }));
}
async function runSearch() {
  const q = S.q, p = new URLSearchParams({ object: q.object || "", text: q.text || "", zone: q.zone || "", day: S.day, start: q.start || "", end: q.end || "" });
  if (!q.object && !q.text && !q.zone && !q.start) { $("#results").innerHTML = '<div class="empty">Pick an object, a place or a time.</div>'; $("#res-sub").textContent = ""; $("#res-title").textContent = "Results"; return; }
  $("#res-sub").textContent = "Searching…";
  const r = await api(`/api/search?${p}`);
  let rows = r.rows.map((x) => ({ id: x.frame_id || x.id, day: x.day, t: x.t, time: (x.time || "").slice(0, 8), zone: x.zone, zone_name: x.zone_name, text: x.text, mode: x.mode, label: x.label, action: x.action }));
  rows = rows.filter((x, i, a) => a.findIndex((y) => y.id === x.id) === i);
  // map counts use every place; the list honours the place filter
  const counts = {}; rows.forEach((x) => { if (S.aer.zones[x.zone]) counts[x.zone] = (counts[x.zone] || 0) + 1; });
  if (q.zone) rows = rows.filter((x) => x.zone === q.zone);
  $("#res-title").textContent = `${rows.length} matching frame${rows.length === 1 ? "" : "s"}`;
  $("#res-sub").textContent = [q.object && cap(q.object), q.text && `"${q.text}"`, q.zone && zname(q.zone), q.start && `from ${q.start}`, q.end && `to ${q.end}`, `night ${S.day}`].filter(Boolean).join(" · ");
  const D = await getDay(S.day);
  const shown = rows.slice(0, 60);
  $("#results").innerHTML = shown.map((x, k) => `<article class="rcard" data-id="${x.id}"><div class="media" id="rm-${k}"></div>
      <div class="hoverbar"><button data-a="open">${ICON.play}Open</button><button data-a="sim">${ICON.search}Similar</button><button data-a="rep">${ICON.report}To report</button></div>
      <div class="rb"><div class="r1"><span class="mono">${x.time.slice(0, 5)}</span><span>${esc(cap(x.zone_name))}</span></div>
      <div class="r2">${esc(x.text)}</div>
      <div class="chips">${x.label ? `<span class="tag ${x.label === "person" ? "warn" : "accent"}">${esc(x.label)}${x.action ? " · " + esc(x.action) : ""}</span>` : ""}${(D.fidx[x.id]?.mode || x.mode) === "recheck" ? '<span class="tag">Second look</span>' : ""}</div></div></article>`).join("") || '<div class="empty">Nothing matched.</div>';
  shown.forEach((x, k) => { const f = D.fidx[x.id] || { ...x, night: isNight(x.t) }; const mv = new MediaView($("#rm-" + k)); showFrame(mv, f); S.cleanup.push(() => mv.destroy()); });
  $$("#results .rcard").forEach((c) => (c.onclick = (e) => {
    const b = e.target.closest("[data-a]"), id = c.dataset.id, x = rows.find((y) => y.id === id);
    if (!b || b.dataset.a === "open") return openFrame(id);
    if (b.dataset.a === "sim") { S.q = { object: x.label || S.q.object, zone: x.zone }; $("#f-zone").value = x.zone; runSearch(); return; }
    const kk = `as-report-${S.day}`, sel = new Set(local(kk, null) || []); sel.add(id); setLocal(kk, [...sel]); toast("Frame added to the report.");
  }));
  if (rows.length > shown.length) $("#res-sub").textContent += ` · first ${shown.length} shown`;
  const hot = q.zone || Object.entries(counts).sort((a, b) => b[1] - a[1])[0]?.[0];
  S.smap?.update({ counts: { ...counts, _hot: hot } });
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 6), mx = top[0]?.[1] || 1;
  $("#busy").innerHTML = `<div class="bh">Busiest places</div>` + (top.map(([z, n]) => `<button class="brow${q.zone === z ? " on" : ""}" data-z="${z}"><span>${esc(cap(zname(z)))}</span><u><i style="width:${(n / mx) * 100}%"></i></u><b>${n}</b></button>`).join("") || '<div class="muted">No places yet.</div>');
  $$("#busy [data-z]").forEach((b) => (b.onclick = () => { S.q.zone = S.q.zone === b.dataset.z ? "" : b.dataset.z; $("#f-zone").value = S.q.zone; runSearch(); }));
}
async function ask(q) {
  if (!q?.trim()) return;
  $("#answer").innerHTML = `<div class="ah">${ICON.spark}Ask the agent<span class="qb">${esc(q)}</span></div><div class="abody"><div class="atext muted">Thinking…</div></div>`;
  try { const m = await askAgent(q); S.chat.push(m); drawAnswer(m); }
  catch (e) { $("#answer .atext").textContent = "Error: " + e.message; }
}
function drawAnswer(m) {
  const ids = m.ids.slice(0, 4);
  $("#answer").innerHTML = `<div class="ah">${ICON.spark}Ask the agent<span class="qb">${esc(m.q)}</span></div>
    <div class="abody"><div class="atext">${m.html}</div>${ids.length ? `<div class="cites">${ids.map((id) => `<button data-f="${id}"><img id="ath-${id}" alt=""><span>${id}</span></button>`).join("")}</div>` : ""}</div>
    <div class="ameta">${m.tools?.length ? "Looked up: " + m.tools.map((t) => esc(t.tool)).join(" · ") + " · " : ""}${esc(m.src || "")}<button class="linkbtn w" id="a-say">${ICON.speak}Read aloud</button></div>
    <form class="followup" id="fu"><input class="glassw" id="fuq" placeholder="Ask a follow-up…" autocomplete="off" aria-label="Ask a follow-up"><button class="sendbtn" aria-label="Send">${ICON.right}</button></form>`;
  bindFrameLinks($("#answer"));
  $("#a-say").onclick = () => speak(m.a);
  $("#fu").onsubmit = (e) => { e.preventDefault(); const q = $("#fuq").value.trim(); if (q) { $("#askq").value = q; ask(q); } };
  ids.forEach((id) => getFrame(id).then((f) => { const th = thumbFor(f), img = $("#ath-" + id); if (img) { img.src = th.src; img.className = th.ir ? "ir" : ""; } }).catch(() => {}));
}

/* ================= REPORT ================= */
async function pageReport() {
  const D = await getDay(S.day), sc = D.score, st = D.stats, ov = S.ov;
  const V = Object.fromEntries(D.verdicts.map((v) => [v.incident, v]));
  const A = Object.fromEntries(D.alerts.map((a) => [a.id, a]));
  const incs = [...D.incidents].sort((a, b) => SEVS.indexOf(b.severity) - SEVS.indexOf(a.severity) || a.start - b.start);
  const real = incs.filter((i) => V[i.id]?.verdict === "confirmed"), fa = incs.filter((i) => V[i.id]?.verdict === "false_alarm");
  const recs = ov.recommendations.filter((r) => !/day \d/.test(r.text) || r.text.includes(`day ${S.day}`));
  const ltext = (l) => l.text || l.learned || JSON.stringify(l);
  const learned = (D.site_memory_after.learned_log || []).filter((l, i, a) => a.findIndex((m) => ltext(m) === ltext(l)) === i);
  const learnedList = learned.map((l) => ltext(l)).concat(D.verdicts.filter((v) => v.learned).map((v) => v.learned)).filter((x, i, a) => a.indexOf(x) === i).slice(0, 3);
  const E1 = ov.experiments?.E1 || [], nf = E1.find((r) => /feedback/i.test(r.variant));
  const notable = D.changes.filter((c) => c.change !== "state" || !/main gate/.test(c.label)).slice(-5);
  const maxFa = Math.max(...ov.days.map((d) => d.score.false_alarms), ...(nf ? nf.days.map((d) => d.false_alarms) : [1]), 1);
  const evFrames = incs.filter((i) => i.severity !== "INFO").flatMap((i) => i.evidence.slice(0, 2)).map((x) => D.fidx[x]).filter(Boolean).filter((f, i, a) => a.findIndex((g) => g.id === f.id) === i).slice(0, 14);
  const key = `as-report-${S.day}`;
  let sel = new Set(local(key, null) || incs.filter((i) => V[i.id]?.verdict === "confirmed").flatMap((i) => i.evidence.slice(0, 2)));
  const notesKey = `as-notes-${S.day}`;
  const allReviewed = incs.filter((i) => i.severity !== "INFO").every((i) => V[i.id]);
  $("#view").innerHTML = `
  <div class="page reportpage">
    <div class="rtop"><div class="grow"><a class="back" href="#incidents">${ICON.left}Incidents</a><h1>Night report</h1><div class="muted">${shortDate(D.date)} 06:00 to ${shortDate(dateOf(D, 90000))} 06:00 · ${esc(S.ov.site.name || "Kestrel Logistics Yard")}${D.day === 3 ? " · held-out night, run once" : ""}</div></div>
      <div class="hbtns no-print"><button class="btn" id="r-say">${ICON.speak}Play briefing</button><button class="btn primary" id="r-print">${ICON.report}Generate PDF</button></div></div>
    <div class="card stepper no-print">
      <div class="st done"><i>${ICON.check}</i><div><b>Review incidents</b><small>${allReviewed ? "Done" : "Verdicts pending"}</small></div></div><u></u>
      <div class="st now"><i>2</i><div><b>Pick evidence</b><small id="sel-n">${sel.size} selected</small></div></div><u></u>
      <div class="st"><i>3</i><div><b>Add notes</b></div></div><u></u>
      <div class="st"><i>4</i><div><b>Generate</b></div></div>
    </div>
    <div class="rgrid">
      <div class="rcol">
        <section class="summary" aria-label="Summary">
          <div class="sleft">${ICON.spark}<span class="sl">The night in one sentence</span><p>${esc(D.summary)}</p>
            <div class="chips"><span class="tag ok">${sc.found}/${sc.expected} real incidents caught</span>${sev(incs.some((i) => SEVS.indexOf(i.severity) >= 2) ? "CRITICAL" : "WARNING")}<span class="tag bad">${sc.false_alarms} false alarm${sc.false_alarms === 1 ? "" : "s"}</span><span class="tag">${D.summary_source === "template" ? "Written from the incident log" : "Written by Gemini"}</span></div></div>
          <div class="sright">
            <div><b>${st.looks}</b><span>frames checked</span></div><div><b>${st.rechecks}</b><span>second looks</span></div>
            <div><b>${incs.filter((i) => i.severity !== "INFO").length}</b><span>incidents</span></div><div><b>${real.length}</b><span>real</span></div>
            <div><b>${fa.length}</b><span>false alarms</span></div><div><b>${sc.mean_minutes_to_alert ?? "–"}<small> min</small></b><span>avg. time to alert</span></div>
          </div>
        </section>
        <section class="card pad" aria-label="Evidence"><div class="shead"><h2>Evidence</h2><span class="muted" id="sel-n2">${sel.size} selected</span><div class="top-gap"></div><button class="linkbtn" id="sel-all">Select all</button></div>
          <div class="gallery" id="gallery">${evFrames.map((f) => { const th = thumbFor(f); return `<button class="gtile${sel.has(f.id) ? " on" : ""}" data-id="${f.id}"><span class="gimg"><img class="${th.ir ? "ir" : ""}" src="${th.src}" alt=""><i class="cb">${ICON.check}</i></span><span class="gcap"><b>${f.time.slice(0, 5)}</b> ${esc(cap(f.zone_name))}</span><span class="gtxt">${esc(f.text)}</span></button>`; }).join("")}</div></section>
        <section class="card pad" aria-label="Your notes"><h2>Your notes</h2>
          <div class="notebox big"><textarea id="r-notes" placeholder="What happened after the alerts? Police, damage, follow-ups…">${esc(local(notesKey, ""))}</textarea><button class="micbtn" id="r-mic" type="button" aria-label="Speak a note">${ICON.mic}<span>Speak a note</span></button></div>
          <label class="toggle"><input type="checkbox" id="r-cap" ${local("as-captions", true) ? "checked" : ""}><span></span>Let the agent caption each picture</label></section>
        <section class="card pad" aria-label="Incidents"><div class="shead"><h2>Incidents</h2><span class="muted">${real.length} real · ${fa.length} false alarm${fa.length === 1 ? "" : "s"} · ${incs.length - real.length - fa.length} informational</span></div>
          <div class="rincs">${incs.map((i) => { const last = A[i.alerts[i.alerts.length - 1]], f = D.fidx[i.evidence[0]], th = f ? thumbFor(f) : null, v = V[i.id];
            return `<a class="rinc" href="#incidents/${i.id}">${th ? `<img class="${th.ir ? "ir" : ""}" src="${th.src}" alt="">` : "<span></span>"}<div><div class="t1">${sev(i.severity)}<span class="mono">${hhmm(i.start)}</span><span>${esc(cap(zname(i.zone)))}</span><div class="top-gap"></div>${v ? `<span class="tag ${v.verdict === "confirmed" ? "ok" : "bad"}">${v.verdict === "confirmed" ? "Real" : "False alarm"}</span>` : '<span class="tag">Info</span>'}</div>
              <div class="t3">${esc(firstSentence(last.message))}${v?.note && v.verdict === "false_alarm" ? ` <i>Operator: "${esc(v.note)}"</i>` : ""}</div></div></a>`; }).join("")}</div></section>
      </div>
      <div class="rside">
        <section class="card minimap tall" aria-label="Where it happened"><div id="rmap"></div></section>
        <section class="card why" aria-label="For tonight"><div class="band">${ICON.spark}<h2>For tonight</h2></div><ul class="rlist">${recs.slice(0, 4).map((r) => `<li><i>${ICON.target}</i><span><b>${esc(r.text)}</b>${r.window ? `<small>${esc(r.window)}</small>` : ""}</span></li>`).join("") || '<li class="muted">No changes suggested.</li>'}</ul></section>
        <section class="card why" aria-label="What the agent learned"><div class="band alt">${ICON.brain}<h2>What the agent learned</h2></div>
          <div class="whybody"><ul class="plain">${learnedList.map((l) => `<li>${esc(l)}</li>`).join("") || '<li class="muted">Nothing new tonight.</li>'}</ul>
          <div class="safety">${ICON.flag}Safety rules like a climbed fence always alert. Feedback can never turn them off.</div>
          <div class="bh">False alarms per night as the operator teaches it</div>
          <div class="bars">${ov.days.map((d) => `<div class="b"><span>Night ${d.day}${d.day === 3 ? " (held out)" : ""}</span><u><i style="width:${(d.score.false_alarms / maxFa) * 100}%"></i></u><b>${d.score.false_alarms}</b></div>`).join("")}
          ${nf ? nf.days.map((d, k) => `<div class="b dim"><span>Night ${k + 1}, no feedback</span><u><i class="alt" style="width:${(d.false_alarms / maxFa) * 100}%"></i></u><b>${d.false_alarms}</b></div>`).join("") : ""}</div></div></section>
        <section class="card pad" aria-label="What changed on site"><h2>What changed on site</h2><ul class="rlist small">${notable.map((c) => `<li><span class="mono">${c.time}</span><span>${esc(c.text)}</span></li>`).join("") || '<li class="muted">Nothing new.</li>'}</ul></section>
      </div>
    </div>
  </div>`;
  const syncSel = () => { setLocal(key, [...sel]); $("#sel-n").textContent = `${sel.size} selected`; $("#sel-n2").textContent = `${sel.size} selected`; $$("#gallery .gtile").forEach((t) => t.classList.toggle("on", sel.has(t.dataset.id))); document.body.classList.toggle("print-sel", sel.size > 0); };
  $$("#gallery .gtile").forEach((t) => (t.onclick = () => { sel.has(t.dataset.id) ? sel.delete(t.dataset.id) : sel.add(t.dataset.id); syncSel(); }));
  $("#sel-all").onclick = () => { evFrames.forEach((f) => sel.add(f.id)); syncSel(); };
  const capt = () => $("#gallery").classList.toggle("captions", $("#r-cap").checked);
  $("#r-cap").onchange = () => { setLocal("as-captions", $("#r-cap").checked); capt(); }; capt();
  $("#r-notes").oninput = () => setLocal(notesKey, $("#r-notes").value);
  $("#r-mic").onclick = () => listen((t) => { $("#r-notes").value = ($("#r-notes").value + " " + t).trim(); setLocal(notesKey, $("#r-notes").value); });
  $("#r-say").onclick = () => speak(`Night ${D.day} report. ${D.summary} ${recs[0] ? "Recommendation: " + recs[0].text : ""}`);
  $("#r-print").onclick = () => window.print();
  syncSel();
  const RM = new Aerial($("#rmap"), { controls: false, toggle: false, labels: [], route: false, onIncident: (id) => go(`incidents/${id}`) });
  S.cleanup.push(() => RM.destroy());
  const pins = {}; incs.filter((i) => i.severity !== "INFO").forEach((i) => { const a = A[i.alerts[i.alerts.length - 1]]; if (!pins[i.zone] || SEVS.indexOf(a.severity) > SEVS.indexOf(pins[i.zone].severity)) pins[i.zone] = { ...a, old: V[i.id]?.verdict === "false_alarm", label: SEVS.indexOf(a.severity) >= 2 ? kindName(i.kind) : "", sub: hhmm(i.start) }; });
  RM.update({ incidents: Object.values(pins) });
}
/* ================= frame inspector ================= */
async function openFrame(fid) {
  const dr = $("#drawer"), body = $("#drawer-body");
  dr.hidden = false; body.innerHTML = '<div class="empty">Loading frame…</div>';
  const f = await getFrame(fid);
  const sc = sceneFor(f), D = await getDay(f.day);
  const inc = D.incidents.find((i) => i.evidence.includes(f.id));
  body.innerHTML = `
    <div class="label">Frame ${f.id} · night ${f.day}</div>
    <h1 style="margin-top:4px">${esc(cap(f.zone_name))} · ${f.time.slice(0, 5)}</h1>
    <div class="chips" style="margin-top:8px"><span class="tag">${dateOf(D, f.t)} ${f.time}</span><span class="tag ${f.mode === "recheck" ? "accent" : ""}">${f.mode === "recheck" ? "Second look" + (f.reason ? ": " + esc(f.reason) : "") : f.mode === "try" ? "Typed frame" : "Patrol"}</span>${inc ? `<a class="tag warn" href="#incidents/${inc.id}">Evidence for ${inc.id} · ${esc(kindName(inc.kind))}</a>` : ""}</div>
    <div id="dr-media"></div>
    <div class="vbar"><div class="seg small" id="dr-ir"><button data-v="auto">Auto</button><button data-v="rgb">RGB</button><button data-v="ir">Thermal</button></div><div class="top-gap"></div><span class="label">Stock footage · boxes by YOLOX</span></div>
    <div class="dsec"><h3>What the agent read</h3><div class="read">${esc(f.text)}</div></div>
    <div class="dsec"><h3>Agent's detections (from the description)</h3>
      <table><tr><th>Kind</th><th>Label</th><th>Remembered as</th><th>Doing</th></tr>${f.detections.map((d) => `<tr><td>${esc(d.kind)}</td><td>${esc(d.label)}</td><td>${esc(d.name || "")} <span class="mono dim">${esc(d.entity_id || "")}</span></td><td>${esc(d.action || d.state || "")}${d.carrying ? " · carrying " + esc(d.carrying) : ""}</td></tr>`).join("") || '<tr><td colspan="4" class="muted">Nothing</td></tr>'}</table></div>
    <div class="dsec"><h3>Objects the detector found in the picture</h3><div class="chips">${sc.scene.boxes.map((b) => `<span class="tag ${b.label === "person" ? "warn" : "accent"}">${b.label} ${b.conf.toFixed(2)}</span>`).join("") || '<span class="muted">None</span>'}</div></div>
    <div class="dsec"><h3>Telemetry</h3><div class="kv"><div><span>Latitude</span><b>${f.lat.toFixed(6)}</b></div><div><span>Longitude</span><b>${f.lon.toFixed(6)}</b></div><div><span>Altitude</span><b>${f.alt} m</b></div><div><span>Battery</span><b>${f.battery}%</b></div><div><span>Wind</span><b>${f.wind} m/s</b></div><div><span>Camera</span><b>${f.night ? (f.spotlight ? "IR + light" : "IR") : "Day"}</b></div></div></div>
    <div class="dsec"><h3>Where</h3><div class="minimap" style="height:200px"><div class="map" id="dr-map"></div></div><div class="label" style="margin-top:6px">The place comes from the GPS fix (nearest waypoint), not from the text.</div></div>
    <div class="dsec"><h3>As received (DJI SRT format)</h3><pre>${esc(f.srt)}</pre></div>`;
  const el = document.createElement("div"); $("#dr-media").appendChild(el); el.style.aspectRatio = "16/9";
  const mv = new MediaView(el);
  const set = (m) => { $$("#dr-ir button").forEach((b) => b.classList.toggle("on", b.dataset.v === m)); showFrame(mv, f, m); };
  $$("#dr-ir button").forEach((b) => (b.onclick = () => set(b.dataset.v))); set("auto");
  mv.hud(`<div class="tr"><span class="chipx">${dateOf(D, f.t)}  ${f.time}</span></div><div class="bl"><span class="chipx"><em>Alt</em>${Math.round(f.alt)} m</span><span class="chipx"><em>Bat</em>${f.battery}%</span><span class="chipx"><em>GPS</em>${f.lat.toFixed(5)}, ${f.lon.toFixed(5)}</span></div>`);
  const close = () => { dr.hidden = true; mv.destroy(); if (dmap) dmap.map.remove(); document.removeEventListener("keydown", esck); };
  const esck = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", esck);
  $("#drawer-x").onclick = close; dr.onclick = (e) => { if (e.target === dr) close(); };
  $$("#drawer-body a[href]").forEach((a) => a.addEventListener("click", close));
  let dmap = null;
  dmap = await makeMap($("#dr-map"), { compact: true });
  if (dmap) { S.maps = S.maps.filter((m) => m !== dmap.map); dmap.drone(f.zone); dmap.focus(f.zone, 17.4); }
}
/* ================= UNDER THE HOOD ================= */
const HOOD = { trace: "Agent trace", try: "Try your own frame", experiments: "Experiments", how: "How it works", media: "Media & sources", clip: "Real clip" };
async function pageHood(sub) {
  const tab = HOOD[sub] ? sub : "how";
  const tabs = Object.entries(HOOD).filter(([k]) => k !== "clip" || S.ov.real_clip);
  $("#view").innerHTML = `<div class="page"><div class="section-title"><h1>Under the hood</h1><span class="label">For reviewers: how the agent decides, how it was tested, and where every picture comes from.</span></div>
    <nav class="tabs">${tabs.map(([k, l]) => `<a href="#hood/${k}" class="${k === tab ? "on" : ""}">${l}</a>`).join("")}</nav><div id="hood"></div></div>`;
  await ({ trace: hoodTrace, try: hoodTry, experiments: hoodExperiments, how: hoodHow, media: hoodMedia, clip: hoodClip })[tab]();
}
async function hoodTrace() {
  const D = await getDay(S.day), first = D.alerts.find((a) => a.severity !== "INFO");
  $("#hood").innerHTML = `<div class="filters" style="margin-top:0">
    <label class="fl">From <input id="tr-a" value="${first ? hhmm(first.t - 600) : "20:00"}"></label><label class="fl">To <input id="tr-b" value="${first ? hhmm(first.t + 1200) : "22:00"}"></label>
    <label class="fl">Show <select id="tr-k"><option value="">Everything</option><option value="alert,approval,command,request">Decisions only</option><option value="frame,detections">Frames and detections</option></select></label>
    <button class="btn" id="tr-go">Show</button><span class="label">Night ${S.day}. Every hand-off between drone, Watcher, Analyst, Dispatcher and operator is logged.</span></div>
    <div class="panel" style="margin-top:14px" id="tr-res"></div>`;
  const run = async () => {
    const rows = await api(`/api/day/${S.day}/trace?start=${$("#tr-a").value}&end=${$("#tr-b").value}&kinds=${$("#tr-k").value}`);
    $("#tr-res").innerHTML = rows.map((m) => `<div class="trace-row"><span class="mono">${m.time}</span><span><span class="who ${m.from}">${cap(m.from)}</span> <span class="dim">→</span> <span class="who ${m.to}">${cap(m.to)}</span> <span class="tag">${m.kind}</span></span><span>${esc(m.content)}</span></div>`).join("") || '<div class="empty">Nothing in this window.</div>';
  };
  $("#tr-go").onclick = run; run();
}
async function hoodTry() {
  const zs = Object.entries(S.ov.site.zones).filter(([z]) => z !== "dock").map(([z, v]) => `<option value="${z}">${esc(cap(v.name))}</option>`).join("");
  const presets = [
    ["Hooded person comes back at 02:14 (night 1)", { day: 1, time: "02:14", zone: "main_gate", text: "IR night view: main gate. person in dark hoodie trying the gate lock." }],
    ["Night guard on night 2 (after feedback)", { day: 2, time: "21:05", zone: "fuel_tank", text: "IR night view: diesel tank. man wearing reflective jacket walking with a torch." }],
    ["Same guard on night 1 (before feedback)", { day: 1, time: "21:05", zone: "fuel_tank", text: "IR night view: diesel tank. man wearing reflective jacket walking with a torch." }],
    ["Fire in the loading bay at noon", { day: 2, time: "12:10", zone: "loading_bay", text: "Daylight: loading bay. fire spreading near the pallets." }],
    ["F150 comes back a third time", { day: 1, time: "17:00", zone: "loading_bay", text: "Daylight: loading bay. blue Ford F150 pickup truck parked." }],
    ["Unclear shape at the fence", { day: 3, time: "01:20", zone: "west_fence", text: "IR night view: west fence. unclear warm shape moving low along the fence." }],
  ];
  $("#hood").innerHTML = `<div class="two"><div class="panel card"><h2>Your frame</h2>
    <div class="chips" style="margin:10px 0 12px">${presets.map(([l, p]) => `<button class="chip" data-p='${esc(JSON.stringify(p))}'>${esc(l)}</button>`).join("")}</div>
    <div class="filters" style="margin:0;border:0;padding:0"><label class="fl">Night <select id="t-day"><option>1</option><option>2</option><option>3</option></select></label><label class="fl">Time <input id="t-time" value="02:14"></label><label class="fl">Place <select id="t-zone">${zs}</select></label></div>
    <div style="margin-top:10px"><div class="label">What the camera sees</div><textarea id="t-text">IR night view: main gate. person in dark hoodie trying the gate lock.</textarea></div>
    <button class="btn primary" style="margin-top:10px" id="t-go">Send to the agent</button>
    <p class="label">The agent first replays every stored frame of that night up to your time (memory, known people and schedules learned so far), then reads your frame.</p></div>
    <div class="panel card"><h2>Agent's reaction</h2><div id="t-res" class="muted" style="margin-top:10px">Pick a preset or write a frame.</div></div></div>`;
  const run = async () => {
    $("#t-res").innerHTML = "Thinking…";
    try {
      const r = await post("/api/try", { day: +$("#t-day").value, time: $("#t-time").value, zone: $("#t-zone").value, text: $("#t-text").value });
      const f = r.frame, sc = sceneFor(f);
      $("#t-res").innerHTML = `<div class="media" id="t-media" style="aspect-ratio:16/9;margin-bottom:10px"></div>
        <div class="label">Replayed ${r.replayed_frames} earlier frames · ${r.after_hours ? "after hours" : "working hours"} · read by ${esc(r.perceiver)}</div>
        ${r.alerts.length ? r.alerts.map((a) => `<div class="note" style="margin-top:10px">${sev(a.severity)} <b>${esc(a.message)}</b><div class="label" style="margin-top:4px">Recommended: ${esc(a.recommendation)}</div><button class="btn small ghost" style="margin-top:6px" onclick='speak(${JSON.stringify(a.briefing)})'>${ICON.speak}Read aloud</button></div>`).join("") : '<div class="note" style="margin-top:10px">No alert. Nothing here breaks a rule, or the person or vehicle is known or expected.</div>'}
        <h3 style="margin-top:14px">How the agents handled it</h3>${r.trace.map((m) => `<div class="trace-row" style="grid-template-columns:200px minmax(0,1fr);padding:6px 0"><span><span class="who ${m.from}">${cap(m.from)}</span> <span class="dim">→</span> <span class="who ${m.to}">${cap(m.to)}</span></span><span>${esc(m.content)}</span></div>`).join("")}`;
      const mv = new MediaView($("#t-media")); showFrame(mv, f); mv.hud('<div class="bl"><span class="chipx sim">Stand-in footage for this place · stock</span></div>'); S.cleanup.push(() => mv.destroy());
    } catch (e) { $("#t-res").textContent = "Error: " + e.message; }
  };
  $$("#hood [data-p]").forEach((b) => (b.onclick = () => { const p = JSON.parse(b.dataset.p); $("#t-day").value = p.day; $("#t-time").value = p.time; $("#t-zone").value = p.zone; $("#t-text").value = p.text; run(); }));
  $("#t-go").onclick = run;
}
async function hoodExperiments() {
  const E = S.ov.experiments, e2 = E.E2.rows;
  const W = 560, H = 300, px = (v) => 50 + (v / 3.6) * (W - 80), py = (v) => H - 40 - v * (H - 70);
  const pts = e2.map((r) => { const ship = r.second_looks && r.loiter_min === 5 && r.recheck_min === 5;
    const lab = r.second_looks ? `look @${r.recheck_min}m, ≥${r.loiter_min}m` : r.loiter_min === 0 ? "alert on first sighting" : `no 2nd look, ≥${r.loiter_min}m`;
    return `<circle cx="${px(r.false_alarms_per_night)}" cy="${py(r.catch_rate)}" r="${ship ? 7 : 5}" fill="${r.second_looks ? "#60A5FA" : "#98A2B3"}" stroke="${ship ? "#1D4ED8" : "none"}" stroke-width="2"><title>${lab}: ${r.false_alarms_per_night} false alarms/night, ${Math.round(r.catch_rate * 100)}% caught</title></circle>${ship ? `<text x="${px(r.false_alarms_per_night) + 12}" y="${py(r.catch_rate) + 4}" font-size="12" fill="#101828">shipped: second look at 5 min</text>` : ""}`; }).join("");
  $("#hood").innerHTML = `<div class="panel card"><h2>E1 · What each part adds (3 nights, answer key written first)</h2>
    <table style="margin-top:8px"><tr><th>Variant</th><th>Real incidents found</th><th>False alarms (night 1 · 2 · 3)</th><th>Avg minutes to alert</th></tr>
    ${E.E1.map((r) => `<tr><td><b>${esc(r.variant)}</b></td><td>${r.total.found}/${r.total.expected}</td><td>${r.total.false_alarms} (${r.days.map((d) => d.false_alarms).join(" · ")})</td><td>${r.total.minutes}</td></tr>`).join("")}</table></div>
    <div class="two" style="margin-top:14px"><div class="panel card"><h2>E2 · When to alert</h2><div class="label">${E.E2.nights} random nights, ${E.E2.visitors} visitors, ${E.E2.loiterers} real loiterers. Each dot is one setting.</div>
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;margin-top:8px" role="img" aria-label="Catch rate against false alarms per night">
      <line x1="50" y1="${H - 40}" x2="${W - 20}" y2="${H - 40}" stroke="#D0D5DD"/><line x1="50" y1="20" x2="50" y2="${H - 40}" stroke="#D0D5DD"/>
      ${[0, 1, 2, 3].map((v) => `<text x="${px(v)}" y="${H - 22}" font-size="11" fill="#667085" text-anchor="middle">${v}</text>`).join("")}
      ${[0, 0.25, 0.5, 0.75, 1].map((v) => `<text x="42" y="${py(v) + 4}" font-size="11" fill="#667085" text-anchor="end">${v * 100}%</text><line x1="50" x2="${W - 20}" y1="${py(v)}" y2="${py(v)}" stroke="#EEF2F6"/>`).join("")}
      <text x="${W / 2}" y="${H - 4}" font-size="11.5" fill="#667085" text-anchor="middle">false alarms per night</text><text x="12" y="14" font-size="11.5" fill="#667085">loiterers caught</text>${pts}</svg>
      <div class="label">Teal: with second looks. Grey: without. Hover a dot for details.</div></div>
      <div class="panel card"><h2>What the curve says</h2><table style="margin-top:8px"><tr><th>Setting</th><th>False alarms / night</th><th>Caught</th><th>Median min</th></tr>
      ${e2.map((r) => `<tr><td>${r.second_looks ? `2nd look after ${r.recheck_min} min, loiter ≥ ${r.loiter_min} min` : r.loiter_min === 0 ? "Alert on first sighting" : `No 2nd look, loiter ≥ ${r.loiter_min} min`}${r.second_looks && r.loiter_min === 5 && r.recheck_min === 5 ? ' <span class="tag ok">shipped</span>' : ""}</td><td>${r.false_alarms_per_night}</td><td>${Math.round(r.catch_rate * 100)}%</td><td>${r.median_minutes_to_alert ?? "–"}</td></tr>`).join("")}</table></div></div>
    <div class="panel card" style="margin-top:14px"><h2>E3 · Speed and cost</h2><p class="muted">Rules and memory run at <b style="color:var(--text)">${E.E3.ms_per_frame_no_model} ms per frame</b> (~${E.E3.frames_per_second_one_core.toLocaleString()} frames/s on one core). Model calls are the real cost:</p>
      <table><tr><th>Mode</th><th>Frames / hour</th><th>$ / drone-hour</th><th>$ / month, 24×7</th></tr>${E.E3.cost_per_drone_hour.map((c) => `<tr><td>${esc(c.mode)}</td><td>${c.frames_per_hour}</td><td>${c.usd_per_hour}</td><td>${c.usd_per_month_24x7}</td></tr>`).join("")}</table></div>`;
}
async function hoodHow() {
  $("#hood").innerHTML = `<div class="panel card"><h2>Pipeline</h2><div class="flow" style="margin-top:12px">
    <div class="node"><h3>Dock and drone</h3><p>Patrol every 30 min, 11 waypoints at 40 m. Second looks at 18 m with spotlight. Telemetry as DJI per-frame SRT.</p></div>
    <div class="node"><h3>Watcher</h3><p>Frame description → typed detections. Offline parser with synonyms and typo repair, or Gemini with a strict JSON schema. Place comes from GPS.</p></div>
    <div class="node"><h3>Analyst</h3><p>Memory (entities, visits, dwell), change since the last look, 17 YAML rules → incidents that escalate.</p></div>
    <div class="node"><h3>Dispatcher</h3><p>Second looks, hover, return to dock on wind or battery. Asks the operator before speaker warnings and calls.</p></div>
    <div class="node"><h3>Operator</h3><p>Approves at night. Morning verdicts teach known people and schedules.</p></div></div></div>
    <div class="two" style="margin-top:14px"><div class="panel card prose"><h2 style="margin-bottom:10px">Key decisions</h2>
      <p><b>Rules decide, models describe.</b> Alerts must be explainable and testable; language models read messy text and answer questions.</p>
      <p><b>Three agents, split by cost and risk.</b> Only the Dispatcher can move the drone or talk to people, and it asks first.</p>
      <p><b>Verify before alerting.</b> A second look is cheap; sending a guard is not. That is the point of a drone over a fixed camera.</p>
      <p><b>Feedback with a safety floor.</b> Learning can only quiet rules about known people and schedules, never a critical one.</p>
      <p><b>Precompute, then replay.</b> The site serves stored results; only Ask and Try run live, so a quota never breaks the demo.</p></div>
      <div class="panel card prose"><h2 style="margin-bottom:10px">What is real and what is simulated</h2>
      <p><b>Real:</b> the agent code, rules, memory, index, tests and experiments; the satellite map (MapTiler); the warehouse park's outline and buildings (OpenStreetMap); the footage and photos (stock); the boxes on them (YOLOX-M, run offline).</p>
      <p><b>Simulated:</b> the yard's name, its people and events, the drone's flights and telemetry, the frame descriptions the agent reads, and the operator's approvals and verdicts. The thermal view of RGB footage is a false-colour filter.</p>
      <p><b>Scale:</b> Watcher, rules and memory run on the dock computer (0.3 ms per frame without models); only changed frames go to a vision model. Per site: a queue per drone, stateless Analyst workers, memory in Postgres, frames in object storage.</p></div></div>`;
}
async function hoodMedia() {
  const m = S.man;
  $("#hood").innerHTML = `<div class="note">${esc(m.note)}</div>
    <div class="panel card" style="margin-top:14px"><h2>Sources and licences</h2><table style="margin-top:8px"><tr><th>What</th><th>Source</th><th>Licence</th><th>How it is used</th></tr>
    ${m.sources.map((s) => `<tr><td>${esc(s.what)}</td><td>${/^https?:/.test(s.source.split(", ").pop()) ? esc(s.source.replace(/https?:\S+/, "")) + `<a href="${esc(s.source.match(/https?:\S+/)[0])}" target="_blank" rel="noopener">${esc(s.source.match(/https?:\S+/)[0].replace(/^https:\/\/(www\.)?/, ""))}</a>` : esc(s.source)}</td><td>${esc(s.licence)}</td><td>${esc(s.used)}</td></tr>`).join("")}</table></div>
    <div class="panel card" style="margin-top:14px"><h2>Which picture stands in for each place</h2><p class="label">The same picture is used for a place on every page. A frame about a person uses a picture with real people in it; one about a vehicle uses a picture with real vehicles.</p>
    <div class="grid-res" style="margin-top:12px">${Object.entries(m.scenes).map(([k, s]) => `<div class="rcard"><div class="media" id="ms-${k}"></div><div class="rb"><div class="r1"><span class="mono">${k}</span><div class="top-gap"></div><span>${s.boxes.length} boxes</span></div><div class="r2">${esc(s.description)}</div></div></div>`).join("")}</div>
    <p class="label" style="margin-top:12px">Detector: ${esc(m.detector)}.</p></div>`;
  Object.entries(m.scenes).forEach(([k, s]) => { const mv = new MediaView($("#ms-" + k)); mv.still(s, {}); S.cleanup.push(() => mv.destroy()); });
}
async function hoodClip() {
  const v = await api("/api/real_clip");
  $("#hood").innerHTML = `<div class="summary"><div class="q">${esc(v.summary)}</div><div class="src">${esc(v.source)} · ${v.frames.length} frames described by ${esc(v.model)}</div></div>
    <div class="grid-res" style="margin-top:14px">${v.frames.map((f) => `<div class="rcard">${f.image ? `<img src="${f.image}" style="width:100%" alt="">` : ""}<div class="rb"><span class="mono">${f.time}</span><div class="r2">${esc(f.caption)}</div>${(f.alerts || []).map((a) => `${sev(a.severity)} ${esc(a.message)}`).join("")}</div></div>`).join("")}</div>`;
}

/* ================= boot ================= */
(async function init() {
  [S.ov, S.cfg, S.man, S.aer] = await Promise.all([api("/api/overview"), api("/api/config").catch(() => ({})), api("/static/media/manifest.json"), api("/static/media/aerial.json")]);
  S.day = +local("as-day", 1) || 1;
  if (!S.ov.days.some((d) => d.day === S.day)) S.day = 1;
  dayPicker(); navBadge();
  $("#brief").onclick = async () => {
    if (S.page === "live" && $("#agent-line")) return speak($("#agent-line").textContent);
    const D = await getDay(S.day); speak(`Night ${S.day}. ${D.summary}`);
  };
  $("#topsearch").onsubmit = (e) => {
    e.preventDefault(); const q = $("#topq").value.trim(); if (!q) return; $("#topq").value = "";
    if (S.page === "search") { $("#askq").value = q; ask(q); } else { S.pendingAsk = q; go("search"); }
  };
  document.addEventListener("keydown", (e) => { if (e.key === "/" && !e.target.closest("input,textarea,select")) { e.preventDefault(); $("#topq").focus(); } });
  window.addEventListener("hashchange", route);
  route();
})();
