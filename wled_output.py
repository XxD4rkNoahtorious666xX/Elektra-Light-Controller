"""Asynchronous WLED JSON API output for ELC+ (standard library only)."""
import copy
import json
import re
import threading
import time
import urllib.request
from urllib.parse import urlsplit


def normalize_host(value):
    value = value.strip().lower()
    if not value or not re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", value):
        raise ValueError("Oppgi IPv4-adresse eller vertsnavn, uten http:// eller sti.")
    parsed = urlsplit("http://" + value)
    if not parsed.hostname or (parsed.port is not None and not 1 <= parsed.port <= 65535):
        raise ValueError("Ugyldig WLED-adresse")
    return value


def byte(value):
    return max(0, min(255, int(value)))


def segment_names(state):
    """Read display-only names; never send them back as state commands."""
    names={}
    for index, seg in enumerate(state.get("seg", [])):
        if seg.get("stop", 1) <= seg.get("start", 0):
            continue
        name=seg.get("n", "")
        if isinstance(name,str) and name.strip():
            names[str(int(seg.get("id", index)))]=name.strip()
    return names


def normalize_state(state):
    """Keep controllable properties; never modify physical segment boundaries."""
    result = {"on": bool(state["on"]), "bri": max(1, byte(state["bri"])), "seg": []}
    for index, seg in enumerate(state.get("seg", [])):
        if seg.get("stop", 1) <= seg.get("start", 0):
            continue
        colors = []
        for color in seg.get("col", [[255, 255, 255]]):
            if isinstance(color, list) and len(color) in (3, 4):
                colors.append([byte(v) for v in color])
        while len(colors) < 3:
            colors.append([0, 0, 0])
        row = dict(id=int(seg.get("id", index)), on=bool(seg.get("on", True)),
                   bri=max(1, byte(seg.get("bri", 255))), col=colors[:3],
                   fx=byte(seg.get("fx", 0)), sx=byte(seg.get("sx", 128)),
                   ix=byte(seg.get("ix", 128)), pal=byte(seg.get("pal", 0)))
        for k in ("c1", "c2", "c3"):
            if k in seg:
                row[k] = byte(seg[k])
        for k in ("o1", "o2", "o3", "rev", "mi"):
            if k in seg:
                row[k] = bool(seg[k])
        result["seg"].append(row)
    return result


class WLEDOutput(threading.Thread):
    """One serial worker per physical device; latest command replaces pending commands."""
    def __init__(self, host, timeout=1.2):
        super().__init__(daemon=True)
        self.host = normalize_host(host)
        self.timeout = timeout
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._desired = None
        self._last_sent = None
        self._status = dict(online=False, message="Kobler til …", state=None, effects=[], palettes=[], segment_names={})
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def publish(self, state):
        with self._lock:
            if self._desired == state:
                return
            self._desired = copy.deepcopy(state)
        self._wake.set()

    def status(self):
        with self._lock:
            return copy.deepcopy(self._status)

    def stop(self):
        self._stop_event.set()
        self._wake.set()

    def _request(self, path, payload=None):
        body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        req = urllib.request.Request("http://" + self.host + path, data=body,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
        with self._opener.open(req, timeout=self.timeout) as response:
            return json.loads(response.read(1024 * 1024))

    def _poll(self):
        data = self._request("/json")
        state = normalize_state(data["state"])
        if not isinstance(data.get("info"), dict):
            raise ValueError("Ikke et gyldig WLED-svar")
        with self._lock:
            self._status = dict(online=True, message="Tilkoblet", state=state,
                                effects=data.get("effects", []), palettes=data.get("palettes", []),
                                segment_names=segment_names(data["state"]))
        return state

    def run(self):
        next_poll = 0.0
        online = False
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                if now >= next_poll:
                    observed = self._poll()
                    if not online:
                        self._last_sent = observed
                    online = True
                    next_poll = now + 5
                with self._lock:
                    desired = copy.deepcopy(self._desired)
                if desired is not None and desired != self._last_sent:
                    if self._stop_event.is_set():
                        break
                    result = self._request("/json/state", {**desired, "tt": 0})
                    if not isinstance(result, dict) or result.get("success") is not True:
                        raise ValueError("WLED avviste kommandoen")
                    self._last_sent = desired
                    with self._lock:
                        self._status.update(online=True, message="Tilkoblet")
                self._wake.wait(.10 if online else .5)
                self._wake.clear()
                # Throttle even if a slider constantly schedules changes.
                self._stop_event.wait(.06)
            except Exception as exc:
                online = False
                with self._lock:
                    self._status.update(online=False, message="Frakoblet / feil", error=str(exc))
                self._last_sent = None
                next_poll = 0
                self._stop_event.wait(1.5)
