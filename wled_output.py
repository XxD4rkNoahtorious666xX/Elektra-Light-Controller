"""Asynchronous WLED JSON API output for ELC+ (standard library only)."""
import copy
import json
import re
import threading
import time
import http.client
import socket
from urllib.parse import urlsplit
from wled_preview import WLEDLiveStream


def normalize_host(value):
    value = value.strip().lower()
    if not value or not re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", value):
        raise ValueError("Oppgi IPv4-adresse eller vertsnavn, uten http:// eller sti.")
    parsed = urlsplit("http://" + value)
    if not parsed.hostname or (parsed.port is not None and not 1 <= parsed.port <= 65535):
        raise ValueError("Ugyldig WLED-adresse")
    return value


def normalize_mac(value):
    if not isinstance(value,str):
        raise ValueError("MAC-adresse mangler")
    mac=value.strip().lower().replace(":","").replace("-","").replace(".","")
    if not re.fullmatch(r"[0-9a-f]{12}",mac) or mac in ("000000000000","ffffffffffff"):
        raise ValueError("Ugyldig MAC-adresse (12 heksadesimale tegn)")
    return mac


def format_mac(value):
    if not value: return "Ikke registrert"
    mac=normalize_mac(value)
    return ":".join(mac[i:i+2].upper() for i in range(0,12,2))


class IdentityBlocked(Exception):
    pass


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
    """Serial network worker. No write without a configured, freshly verified MAC."""
    def __init__(self, host, timeout=1.2, expected_mac=None):
        super().__init__(daemon=True)
        self.host = normalize_host(host)
        self.expected_mac = normalize_mac(expected_mac) if expected_mac else None
        self.timeout = timeout
        self._preview = WLEDLiveStream(self.host,self.expected_mac)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop_event = threading.Event()
        self._desired = None
        self._last_sent = None
        self._status = dict(online=False, message="Kobler til …", state=None, effects=[], palettes=[],
                            segment_names={}, identity="pending" if self.expected_mac else "unverified",
                            expected_mac=self.expected_mac, observed_mac=None, device_name="")

    def publish(self, state):
        with self._lock:
            if self._desired == state:
                return
            self._desired = copy.deepcopy(state)
        self._wake.set()

    def status(self):
        with self._lock:
            return copy.deepcopy(self._status)

    def preview_frame(self):
        # Normal control identity must be verified too. Peek has its own
        # identity check on its WebSocket, so a recycled IP cannot leak pixels.
        with self._lock:
            ready=self._status.get('online') and self._status.get('identity')=='verified'
        if not ready:
            self._preview.invalidate()
            return None
        return self._preview.latest()

    def stop(self):
        self._preview.stop()
        self._stop_event.set()
        self._wake.set()

    def _connection(self):
        # Resolve once per verification/write pair; never follow redirects.
        # Reuse the same TCP connection when the WLED firmware permits keep-alive.
        parsed=urlsplit("http://"+self.host)
        ip=socket.gethostbyname(parsed.hostname)
        return http.client.HTTPConnection(ip,parsed.port or 80,timeout=self.timeout)

    def _request(self, connection, path, payload=None):
        body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
        connection.request("GET" if body is None else "POST",path,body=body,
                           headers={"Content-Type":"application/json","Accept":"application/json","Host":self.host})
        response=connection.getresponse()
        raw=response.read(1024*1024+1)
        if response.status!=200 or len(raw)>1024*1024:
            raise ValueError("Ugyldig HTTP-svar fra WLED: "+str(response.status))
        return json.loads(raw)

    def _verify_identity(self,info):
        if not isinstance(info,dict):
            raise ValueError("Ikke et gyldig WLED-svar")
        try: observed=normalize_mac(info.get("mac"))
        except ValueError: observed=None
        device_name=str(info.get("name") or "")[:100]
        if observed is None:
            identity="no_mac"; message="MAC kan ikke verifiseres"
        elif self.expected_mac is None:
            identity="unverified"; message="Bekreft MAC i Dev-mode"
        elif self.expected_mac!=observed:
            identity="mismatch"; message="Feil enhet – styring blokkert"
        else:
            identity="verified"; message="Tilkoblet · MAC verifisert"
        with self._lock:
            self._status.update(online=identity=="verified", identity=identity, message=message,
                                observed_mac=observed, device_name=device_name)
            if identity!="verified":
                # Never expose the wrong device's segment data as this fixture.
                self._status.update(state=None,effects=[],palettes=[],segment_names={})
        if identity!="verified":
            self._preview.invalidate()
            raise IdentityBlocked(message)
        return observed

    def _poll(self):
        connection=self._connection()
        try: data=self._request(connection,"/json")
        finally: connection.close()
        self._verify_identity(data.get("info"))
        state=normalize_state(data["state"])
        with self._lock:
            self._status.update(state=state,effects=data.get("effects",[]),palettes=data.get("palettes",[]),
                                segment_names=segment_names(data["state"]))
        return state

    def _send_verified(self):
        # Verify again immediately before each POST, even if the last poll succeeded.
        # No speculative retry of a write without a fresh identity check.
        if not self.expected_mac or self._stop_event.is_set(): return
        connection=self._connection()
        try:
            self._verify_identity(self._request(connection,"/json/info"))
            with self._lock:
                desired=copy.deepcopy(self._desired)
            if desired is None or desired==self._last_sent or self._stop_event.is_set(): return
            result=self._request(connection,"/json/state",{**desired,"tt":0})
            if not isinstance(result,dict) or result.get("success") is not True:
                raise ValueError("WLED avviste kommandoen")
            self._last_sent=desired
        finally: connection.close()

    def run(self):
        next_poll=0.0
        verified=False
        while not self._stop_event.is_set():
            try:
                now=time.monotonic()
                if now>=next_poll:
                    observed=self._poll()
                    if not verified: self._last_sent=observed
                    verified=True
                    next_poll=now+5
                with self._lock:
                    pending=self._desired is not None and self._desired!=self._last_sent
                if pending: self._send_verified()
                self._wake.wait(.10)
                self._wake.clear()
                self._stop_event.wait(.06)
            except IdentityBlocked:
                verified=False
                self._last_sent=None
                next_poll=0
                self._stop_event.wait(2.0)
            except Exception as exc:
                verified=False
                self._preview.invalidate()
                with self._lock:
                    self._status.update(online=False,message="Frakoblet / feil",
                                        identity="offline" if self.expected_mac else "unverified",
                                        observed_mac=None, device_name="", error=str(exc))
                self._last_sent=None
                next_poll=0
                self._stop_event.wait(1.5)
