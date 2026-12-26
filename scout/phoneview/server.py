"""The phone view's web server: the page and its files, the
offline map, and GET /api/state, built from whatever ScoutState the daemon
supplies. scout.phoneview.attach starts it for the daemon.

The hotspot is open, so anyone nearby can reach this server. Every method but
GET and HEAD gets 405, with two exceptions (scout/pairing.py). POST
/api/pair trades a one-time code from the Pi, in its X-Scout-Code header, for
the phone's own key. POST /api/tune puts the radio on a repeater or a calling
frequency picked on the page, and only with a paired phone's key in its X-Scout-Key header. Custom
headers also keep other web pages from sending either, since the browser asks
first and this server never says yes.

Scout listens and logs the same with no phone connected. Standard
library only.
"""

from __future__ import annotations

import json
import re
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlsplit

from scout import geo
from scout.position import MAX_FIX_AGE_S
from scout.pairing import Paired, Phones
from scout.state import Calling, Position, ScoutState, Target, Tune, offset_sign

STATIC_ROOT = Path(__file__).resolve().parent / "static"
MAX_TARGETS = 4
TUNE_BODY = 'Send {"listing_id": N} or {"calling_hz": N}.'

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    "": "text/plain; charset=utf-8",  # LICENSE
}
# The page may load nothing from anywhere but the Pi. MapLibre starts its
# worker from a blob: URL; older WebKit checks workers against child-src.
CSP = ("default-src 'self'; img-src 'self' data: blob:; worker-src 'self' blob:; "
       "child-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
_RANGE = re.compile(r"bytes=(\d*)-(\d*)")


def state_json(state: ScoutState) -> dict:
    """What GET /api/state returns: the part of a ScoutState the phone view draws."""
    age = state.fix_age_s
    # A fix older than 30 s is no position, never a stale marker.
    no_position = state.position is None or age is None or age > MAX_FIX_AGE_S
    picked = state.tune.target if state.tune else None
    proposed = picked if isinstance(picked, Target) else state.proposal   # a pick, while its tune is under way
    proposed_id = proposed.listing_id if proposed else None
    pos = None if no_position else state.position
    return {
        "fix_age_s": None if age is None else round(age, 1),
        "bench": state.bench,
        "stale_after_s": MAX_FIX_AGE_S,
        "no_position": no_position,
        "position": None if pos is None else {"lat": pos.lat, "lon": pos.lon, "track_deg": pos.track_deg},
        "targets": [_target_json(t, t.listing_id == proposed_id, pos)
                    for t in shown_targets(state.targets_ahead, proposed)],
        "radio": state.mode.value,
        "tune": _tune_json(state.tune),
        "nearby": [] if pos is None else [
            {"listing_id": s.listing_id, "lat": s.lat, "lon": s.lon, "output_hz": s.output_hz, "name": s.name,
             "heard": s.heard, "offset": offset_sign(s), "tone": s.tone, "mode": s.mode, "callsign": s.callsign,
             "last_heard": s.last_heard, "heard_now": s.heard_now, "times_heard": s.times_heard,
             "distance_m": round(geo.distance_m(pos.lat, pos.lon, s.lat, s.lon)),
             "bearing_deg": round(geo.bearing_deg(pos.lat, pos.lon, s.lat, s.lon))}
            for s in state.nearby],
        "calling_hz": [c.output_hz for c in state.calling],
        "logging": state.logging,
    }


def _tune_json(tune: Tune | None) -> dict | None:
    """Where the last Tune is: just tuned, or waiting for the radio."""
    if tune is None:
        return None
    on = tune.target
    return {"listing_id": None if isinstance(on, Calling) else on.listing_id,
            "calling_hz": on.output_hz if isinstance(on, Calling) else None,
            "state": "waiting" if tune.waiting else "tuned", "reason": tune.waiting, "tone": tune.tone}


def picked_in(body: bytes) -> int | Calling | None:
    """What a POST /api/tune asks for, a listing's id or a calling frequency, or None if it asks for neither."""
    try:
        asked = json.loads(body)
    except ValueError:
        return None
    if not isinstance(asked, dict) or len(asked) != 1:
        return None
    [(kind, n)] = asked.items()
    if type(n) is not int:                  # true is an int to isinstance
        return None
    return n if kind == "listing_id" else Calling(n) if kind == "calling_hz" else None


def shown_targets(targets_ahead: tuple[Target, ...], proposed: Target | None) -> list[Target]:
    """The nearest targets ahead, at most MAX_TARGETS of them, always including the proposed one."""
    shown = list(targets_ahead[:MAX_TARGETS])
    if proposed is not None and all(t.listing_id != proposed.listing_id for t in shown):
        shown = shown[:MAX_TARGETS - 1] + [proposed]
    return shown


def _target_json(t: Target, proposed: bool, pos: Position | None) -> dict:
    return {
        "listing_id": t.listing_id, "output_hz": t.output_hz, "offset": offset_sign(t), "mode": t.mode,
        "tone": t.tone, "name": t.name, "callsign": t.callsign, "lat": t.lat, "lon": t.lon,
        "distance_m": None if pos is None or t.distance_m is None else round(t.distance_m),
        "bearing_deg": None if pos is None else round(geo.bearing_deg(pos.lat, pos.lon, t.lat, t.lon)),
        "last_heard": t.last_heard, "proposed": proposed,
    }


def static_file(root: Path, url_path: str) -> Path | None:
    """The file under root that a URL path names, or None when there's none or
    the path would lead out of root. root must be resolved."""
    rel = unquote(url_path).lstrip("/") or "index.html"
    if "\0" in rel:
        return None
    file = (root / rel).resolve()
    return file if file.is_relative_to(root) and file.is_file() else None


def byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    """The first and last byte a Range header asks for, or None to send the
    whole file: no header, or one this server ignores, such as several ranges.
    Raises ValueError when the range holds no byte of the file (416)."""
    m = _RANGE.fullmatch(header.strip()) if header else None
    if m is None or m.group(1) == m.group(2) == "":
        return None
    first, last = m.group(1), m.group(2)
    if first == "":  # the last N bytes
        if int(last) == 0 or size == 0:
            raise ValueError(header)
        return max(0, size - int(last)), size - 1
    start = int(first)
    if last and int(last) < start:
        return None
    if start >= size:
        raise ValueError(header)
    return start, (min(int(last), size - 1) if last else size - 1)


class PhoneViewServer(ThreadingHTTPServer):
    """Serves the phone view. supplier returns the latest ScoutState on each
    /api/state request, or None before the daemon's first step. With no tuner it
    pairs and tunes nothing. Port 0 picks a free port (server_address has it)."""

    daemon_threads = True

    def __init__(self, supplier: Callable[[], ScoutState | None], host: str, port: int, *,
                 map_path: Path, phones: Phones, static_root: Path = STATIC_ROOT,
                 tuner: Callable[[int | Calling], tuple[int, str]] | None = None):
        self.supplier = supplier
        self.tuner = tuner
        self.phones = phones
        self.map_path = map_path
        self.static_root = static_root.resolve()
        super().__init__((host, port), _Handler)

    def stop(self) -> None:
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        # A phone that leaves mid-transfer, or a map request MapLibre cancels, isn't an error.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    server: PhoneViewServer
    protocol_version = "HTTP/1.1"
    timeout = 30   # seconds: a phone that leaves without closing its connection doesn't hold a thread for good

    def version_string(self):
        return "RepeaterScout"

    def do_GET(self):
        self._respond(send_body=True)

    def do_HEAD(self):
        self._respond(send_body=False)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/tune", "/api/pair") or self.server.tuner is None:
            self._refuse()
            return
        if path == "/api/pair":
            self.close_connection = True   # any body goes unread, so the connection can't carry another request
            self._pair()
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= 1024:
            self.close_connection = True
            self._reply(HTTPStatus.BAD_REQUEST, TUNE_BODY)
            return
        raw = self.rfile.read(length)
        if not self.server.phones.knows(self.headers.get("X-Scout-Key")):
            self._reply(HTTPStatus.FORBIDDEN, "This phone isn't paired. Enter a code from scout.")
            return
        pick = picked_in(raw)
        if pick is None:
            self._reply(HTTPStatus.BAD_REQUEST, TUNE_BODY)
            return
        status, message = self.server.tuner(pick)
        self._reply(HTTPStatus(status), message)

    def _pair(self):
        try:
            result = self.server.phones.pair(self.headers.get("X-Scout-Code"))
        except OSError:
            self._reply(HTTPStatus.INTERNAL_SERVER_ERROR, "Scout couldn't save the pairing. Try a new code.")
            return
        if result == "locked":
            minutes = max(1, round(self.server.phones.locked_for() / 60))
            self._reply(HTTPStatus.TOO_MANY_REQUESTS, f"Too many wrong codes. Pairing is locked for {minutes} min.")
        elif isinstance(result, Paired):
            self._reply(HTTPStatus.OK, f"Paired as {result.name}.", key=result.key)
        else:
            self._reply(HTTPStatus.FORBIDDEN, "Wrong code, or it's used or expired.")

    def _reply(self, status: HTTPStatus, message: str, **more: str):
        self._send_json(status, {"message": message} | more)

    def _send_json(self, status: HTTPStatus, data: dict, send_body: bool = True):
        body = json.dumps(data, ensure_ascii=False).encode()
        self._send_head(status, {"Content-Type": "application/json; charset=utf-8",
                                 "Content-Length": str(len(body)), "Cache-Control": "no-store"})
        if send_body:
            self.wfile.write(body)

    def __getattr__(self, name):
        # http.server answers a method by looking up do_<METHOD>: every one but GET and HEAD gets 405.
        if name.startswith("do_"):
            return self._refuse
        raise AttributeError(name)

    def log_request(self, code="-", size="-"):
        pass  # one map load is hundreds of range requests; errors still log

    def log_error(self, format, *args):
        if not format.startswith("Request timed out"):   # an idle connection closing isn't an error
            super().log_error(format, *args)

    def _refuse(self):
        self.close_connection = True
        self._send_head(HTTPStatus.METHOD_NOT_ALLOWED,
                        {"Allow": "GET, HEAD", "Content-Length": "0", "Connection": "close"})

    def _respond(self, send_body: bool):
        path = urlsplit(self.path).path
        if path == "/api/state":
            state = self.server.supplier()
            if state is None:  # the daemon hasn't taken its first step
                self._send_head(HTTPStatus.SERVICE_UNAVAILABLE, {"Content-Length": "0", "Cache-Control": "no-store"})
                return
            self._send_json(HTTPStatus.OK, state_json(state), send_body)
            return
        if path == "/map.pmtiles":
            file = self.server.map_path if self.server.map_path.is_file() else None
        else:
            file = static_file(self.server.static_root, path)
        if file is None:
            self._send_head(HTTPStatus.NOT_FOUND, {"Content-Length": "0"})
            return
        self._send_file(file, send_body)

    def _send_file(self, file: Path, send_body: bool):
        st = file.stat()
        etag = f'"{st.st_size:x}-{st.st_mtime_ns:x}"'
        # Vendored files sit in versioned folders, so a new release is a new URL.
        vendored = file.is_relative_to(self.server.static_root / "vendor")
        headers = {"ETag": etag, "Accept-Ranges": "bytes",
                   "Cache-Control": "public, max-age=31536000, immutable" if vendored else "no-cache",
                   "Content-Type": CONTENT_TYPES.get(file.suffix, "application/octet-stream")}
        if file.suffix == ".html":
            headers["Content-Security-Policy"] = CSP
        if etag in {t.strip() for t in self.headers.get("If-None-Match", "").split(",")}:
            self._send_head(HTTPStatus.NOT_MODIFIED, headers)
            return
        try:
            span = byte_range(self.headers.get("Range"), st.st_size)
        except ValueError:
            self._send_head(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
                            {"Content-Range": f"bytes */{st.st_size}", "Content-Length": "0"})
            return
        status, (start, end) = HTTPStatus.OK, (0, st.st_size - 1)
        if span is not None:
            status, (start, end) = HTTPStatus.PARTIAL_CONTENT, span
            headers["Content-Range"] = f"bytes {start}-{end}/{st.st_size}"
        headers["Content-Length"] = str(end - start + 1)
        self._send_head(status, headers)
        if send_body:
            self._copy(file, start, end - start + 1)

    def _copy(self, file: Path, start: int, length: int):
        with file.open("rb") as f:
            f.seek(start)
            while length:
                chunk = f.read(min(length, 1 << 16))
                if not chunk:  # the file shrank under us: the response is short, so end the connection
                    self.close_connection = True
                    return
                self.wfile.write(chunk)
                length -= len(chunk)

    def _send_head(self, status: HTTPStatus, headers: dict[str, str]):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
