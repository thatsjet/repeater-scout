// Repeater Scout phone view: polls /api/state and draws the map and the list.
// The Tune button on a repeater's card is the one thing it sends, with this phone's key from pairing (ISC-78).

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 5000;
const TUNING_POLL_MS = 500;      // while a tune is under way, so its end shows promptly
const TUNED_SHOW_MS = 2000;      // how long the card says it's tuned before it closes
const TUNE_GIVE_UP_MS = 15000;   // a tune takes about 2 s, so by then something is wrong
const LINK_LOST_MS = 10000;
const LIST_REDRAW_MS = 900;      // with a render every 500 ms, the list is redrawn once a second
const MAX_ZOOM = 12;  // the offline map's most detailed zoom
const TILE = 512;     // MapLibre's zoom 0 is one 512 px tile, so its zoom and fit() agree
const PAD = { top: 64, right: 90, bottom: 44, left: 90 };  // room for the logo, the labels and the credit
const SAME_SITE_PX = 28;  // closer than this, two pins would cover each other
const DOT_LABEL_ROOM_PX = 70;  // an unheard dot gets its frequency when no other dot is this close
const DOT_PX = 10;             // a repeater never heard
const HEARD_DOT_PX = [12, 24]; // a heard one grows from heard once to HEARD_DOT_FULL_AT times
const HEARD_DOT_FULL_AT = 50;
const MIN_SCALE = TILE * 2 ** 3;              // pinching out stops at a region
const MAX_SCALE = TILE * 2 ** (MAX_ZOOM + 2); // and in at two zooms past the map's detail
const TAP_SLOP_PX = 8;    // a finger that moves less than this is tapping, not dragging
const DOUBLE_TAP_MS = 400; // a card just opened ignores Tune this long: its button can land under a double tap
const TAP_REACH_PX = 24;  // a tap selects the nearest dot or pin this close
const PHONE_KEY = "scout-phone-key";  // where the phone keeps its key from pairing; one scout refuses is dropped
const MPH = 0.44704;
const MILE = 1609.344;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
const LAND = "#17191c";
const WATER = "#13212e";

const $ = (id) => document.getElementById(id);
const startedAt = performance.now();
let latest = null;      // the last /api/state body
let receivedAt = 0;     // performance.now() when it arrived
let mapMode = "pending";
let basemap = null;     // the MapLibre map when there's an offline map file
let camera = null;      // { x, y, scale }: the last view, in web mercator world units
let userCamera = null;  // the view the user pinched or dragged to; null follows the truck and targets
let selectedId = null;  // the repeater whose details are showing
let openedAt = -Infinity;  // when they opened
let listDrawnAt = null; // when the list was last redrawn; null redraws it at once
let listHeld = false;   // a finger is on the list, which then isn't redrawn: a tap on a replaced row would be lost
let tuneNote = null;    // { id, text }: what the last Tune press on that repeater came to
let tuning = null;      // { id, since, doneAt }: the Tune press the card is still following
let askingCode = false; // the card is asking for the pairing code
let jumpedTo = null;

function current(now) {
  const lost = now - (latest ? receivedAt : startedAt) > LINK_LOST_MS;
  if (!latest) return { waiting: !lost, lost, noPosition: true, fixAge: null, position: null, targets: [], nearby: [] };
  const fixAge = latest.fix_age_s === null ? null : latest.fix_age_s + (now - receivedAt) / 1000;
  // ISC-61: between polls the fix keeps ageing, so "no position" shows within half a second of 30 s.
  const noPosition = lost || latest.no_position || fixAge > latest.stale_after_s;
  return {
    waiting: false, lost, noPosition, fixAge, bench: latest.bench === true,
    position: noPosition ? null : latest.position,
    targets: latest.targets,
    nearby: noPosition ? [] : latest.nearby ?? [],
    radio: latest.radio ?? "collect",
    sub: latest.sub ?? null,
    band: latest.band,
  };
}

function render() {
  const now = performance.now();
  const v = current(now);
  followTune(v, now);
  renderStatus(v);
  renderMap(v);
  renderDetail(v);
  renderList(v, now);
}

// Only what's wrong: a good GPS fix and a working map say nothing.
function renderStatus(v) {
  let text = "";
  if (v.lost) text = "";
  else if (v.waiting) text = "Connecting";
  else if (v.noPosition) text = "";   // the red card says it
  else if (v.bench) text = "Bench";
  else if (mapMode === "none") text = "No map";
  $("status").textContent = text;
  $("status").hidden = !text;
  $("status").classList.toggle("bad", !v.waiting && v.noPosition);
}

function cardText(v) {
  if (v.waiting || !v.noPosition) return null;
  if (v.lost) return ["Not connected", "Is the phone still on the scout Wi-Fi?"];
  if (v.fixAge === null) {
    return ["No position", "Waiting for the first GPS fix."];
  }
  return ["No position",
    `Last GPS fix ${Math.round(v.fixAge)} s ago`];
}

function renderMap(v) {
  const box = $("map");
  const w = box.clientWidth;
  const h = box.clientHeight;
  box.classList.toggle("dim", !v.waiting && v.noPosition);
  const card = cardText(v);
  $("card").hidden = !card;
  if (card) {
    $("card-title").textContent = card[0];
    $("card-text").textContent = card[1];
  }

  const truck = v.position ? [v.position.lon, v.position.lat] : null;
  const points = v.targets.map((t) => mercator([t.lon, t.lat]));
  if (truck) points.push(mercator(truck));
  camera = userCamera ?? fit(points, w, h) ?? camera;  // with nothing to show, keep the last view
  $("fit").hidden = userCamera === null;
  if (!camera) {
    $("marks").replaceChildren();
    return;
  }
  const key = `${camera.x} ${camera.y} ${camera.scale}`;
  if (basemap && key !== jumpedTo) {
    basemap.jumpTo({ center: unmercator(camera.x, camera.y), zoom: Math.log2(camera.scale / TILE) });
    jumpedTo = key;
  }

  const at = (lonlat) => toScreen(mercator(lonlat), camera, w, h);
  const marks = nearbyDots(v.nearby, v.targets, at, w, h);  // under the targets' pins
  marks.push(...sites(v.targets, at).reverse().flatMap((s) => pin(s, !v.noPosition)));  // the proposal on top
  if (truck) marks.push(truckMark(at(truck), v.position.track_deg));
  $("marks").replaceChildren(...marks);
  placeLabels(w, h);
}

// Puts each label where it covers no other label, pin, heard dot or button:
// right of its mark, else left, above or below. Labels go in order of
// importance, and one with nowhere to go is left off, except the proposal's.
function placeLabels(w, h) {
  const boxOf = (e, trim = 0) => {
    const r = e.getBoundingClientRect();
    const m = $("map").getBoundingClientRect();
    return [r.left - m.left + trim, r.top - m.top + trim, r.right - m.left - trim, r.bottom - m.top - trim];
  };
  const hits = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
  const marks = $("marks");
  const taken = [...marks.querySelectorAll(".pin, .dot.heard")].map((e) => boxOf(e));
  taken.push(...[...marks.querySelectorAll(".truck")].map((e) => boxOf(e, 10)));
  taken.push(...[$("logo"), $("status"), $("fit"), $("credit")].filter((e) => !e.hidden).map((e) => boxOf(e)));
  const minor = [...marks.querySelectorAll(".dot.unheard")].map((e) => boxOf(e));
  const labels = [...marks.querySelectorAll(".label")].sort((a, b) => a.dataset.rank - b.dataset.rank);
  for (const label of labels) {
    const [x, y, r] = [Number(label.dataset.x), Number(label.dataset.y), Number(label.dataset.r) + 5];
    const [lw, lh] = [label.offsetWidth, label.offsetHeight];
    const spots = [[x + r, y - lh / 2], [x - r - lw, y - lh / 2], [x - lw / 2, y - r - lh], [x - lw / 2, y + r]]
      .map(([l, t]) => [l, t, l + lw, t + lh])
      .filter((b) => b[0] >= 4 && b[1] >= 4 && b[2] <= w - 4 && b[3] <= h - 4);
    const free = spots.filter((b) => !taken.some((o) => hits(b, o)));
    const covers = (b) => minor.filter((o) => hits(b, o)).length;
    const spot = free.sort((a, b) => covers(a) - covers(b))[0] ?? (label.dataset.rank === "0" ? spots[0] : undefined);
    if (!spot) {
      label.remove();
      continue;
    }
    place(label, spot[0], spot[1]);
    taken.push(spot);
  }
}

function mapLabel(text, kind, x, y, r, rank) {
  const label = el("div", `label ${kind}`, text);
  Object.assign(label.dataset, { x, y, r, rank });
  return label;
}

// Every other repeater in range, as a dot: green and growing with the times the
// scout has heard it, or small and hollow if never. Heard dots go over unheard
// ones, so a tower with a live repeater on it shows green, and among them the
// biggest go first, so a smaller one is never hidden under one. A dot with room
// around it is labelled with its frequency.
function nearbyDots(nearby, targets, at, w, h) {
  const pinned = new Set(targets.map((t) => t.listing_id));
  const dots = nearby.filter((s) => !pinned.has(s.listing_id)).map((s) => {
    const [x, y] = at([s.lon, s.lat]);
    return { s, x, y, d: dotPx(s) };
  }).filter(({ x, y }) => x > -20 && x < w + 20 && y > -20 && y < h + 20)
    .sort((a, b) => a.s.heard - b.s.heard || b.d - a.d);
  return dots.flatMap(({ s, x, y, d }, i) => {
    const kind = s.heard ? "heard" : "unheard";
    const dot = place(el("div", `dot ${kind}${s.listing_id === selectedId ? " selected" : ""}`), x, y);
    dot.style.setProperty("--d", `${d}px`);
    dot.dataset.id = s.listing_id;
    dot.title = `${(s.output_hz / 1e6).toFixed(3)} ${s.name}`;
    const roomy = dots.every((o, j) => j === i || Math.hypot(o.x - x, o.y - y) >= DOT_LABEL_ROOM_PX);
    const covered = targets.some((t) => { const [tx, ty] = at([t.lon, t.lat]); return Math.hypot(tx - x, ty - y) < 12; });
    if (covered || (!s.heard && !roomy)) return [dot];   // no label for a dot under a pin
    return [dot, mapLabel((s.output_hz / 1e6).toFixed(3), kind, x, y, d / 2, s.heard ? 100 - d : 200)];
  });
}

// On a log scale, so the first few times heard show and a busy repeater doesn't swamp the map.
function dotPx(s) {
  if (!s.heard) return DOT_PX;
  const [small, big] = HEARD_DOT_PX;
  const grown = Math.min(1, Math.log1p(s.times_heard ?? 0) / Math.log1p(HEARD_DOT_FULL_AT));
  return Math.round(small + (big - small) * grown);
}

// Repeaters at one site, or close enough on screen to cover each other, share a
// pin labelled for the proposal or else the nearest of them. The list shows them all.
function sites(targets, at) {
  const found = [];
  for (const t of [...targets].sort((a, b) => b.proposed - a.proposed)) {
    const [x, y] = at([t.lon, t.lat]);
    const near = found.find((s) => Math.hypot(s.x - x, s.y - y) < SAME_SITE_PX);
    if (near) near.more += 1;
    else found.push({ lead: t, x, y, more: 0 });
  }
  return found;
}

// The proposal, big, then the other repeaters ahead, nearest first.
function renderList(v, now) {
  if (listHeld || (listDrawnAt !== null && now - listDrawnAt < LIST_REDRAW_MS)) return;
  listDrawnAt = now;
  const needGps = !v.waiting && v.noPosition;
  const proposal = needGps ? undefined : v.targets.find((t) => t.proposed);
  $("next").hidden = !proposal;
  if (proposal) {
    const [town, site] = placeName(proposal);
    const freq = el("div", "freq", freqText(proposal));
    freq.style.setProperty("--n", freqText(proposal).length);
    $("next").dataset.id = proposal.listing_id;
    const facts = [distanceText(proposal.distance_m), toneText(proposal) ?? "no tone", shortDate(proposal.last_heard)];
    $("next").replaceChildren(freq, el("div", "town", town), ...(site ? [el("div", "site", site)] : []),
      el("div", "facts", facts.join(" · ")));
  }
  const rows = v.targets.filter((t) => t !== proposal).map((t) => {
    const row = el("li", "row");
    row.dataset.id = t.listing_id;
    row.append(el("div", "freq", freqText(t)), el("div", "distance", needGps ? "—" : distanceText(t.distance_m)),
      el("div", "town", placeName(t)[0]), el("div", t.last_heard ? "when heard" : "when", shortDate(t.last_heard)));
    return row;
  });
  if (!rows.length && !proposal && !v.waiting) rows.push(el("li", "empty", "Nothing ahead yet"));
  $("targets").replaceChildren(...rows);
}

// RepeaterBook's "Forest Grove - South Saddle Mtn" as a town and a site.
function placeName(t) {
  const [town, ...site] = t.name.split(" - ");
  return [town, site.join(" - ")];
}

function freqText(t) {
  return (t.output_hz / 1e6).toFixed(3) + (t.offset ? ` ${t.offset}` : "");
}

function toneText(t) {
  if (!t.tone) return t.mode === "DV" ? "D-STAR" : null;
  return t.tone.startsWith("D") ? `DCS ${t.tone.slice(1)}` : t.tone;
}

function heardText(iso) {
  return iso ? `heard ${shortDate(iso)}` : "never heard";
}

function shortDate(iso) {
  if (!iso) return "never";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}` + (y === new Date().getFullYear() ? "" : `, ${y}`);
}

function distanceText(m) {
  if (m === null) return "—";
  const mi = m / MILE;
  return `${mi < 10 ? mi.toFixed(1) : Math.round(mi)} mi`;
}

function pin({ lead, x, y, more }, labelled) {
  const kind = lead.proposed ? "proposed" : lead.last_heard ? "heard" : "unheard";
  const dot = place(el("div", `pin ${kind}${lead.listing_id === selectedId ? " selected" : ""}`), x, y);
  dot.dataset.id = lead.listing_id;
  if (!labelled) return [dot];
  const text = (lead.output_hz / 1e6).toFixed(3) + (more ? ` +${more}` : "");
  return [dot, mapLabel(text, kind === "unheard" ? "unheard" : kind === "proposed" ? "proposed" : "target", x, y, lead.proposed ? 16 : 12,
    lead.proposed ? 0 : 1 + (lead.distance_m ?? 0) / 1e6)];
}

function truckMark([x, y], track) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "truck");
  svg.setAttribute("viewBox", "0 0 44 44");
  svg.setAttribute("aria-label", "The truck");
  const shape = track === null
    ? '<circle cx="22" cy="22" r="7" fill="#ffffff" stroke="#0d0e10" stroke-width="2"/>'
    : `<path d="M22 4 L35 34 L22 27 L9 34 Z" fill="#ffffff" stroke="#0d0e10" stroke-width="2"
         stroke-linejoin="round" transform="rotate(${Number(track)} 22 22)"/>`;
  svg.innerHTML = `<circle cx="22" cy="22" r="22" fill="#ffffff" fill-opacity="0.12"/>${shape}`;
  return place(svg, x, y);
}

function el(tag, className, text) {
  const e = document.createElement(tag);
  e.className = className;
  if (text !== undefined) e.textContent = text;
  return e;
}

function place(e, x, y) {
  e.style.left = `${x}px`;
  e.style.top = `${y}px`;
  return e;
}

// Web mercator, in world units: the whole world is 0..1 on both axes.
function mercator([lon, lat]) {
  const s = Math.sin((lat * Math.PI) / 180);
  return [(lon + 180) / 360, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
}

function unmercator(x, y) {
  return [x * 360 - 180, (Math.atan(Math.sinh((0.5 - y) * 2 * Math.PI)) * 180) / Math.PI];
}

// The view that fits every point inside the padded map box, no closer than MAX_ZOOM.
function fit(points, w, h) {
  if (!points.length) return null;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min(
    Math.max(1, w - PAD.left - PAD.right) / (x1 - x0),
    Math.max(1, h - PAD.top - PAD.bottom) / (y1 - y0),
    TILE * 2 ** MAX_ZOOM,
  );
  return {
    x: (x0 + x1) / 2 + (PAD.right - PAD.left) / 2 / scale,
    y: (y0 + y1) / 2 + (PAD.bottom - PAD.top) / 2 / scale,
    scale,
  };
}

function toScreen([x, y], cam, w, h) {
  return [(x - cam.x) * cam.scale + w / 2, (y - cam.y) * cam.scale + h / 2];
}

function mapStyle(archiveUrl) {
  const road = (id, kind, color, widths, minzoom = 0) => ({
    id, type: "line", source: "osm", "source-layer": "roads", minzoom,
    filter: ["==", ["get", "kind"], kind],
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": color, "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], ...widths] },
  });
  return {
    version: 8,
    sources: { osm: { type: "vector", url: `pmtiles://${archiveUrl}` } },
    layers: [
      { id: "background", type: "background", paint: { "background-color": LAND } },
      { id: "earth", type: "fill", source: "osm", "source-layer": "earth", paint: { "fill-color": LAND } },
      { id: "water", type: "fill", source: "osm", "source-layer": "water", paint: { "fill-color": WATER } },
      {
        id: "rivers", type: "line", source: "osm", "source-layer": "water",
        filter: ["in", ["geometry-type"], ["literal", ["LineString", "MultiLineString"]]],
        paint: { "line-color": "#1f3a52", "line-width": ["interpolate", ["linear"], ["zoom"], 8, 0.5, 13, 3] },
      },
      road("minor-roads", "minor_road", "#24282d", [11, 1, 15, 6], 11),
      road("major-roads", "major_road", "#3a3f45", [7, 0.8, 12, 3, 15, 9]),
      road("highway-casing", "highway", "#5d636b", [5, 2, 10, 6, 14, 14]),
      road("highway", "highway", "#8b919a", [5, 0.8, 10, 2, 14, 5]),
    ],
  };
}

// Without a map file, or where MapLibre can't run, the pins and the truck sit on a plain background.
async function startMap() {
  try {
    const head = await fetch("map.pmtiles", { method: "HEAD" });
    if (!head.ok) throw new Error(`map.pmtiles: HTTP ${head.status}`);
    const maplibregl = await import("./vendor/maplibre-gl-6.22.0/maplibre-gl.mjs");
    maplibregl.addProtocol("pmtiles", new pmtiles.Protocol().tile);
    basemap = new maplibregl.Map({
      container: "basemap",
      style: mapStyle(new URL("map.pmtiles", location.href).href),
      interactive: false,
      attributionControl: false,
      fadeDuration: 0,
    });
    mapMode = "map";
  } catch (err) {
    console.warn("Drawing without an offline map:", err);
    basemap = null;
    $("basemap").replaceChildren();
    mapMode = "none";
  }
  $("credit").hidden = mapMode !== "map";
  jumpedTo = null;
  render();
}

async function poll() {
  try {
    const timeout = AbortSignal.timeout ? AbortSignal.timeout(POLL_TIMEOUT_MS) : undefined;
    const res = await fetch("api/state", { cache: "no-store", signal: timeout });
    if (res.ok) {
      const state = await res.json();
      if (!latest) listDrawnAt = null;   // the first rows don't wait
      latest = state;
      receivedAt = performance.now();
    }
  } catch {
    // Out of reach: render() says so once LINK_LOST_MS passes, and the next poll tries again.
  }
  render();
  setTimeout(poll, tuning ? TUNING_POLL_MS : POLL_MS);
}

// Pinch to zoom and drag to pan, by touch or mouse, and the wheel zooms. Once
// moved, the map stays where the user put it until they press Fit.
const pointers = new Map();  // pointerId -> [x, y] in the map box
let gesture = null;          // { from: the camera, pts: the pointers } when the gesture last changed shape
let tap = null;              // { id, at, moved } while one finger is down: a tap if it never moves far

function mapPoint(e) {
  const r = $("map").getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
}

function clampScale(s) {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, s));
}

// The camera at `scale` that puts the world point under screen point a, in view
// `from`, under screen point b.
function anchored(from, a, b, scale) {
  const [cx, cy] = [$("map").clientWidth / 2, $("map").clientHeight / 2];
  const wx = from.x + (a[0] - cx) / from.scale;
  const wy = from.y + (a[1] - cy) / from.scale;
  return { x: wx - (b[0] - cx) / scale, y: wy - (b[1] - cy) / scale, scale };
}

function regrip() {
  gesture = camera ? { from: { ...(userCamera ?? camera) }, pts: [...pointers.values()].slice(0, 2) } : null;
}

function onPointerDown(e) {
  if (e.target.closest("#fit, #detail, a")) return;
  try {
    $("map").setPointerCapture(e.pointerId);  // keeps a drag that leaves the map going
  } catch {
    // A pointer the browser no longer tracks: the gesture still works inside the map.
  }
  tap = pointers.size === 0 ? { id: e.pointerId, at: mapPoint(e), moved: false } : null;
  pointers.set(e.pointerId, mapPoint(e));
  regrip();
}

function onPointerMove(e) {
  if (!pointers.has(e.pointerId)) return;
  pointers.set(e.pointerId, mapPoint(e));
  if (tap && !tap.moved) {
    const [x, y] = pointers.get(tap.id) ?? tap.at;
    if (Math.hypot(x - tap.at[0], y - tap.at[1]) < TAP_SLOP_PX) return;  // still a tap
    tap.moved = true;
  }
  if (!gesture || !gesture.pts.length) return;
  const [a, b] = [gesture.pts, [...pointers.values()].slice(0, 2)];
  if (a.length >= 2 && b.length >= 2) {
    const mid = (p) => [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2];
    const gap = (p) => Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) || 1;
    userCamera = anchored(gesture.from, mid(a), mid(b), clampScale((gesture.from.scale * gap(b)) / gap(a)));
  } else {
    userCamera = anchored(gesture.from, a[0], b[0], gesture.from.scale);
  }
  render();
}

function onPointerUp(e) {
  pointers.delete(e.pointerId);
  if (tap && tap.id === e.pointerId && !tap.moved) select(tap.at);
  tap = null;
  regrip();
}

// A tap opens the details of the dot or pin under it, or closes them on empty map.
// Of marks at the same spot, the one drawn last, on top where it can be seen, wins.
function select([x, y]) {
  let best = null;
  for (const m of $("marks").querySelectorAll(".dot, .pin")) {
    const d = Math.hypot(parseFloat(m.style.left) - x, parseFloat(m.style.top) - y);
    if (d <= TAP_REACH_PX && (!best || d <= best.d)) best = { d, id: Number(m.dataset.id) };
  }
  openCard(best ? best.id : null);
}

// Shows a repeater's details, or with null closes them.
function openCard(id) {
  if (id !== selectedId) {
    askingCode = false;
    openedAt = performance.now();
  }
  selectedId = id;
  render();
}

function renderDetail(v) {
  const t = v.targets.find((x) => x.listing_id === selectedId) ?? v.nearby.find((x) => x.listing_id === selectedId);
  if (!t) selectedId = null;   // out of range now, or nothing chosen
  $("detail").hidden = !t;
  if (!t) return;
  $("detail-title").textContent = freqText(t);
  $("detail-name").textContent = t.name;
  const where = v.position ? placeText(v.position, t) : null;
  const near = v.nearby.find((x) => x.listing_id === selectedId);
  const times = near?.heard && near.times_heard ? `, ${near.times_heard} ${near.times_heard === 1 ? "time" : "times"} in all` : "";
  const heard = (near?.heard_now ? "heard since scout started" : heardText(t.last_heard)) + times;
  $("detail-text").textContent = [where, toneText(t) ?? "no tone", t.callsign, heard].filter(Boolean).join(" · ");
  $("detail-sub").textContent = subText(v, t.listing_id);
  const mine = tuning !== null && tuning.id === t.listing_id;
  const done = mine && tuning.doneAt !== null;
  $("tune").textContent = done ? `✓ On ${v.band} now` : mine ? "Tuning…" : `Tune ${v.band}`;
  $("tune").disabled = mine;
  $("tune").classList.toggle("done", done);
  $("tune").hidden = v.radio !== "full" || askingCode;
  $("pair").hidden = !askingCode;
}

// Follows a Tune press to its end: says so when the band is on the repeater, then closes the card.
// Waiting for the band to be quiet can take any time; hearing nothing at all can't.
function followTune(v, now) {
  if (!tuning) return;
  const state = v.sub && v.sub.listing_id === tuning.id ? v.sub.state : null;
  if (tuning.doneAt !== null) {
    if (now - tuning.doneAt < TUNED_SHOW_MS) return;
    if (selectedId === tuning.id) selectedId = null;
    tuning = null;
  } else if (state === "tuned") {
    tuning.doneAt = now;
    tuneNote = null;
  } else if (state === "waiting") {
    tuning.since = now;
  } else if (now - tuning.since > TUNE_GIVE_UP_MS) {
    tuneNote = { id: tuning.id, text: "Can't tell if it tuned. Check the radio, then try again." };
    tuning = null;
  }
}

// What the card says about the band Accept tunes: tuned or waiting for this repeater, or what the
// last Tune press came to, or that tuning needs the radio.
function subText(v, id) {
  if (v.sub && v.sub.listing_id === id) {
    if (v.sub.state === "waiting") return `Waiting: ${v.sub.reason === "just transmitted" ? "you just transmitted" : `${v.band} is busy`}`;
    return `On ${v.band} now · ${{ unconfirmed: "tone set, unconfirmed", confirmed: "tone set", none: "no tone set" }[v.sub.tone]}`;
  }
  if (tuneNote && tuneNote.id === id) return tuneNote.text;
  return v.radio === "full" ? "" : "Tuning needs the radio connected.";
}

function pressTune() {
  if (performance.now() - openedAt < DOUBLE_TAP_MS) return;
  const key = localStorage.getItem(PHONE_KEY);
  if (key) {
    sendTune(selectedId, key);
  } else {
    askingCode = true;
    render();
    $("pair-code").focus();
  }
}

// Trades the code made for this phone on scout for the phone's own key, then tunes.
async function pressPair() {
  const id = selectedId;
  const code = $("pair-code").value.trim();
  if (!/^\d{6}$/.test(code)) {
    tuneNote = { id, text: "The pairing code is 6 digits." };
    render();
    return;
  }
  $("pair-code").value = "";
  try {
    const res = await fetch("api/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Scout-Code": code },
      body: "{}",
      signal: AbortSignal.timeout ? AbortSignal.timeout(POLL_TIMEOUT_MS) : undefined,
    });
    const { message, key } = await res.json();
    if (!res.ok) {
      tuneNote = { id, text: message };
      render();
      return;
    }
    localStorage.setItem(PHONE_KEY, key);
    askingCode = false;
    sendTune(id, key);
  } catch {
    tuneNote = { id, text: "Scout didn't answer. Try again." };
    render();
  }
}

async function sendTune(id, key) {
  tuneNote = null;
  tuning = { id, since: performance.now(), doneAt: null };
  render();
  try {
    const res = await fetch("api/tune", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Scout-Key": key },
      body: JSON.stringify({ listing_id: id }),
      signal: AbortSignal.timeout ? AbortSignal.timeout(POLL_TIMEOUT_MS) : undefined,
    });
    const { message } = await res.json();
    if (res.status === 403) {
      localStorage.removeItem(PHONE_KEY);  // removed on scout, so pair again
      askingCode = true;
    }
    if (!res.ok) {
      tuning = null;
      tuneNote = { id, text: res.status === 403 ? "This phone isn't paired. Enter a code from scout." : message };
    }
  } catch {
    tuning = null;
    tuneNote = { id, text: "Scout didn't answer. Try again." };
  }
  render();
}

function placeText(p, t) {
  const m = metresBetween(p.lat, p.lon, t.lat, t.lon);
  const bearing = (Math.atan2(...along(p, t)) * 180) / Math.PI;
  return `${distanceText(m)} ${COMPASS[Math.round(((bearing + 360) % 360) / 45) % 8]}`;
}

// East and north components from p to t, in metres, near enough for a bearing.
function along(p, t) {
  const north = ((t.lat - p.lat) * Math.PI * 6371000) / 180;
  const east = ((t.lon - p.lon) * Math.PI * 6371000 * Math.cos((p.lat * Math.PI) / 180)) / 180;
  return [east, north];
}

function metresBetween(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180;
  const a = Math.sin(((lat2 - lat1) * r) / 2) ** 2
    + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(((lon2 - lon1) * r) / 2) ** 2;
  return 2 * 6371000 * Math.asin(Math.sqrt(a));
}

function onWheel(e) {
  if (!camera) return;
  e.preventDefault();
  const p = mapPoint(e);
  const from = userCamera ?? camera;
  userCamera = anchored(from, p, p, clampScale(from.scale * Math.exp(-e.deltaY * 0.002)));
  render();
}

$("map").addEventListener("pointerdown", onPointerDown);
$("map").addEventListener("pointermove", onPointerMove);
$("map").addEventListener("pointerup", onPointerUp);
$("map").addEventListener("pointercancel", onPointerUp);
$("map").addEventListener("wheel", onWheel, { passive: false });
$("fit").addEventListener("click", () => {
  userCamera = null;
  render();
});
$("ahead").addEventListener("click", (e) => {
  const row = e.target.closest("[data-id]");
  if (row) openCard(Number(row.dataset.id));
});
$("ahead").addEventListener("pointerdown", () => { listHeld = true; });
for (const end of ["pointerup", "pointercancel"]) window.addEventListener(end, () => { listHeld = false; });
$("detail-close").addEventListener("click", () => openCard(null));
$("tune").addEventListener("click", pressTune);
$("pair-go").addEventListener("click", pressPair);
$("pair-code").addEventListener("keydown", (e) => {
  if (e.key === "Enter") pressPair();
});
window.addEventListener("resize", render);
setInterval(render, 500);
startMap();
poll();
