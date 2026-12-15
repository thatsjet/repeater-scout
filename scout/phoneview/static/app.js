// Repeater Scout phone view: polls /api/state and draws the map and the list.
// It only reads. Nothing here sends anything to the scout.

const POLL_MS = 2000;
const POLL_TIMEOUT_MS = 5000;
const LINK_LOST_MS = 10000;
const MAX_ZOOM = 12;  // the offline map's most detailed zoom
const TILE = 512;     // MapLibre's zoom 0 is one 512 px tile, so its zoom and fit() agree
const PAD = { top: 44, right: 150, bottom: 40, left: 70 };  // labels sit right of their pins
const SAME_SITE_PX = 24;  // closer than this, two pins would cover each other
const MPH = 0.44704;
const MILE = 1609.344;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const COMPASS = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
const MAP_NOTE = { pending: "", map: " · offline map", none: " · no map" };
const LAND = "#17191c";
const WATER = "#13212e";

const $ = (id) => document.getElementById(id);
const startedAt = performance.now();
let latest = null;      // the last /api/state body
let receivedAt = 0;     // performance.now() when it arrived
let mapMode = "pending";
let basemap = null;     // the MapLibre map when there's an offline map file
let camera = null;      // { x, y, scale }: the last view, in web mercator world units
let jumpedTo = null;

function current(now) {
  const lost = now - (latest ? receivedAt : startedAt) > LINK_LOST_MS;
  if (!latest) return { waiting: !lost, lost, noPosition: true, fixAge: null, position: null, targets: [] };
  const fixAge = latest.fix_age_s === null ? null : latest.fix_age_s + (now - receivedAt) / 1000;
  // ISC-61: between polls the fix keeps ageing, so "no position" shows within half a second of 30 s.
  const noPosition = lost || latest.no_position || fixAge > latest.stale_after_s;
  return {
    waiting: false, lost, noPosition, fixAge, bench: latest.bench === true,
    position: noPosition ? null : latest.position,
    targets: latest.targets,
  };
}

function render() {
  const v = current(performance.now());
  renderStatus(v);
  renderMap(v);
  renderHeading(v);
  renderList(v);
}

function renderStatus(v) {
  let text = "Connecting";
  if (v.lost) text = "Not connected";
  else if (!v.waiting) text = (v.bench ? "Bench position" : v.fixAge === null ? "No GPS" : `GPS ${Math.round(v.fixAge)}s`) + MAP_NOTE[mapMode];
  $("status").textContent = text;
  $("status").classList.toggle("bad", !v.waiting && v.noPosition);
}

function cardText(v) {
  if (v.waiting || !v.noPosition) return null;
  if (v.lost) return ["Not connected", "The phone can't reach the scout. Check that it's still on the scout Wi-Fi."];
  if (v.fixAge === null) {
    return ["No position", "The GPS has no fix yet, so the truck isn't on the map. It shows up with the first fix."];
  }
  return ["No position",
    `The GPS fix is ${Math.round(v.fixAge)} s old, so the truck isn't on the map. It comes back with the next fix.`];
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
  camera = fit(points, w, h) ?? camera;  // with nothing to show, keep the last view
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
  const marks = sites(v.targets, at).reverse().flatMap((s) => pin(s, !v.noPosition));  // the proposal on top
  if (truck) marks.push(truckMark(at(truck), v.position.track_deg));
  $("marks").replaceChildren(...marks);
  for (const label of $("marks").querySelectorAll(".pin-label")) {
    if (label.offsetLeft + label.offsetWidth > w - 4) label.classList.add("left");  // keep it on the map
  }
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

function renderHeading(v) {
  const p = v.position;
  const known = p !== null && p.track_deg !== null;
  const icon = $("heading-icon");
  icon.toggleAttribute("hidden", !known);
  if (known) icon.style.transform = `rotate(${p.track_deg}deg)`;
  const parts = [known ? `Heading ${COMPASS[Math.round(p.track_deg / 45) % 8]}` : "Heading unknown"];
  if (p && p.speed_mps !== null) parts.push(`${Math.round(p.speed_mps / MPH)} mph`);
  $("heading-text").textContent = parts.join(" · ");
  $("heading-text").className = known ? "" : "unknown";
}

function renderList(v) {
  const needGps = !v.waiting && v.noPosition;
  $("ahead-title").textContent = needGps ? "ON YOUR ROUTE · DISTANCES NEED GPS" : "AHEAD ON YOUR ROUTE";
  const rows = v.targets.map((t) => {
    const freq = el("div", "freq", freqText(t));
    if (t.proposed) freq.append(" ", el("span", "tag", "PROPOSED"));
    const what = el("div", "what");
    what.append(freq, el("div", "detail", detailText(t)));
    const row = el("li", t.proposed ? "row proposed" : "row");
    row.append(el("div", "distance", needGps ? "—" : distanceText(t.distance_m)), what);
    return row;
  });
  if (!rows.length && !v.waiting) rows.push(el("li", "empty", "Nothing ahead on your route yet."));
  $("targets").replaceChildren(...rows);
}

function freqText(t) {
  return (t.output_hz / 1e6).toFixed(3) + (t.offset ? ` ${t.offset}` : "");
}

function detailText(t) {
  return [t.name, toneText(t), heardText(t.last_heard)].filter(Boolean).join(" · ");
}

function toneText(t) {
  if (!t.tone) return t.mode === "DV" ? "D-STAR" : null;
  return t.tone.startsWith("D") ? `DCS ${t.tone.slice(1)}` : `${t.tone} Hz`;
}

function heardText(iso) {
  if (!iso) return "never heard";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `heard ${MONTHS[m - 1]} ${d}` + (y === new Date().getFullYear() ? "" : `, ${y}`);
}

function distanceText(m) {
  if (m === null) return "—";
  const mi = m / MILE;
  return `${mi < 10 ? mi.toFixed(1) : Math.round(mi)} mi`;
}

function pin({ lead, x, y, more }, labelled) {
  const kind = lead.proposed ? "proposed" : lead.last_heard ? "heard" : "unheard";
  const dot = place(el("div", `pin ${kind}`), x, y);
  if (!labelled) return [dot];
  const label = place(el("div", `pin-label ${kind}`), x, y);
  const freq = el("div", "freq", freqText(lead));
  if (more) freq.append(el("span", "more", ` and ${more} more`));
  label.append(freq, el("div", "where", lead.last_heard ? lead.name : `${lead.name} · never heard`));
  return [dot, label];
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
      latest = await res.json();
      receivedAt = performance.now();
    }
  } catch {
    // Out of reach: render() says so once LINK_LOST_MS passes, and the next poll tries again.
  }
  render();
  setTimeout(poll, POLL_MS);
}

window.addEventListener("resize", render);
setInterval(render, 500);
startMap();
poll();
