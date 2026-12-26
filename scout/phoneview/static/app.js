// Repeater Scout phone view: polls /api/state and draws the map and the list.
// All it sends is a Tune, for a repeater or a calling frequency, with this phone's key from pairing.

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 5000;
const TUNING_POLL_MS = 500;      // while a tune is under way, so its end shows promptly
const TUNED_SHOW_MS = 2000;      // how long the card says it's tuned before it closes
const TUNE_GIVE_UP_MS = 15000;   // a tune takes about 2 s, so by then something is wrong
const LINK_LOST_MS = 10000;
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
const CALLING = "calling";  // selectedId while the calling frequencies' card is open
const PHONE_KEY = "scout-phone-key";  // where the phone keeps its key from pairing; one scout refuses is dropped
const MILE = 1609.344;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
const LAND = "#17191c";
const WATER = "#13212e";

const $ = (id) => document.getElementById(id);
let latest = null;      // the last /api/state body
let receivedAt = performance.now();  // when it arrived, or the page started
let basemap = null;     // the MapLibre map when there's an offline map file
let noMap = false;      // there's no map file, or MapLibre can't run here
let camera = null;      // { x, y, scale }: the last view, in web mercator world units
let userCamera = null;  // the view the user pinched or dragged to; null follows the truck and targets
let selectedId = null;  // the repeater whose card is open, or CALLING
let openedAt = -Infinity;  // when they opened
let listDrawn = null;   // what the list shows, so it's redrawn only when that changes
let listHeld = false;   // a finger is on the list, which then isn't redrawn: a tap on a replaced row would be lost
let tuneNote = null;    // { id, text }: what the last Tune press for that pick came to
let tuning = null;      // { id, card, since, doneAt }: the Tune press its card is still following
let askingCode = false; // the card is asking for the pairing code
let wanted = null;      // what to tune once it has it
let jumpedTo = null;

function current(now) {
  const lost = now - receivedAt > LINK_LOST_MS;
  if (!latest) return { waiting: !lost, lost, noPosition: lost, fixAge: null, position: null, targets: [], nearby: [], calling: [] };
  const fixAge = latest.fix_age_s === null ? null : latest.fix_age_s + (now - receivedAt) / 1000;
  // Between polls the fix keeps ageing, so "no position" shows within half a second of 30 s.
  const noPosition = lost || latest.no_position || fixAge > latest.stale_after_s;
  return {
    waiting: false, lost, noPosition, fixAge, bench: latest.bench, logging: latest.logging,
    position: noPosition ? null : latest.position,
    targets: latest.targets,
    nearby: noPosition ? [] : latest.nearby,
    radio: latest.radio,
    tune: latest.tune,
    calling: latest.calling_hz,
  };
}

// One name for whatever a Tune is for. A pick is { listing_id } or { calling_hz }, and the scout's state says it the same way.
function idOf(pick) {
  return pick.listing_id ?? `calling ${pick.calling_hz}`;
}

function render() {
  const now = performance.now();
  const v = current(now);
  followTune(v, now);
  renderStatus(v);
  renderMap(v);
  renderDetail(v);
  renderList(v);
}

// Only what's wrong: a good GPS fix and a working map say nothing, and the red card says there's no position.
function renderStatus(v) {
  const text = v.waiting ? "Connecting" : v.noPosition ? "" : !v.logging ? "Not logging" : v.bench ? "Bench" : noMap ? "No map" : "";
  $("status").textContent = text;
  $("status").hidden = !text;
}

function cardText(v) {
  if (!v.noPosition) return null;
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
  box.classList.toggle("dim", v.noPosition);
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
  $("call").hidden = !v.calling.length;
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
  taken.push(...[$("logo"), $("status"), $("call"), $("fit"), $("credit")].filter((e) => !e.hidden).map((e) => boxOf(e)));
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
function renderList(v) {
  const shows = JSON.stringify([v.waiting, v.noPosition, v.targets]);
  if (listHeld || shows === listDrawn) return;
  listDrawn = shows;
  const proposal = v.noPosition ? undefined : v.targets.find((t) => t.proposed);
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
    row.append(el("div", "freq", freqText(t)), el("div", "distance", v.noPosition ? "—" : distanceText(t.distance_m)),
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
  return [dot, mapLabel(text, kind === "heard" ? "target" : kind, x, y, lead.proposed ? 16 : 12,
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
  } catch (err) {
    console.warn("Drawing without an offline map:", err);
    $("basemap").replaceChildren();
    noMap = true;
  }
  $("credit").hidden = !basemap;
  render();
}

async function poll() {
  try {
    const res = await fetch("api/state", { cache: "no-store", signal: AbortSignal.timeout?.(POLL_TIMEOUT_MS) });
    if (res.ok) {
      latest = await res.json();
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
  if (e.target.closest("#call, #fit, a")) return;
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
    const [x, y] = pointers.get(tap.id);
    if (Math.hypot(x - tap.at[0], y - tap.at[1]) < TAP_SLOP_PX) return;  // still a tap
    tap.moved = true;
  }
  if (!gesture) return;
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

// Opens a repeater's card or, with CALLING, the calling frequencies', or with null closes it.
function openCard(id) {
  if (id !== selectedId) {
    askingCode = false;
    openedAt = performance.now();
  }
  selectedId = id;
  render();
}

function renderDetail(v) {
  const calling = selectedId === CALLING && v.calling.length > 0;
  const t = v.targets.find((x) => x.listing_id === selectedId) ?? v.nearby.find((x) => x.listing_id === selectedId);
  if (!t && !calling) selectedId = null;   // out of range now, or nothing chosen
  $("detail").hidden = selectedId === null;
  $("detail").classList.toggle("calling", calling);
  if (selectedId === null) return;
  if (calling) describeCalling(v);
  else describeRepeater(v, t);
  const canTune = v.radio === "full" && !askingCode;
  $("detail-tune").textContent = tuneText(v, calling ? v.calling.map((hz) => idOf({ calling_hz: hz })) : [selectedId]);
  tuneButton($("tune"), $("tune"), selectedId, "Tune radio");
  $("tune").hidden = calling || !canTune;
  $("tune-first").hidden = !canTune;
  $("calls").hidden = !calling || askingCode;
  $("pair").hidden = !askingCode;
}

// The calling frequencies, a button each. The buttons stay while the frequencies
// do: one replaced under a finger would never be clicked. With no radio they
// still say what to dial by hand.
function describeCalling(v) {
  $("detail-title").textContent = "Calling frequencies";
  $("detail-name").textContent = $("detail-text").textContent = "";
  if ($("calls").dataset.hz !== v.calling.join()) {
    $("calls").dataset.hz = v.calling.join();
    $("calls").replaceChildren(...v.calling.map((hz) => {
      const button = el("button", "tune");
      button.type = "button";
      button.append(el("span", "band", bandText(hz)), el("span", "freq"));
      button.addEventListener("click", () => pressTune({ calling_hz: hz }));
      return button;
    }));
  }
  v.calling.forEach((hz, i) => {
    const button = $("calls").children[i];
    tuneButton(button, button.lastChild, idOf({ calling_hz: hz }), (hz / 1e6).toFixed(3));
    if (v.radio !== "full") button.disabled = true;
  });
}

function bandText(hz) {
  return hz < 200e6 ? "2 m" : hz < 300e6 ? "1.25 m" : "70 cm";
}

// A Tune button says how its own tune is going, in `words`, and `idle` the rest of the time.
function tuneButton(button, words, id, idle) {
  const mine = tuning !== null && tuning.id === id;
  const done = mine && tuning.doneAt !== null;
  words.textContent = done ? "✓ Tuned" : mine ? "Tuning…" : idle;
  button.disabled = mine;
  button.classList.toggle("done", done);
}

function describeRepeater(v, t) {
  $("detail-title").textContent = freqText(t);
  $("detail-name").textContent = t.name;
  const where = v.position ? `${distanceText(t.distance_m)} ${COMPASS[Math.round(t.bearing_deg / 45) % 8]}` : null;
  const near = v.nearby.find((x) => x.listing_id === selectedId);
  const times = near?.heard && near.times_heard ? `, ${near.times_heard} ${near.times_heard === 1 ? "time" : "times"} in all` : "";
  const lastHeard = t.last_heard ? `heard ${shortDate(t.last_heard)}` : "never heard";
  const heard = (near?.heard_now ? "heard since scout started" : lastHeard) + times;
  $("detail-text").textContent = [where, toneText(t) ?? "no tone", t.callsign, heard].filter(Boolean).join(" · ");
}

// Follows a Tune press to its end: says so when the radio has taken it, then closes the card.
// Waiting for you to stop transmitting can take any time; hearing nothing at all can't.
function followTune(v, now) {
  if (!tuning) return;
  const state = v.tune && idOf(v.tune) === tuning.id ? v.tune.state : null;
  if (tuning.doneAt !== null) {
    if (now - tuning.doneAt < TUNED_SHOW_MS) return;
    if (selectedId === tuning.card) selectedId = null;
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

// What the card says about the radio: tuned or waiting for one of the card's picks, or
// what the last Tune press came to, or that tuning needs the radio.
function tuneText(v, ids) {
  if (v.tune && ids.includes(idOf(v.tune))) {
    if (v.tune.state === "waiting") {
      return v.tune.reason === "transmitting" ? "Waiting: you're transmitting" : "Waiting for the radio";
    }
    return `Tuned · ${{ unconfirmed: "tone set, unconfirmed", confirmed: "tone set", none: "no tone set" }[v.tune.tone]}`;
  }
  if (tuneNote && ids.includes(tuneNote.id)) return tuneNote.text;
  return v.radio === "full" ? "" : "Tuning needs the radio connected.";
}

function pressTune(pick) {
  if (performance.now() - openedAt < DOUBLE_TAP_MS) return;
  wanted = pick;
  const key = localStorage.getItem(PHONE_KEY);
  if (key) {
    sendTune(pick, key);
  } else {
    askingCode = true;
    render();
    $("pair-code").focus();
  }
}

// Trades the code made for this phone on scout for the phone's own key, then tunes.
async function pressPair() {
  const id = idOf(wanted);
  const code = $("pair-code").value.trim();
  if (!/^\d{6}$/.test(code)) {
    tuneNote = { id, text: "The pairing code is 6 digits." };
    render();
    return;
  }
  $("pair-code").value = "";
  const res = await post("api/pair", { "X-Scout-Code": code });
  if (!res.ok) {
    tuneNote = { id, text: res.message };
    render();
    return;
  }
  localStorage.setItem(PHONE_KEY, res.key);
  askingCode = false;
  sendTune(wanted, res.key);
}

async function sendTune(pick, key) {
  const id = idOf(pick);
  tuneNote = null;
  tuning = { id, card: selectedId, since: performance.now(), doneAt: null };
  render();
  const res = await post("api/tune", { "Content-Type": "application/json", "X-Scout-Key": key },
    JSON.stringify(pick));
  if (res.status === 403) {
    localStorage.removeItem(PHONE_KEY);  // removed on scout, so pair again
    askingCode = true;
  }
  if (!res.ok) {
    tuning = null;
    tuneNote = { id, text: res.message };
  }
  render();
}

// Scout's answer to a POST: { ok, status, message, and for a pairing the key }.
async function post(path, headers, body) {
  try {
    const res = await fetch(path, { method: "POST", headers, body, signal: AbortSignal.timeout?.(POLL_TIMEOUT_MS) });
    return { ok: res.ok, status: res.status, ...(await res.json()) };
  } catch {
    return { ok: false, message: "Scout didn't answer. Try again." };
  }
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
$("tune").addEventListener("click", () => pressTune({ listing_id: selectedId }));
$("call").addEventListener("click", () => openCard(CALLING));
$("pair-go").addEventListener("click", pressPair);
$("pair-code").addEventListener("keydown", (e) => {
  if (e.key === "Enter") pressPair();
});
window.addEventListener("resize", render);
setInterval(render, 500);
startMap();
poll();
