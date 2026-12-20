"""Read-only WLED Peek stream, independent of the lighting output worker."""
import json
import threading
import time
from dataclasses import dataclass

# GUI redraw rate. 0 disables Peek; the ESP controls its actual send rate.
WLED_PREVIEW_FPS = 20
IDLE_TIMEOUT = 1.2
FRAME_TIMEOUT = 2.0
RETRY_DELAY = 6.0


@dataclass(frozen=True)
class LEDFrame:
    width: int
    height: int
    rgb: bytes


def parse_live_frame(message):
    """WLED binary L/1 strips or L/2 matrices. Ignore unknown/malformed frames."""
    if not isinstance(message, bytes) or len(message)<5 or message[0]!=ord('L'):
        return None
    version=message[1]
    if version==1:
        payload=message[2:]
        if len(payload)%3 or len(payload)>3*65536:
            return None
        return LEDFrame(len(payload)//3,1,payload)
    if version==2:
        width,height=message[2:4]
        size=width*height*3
        if not size or len(message)<4+size:
            return None
        # Some downsampled matrices include extra bytes (WLED protocol).
        return LEDFrame(width,height,message[4:4+size])
    return None


def _mac(value):
    if not isinstance(value,str):return ''
    return value.lower().replace(':','').replace('-','').replace('.','').strip()


class WLEDLiveStream:
    """Keep only the newest immutable frame; no network I/O on the GUI thread.

    One stream per device, opened on demand. Verify the MAC in the initial
    WebSocket state/info on the SAME connection before requesting Peek.
    """
    def __init__(self, host, expected_mac):
        self.host=host
        self.expected_mac=expected_mac
        self._lock=threading.Lock()
        self._wake=threading.Event()
        self._stop=threading.Event()
        self._thread=None
        self._requested=0.
        self._frame=None
        self._received=0.

    def latest(self):
        if not self.expected_mac or self._stop.is_set() or WLED_PREVIEW_FPS<=0:return None
        now=time.monotonic()
        with self._lock:
            self._requested=now
            if self._thread is None:
                self._thread=threading.Thread(target=self._run,name='WLED Peek '+self.host,daemon=True)
                self._thread.start()
            frame=self._frame if now-self._received<FRAME_TIMEOUT else None
        self._wake.set()
        return frame

    def invalidate(self):
        with self._lock:
            self._requested=0.
            self._frame=None
            self._received=0.

    def stop(self):
        self._stop.set()
        self.invalidate()
        self._wake.set()

    def _wanted(self):
        with self._lock:
            return not self._stop.is_set() and time.monotonic()-self._requested<IDLE_TIMEOUT

    def _run(self):
        # Optional at runtime: missing dependency disables only the preview.
        try:
            from websockets.sync.client import connect
        except ImportError:
            return
        while not self._stop.is_set():
            if not self._wanted():
                self._wake.wait(.3);self._wake.clear()
                continue
            failed=False
            try:
                with connect('ws://'+self.host+'/ws',open_timeout=2,close_timeout=.3,
                             compression=None,proxy=None,ping_interval=None,
                             max_size=1024*1024,max_queue=4) as ws:
                    deadline=time.monotonic()+2
                    verified=False
                    while self._wanted() and time.monotonic()<deadline:
                        try: message=ws.recv(timeout=.3)
                        except TimeoutError: continue
                        if not isinstance(message,str):continue
                        data=json.loads(message)
                        info=data.get('info') if isinstance(data,dict) else None
                        if isinstance(info,dict):
                            if _mac(info.get('mac'))!=self.expected_mac:
                                raise ValueError('WLED Peek: MAC samsvarer ikke')
                            verified=True
                            break
                    if not verified:raise ValueError('WLED Peek: MAC ikke verifisert')
                    if not self._wanted():continue
                    ws.send('{"lv":true}')
                    last_frame=time.monotonic()
                    while self._wanted():
                        try: message=ws.recv(timeout=.3)
                        except TimeoutError: message=None
                        if isinstance(message,str):
                            data=json.loads(message)
                            info=data.get('info') if isinstance(data,dict) else None
                            if isinstance(info,dict) and _mac(info.get('mac'))!=self.expected_mac:
                                raise ValueError('WLED Peek: MAC endret')
                        frame=parse_live_frame(message)
                        if frame is not None:
                            last_frame=time.monotonic()
                            with self._lock:
                                if not self._stop.is_set() and last_frame-self._requested<IDLE_TIMEOUT:
                                    self._frame=frame
                                    self._received=last_frame
                        if time.monotonic()-last_frame>=FRAME_TIMEOUT:
                            raise TimeoutError('Ingen WLED Peek-rammer')
                    # Closing releases Peek without sending any lighting command.
            except Exception:
                failed=True
            finally:
                with self._lock:
                    self._frame=None
                    self._received=0.
            # Avoid tight reconnect loops and repeated competition with WLED UI.
            if failed:self._stop.wait(RETRY_DELAY)
