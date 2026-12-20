"""Manual unicast Art-Net ArtDmx transport (no discovery, RDM or sync)."""
import ipaddress
import json
import socket
import struct
import threading
import time

PORT = 6454
MAGIC = b'Art-Net\x00'
TIMEOUT = 2.5


def encode_artdmx(address, frame, sequence=0):
    frame = bytes(frame)
    if not (0 <= address <= 32767 and 0 <= sequence <= 255
            and 2 <= len(frame) <= 512 and len(frame) % 2 == 0):
        raise ValueError('Ugyldige ArtDmx-felt')
    return (MAGIC + struct.pack('<H', 0x5000) + struct.pack('>H', 14)
            + bytes((sequence, 0)) + struct.pack('<H', address)
            + struct.pack('>H', len(frame)) + frame)


def parse_artdmx(packet):
    if len(packet) < 18 or packet[:10] != MAGIC + b'\x00\x50':
        return None
    if int.from_bytes(packet[10:12], 'big') < 14 or packet[15] & 128:
        return None
    length = int.from_bytes(packet[16:18], 'big')
    if length < 2 or length > 512 or length % 2 or len(packet) != 18 + length:
        return None
    return int.from_bytes(packet[14:16], 'little'), packet[12], packet[18:]


def default_artnet_config():
    return dict(enabled=False, host='127.0.0.1', base=0, universes=1)


def validate_artnet_config(config):
    ip = ipaddress.IPv4Address(config['host'])
    if ip.is_multicast or ip.is_unspecified or ip.is_reserved or int(ip) == 0xffffffff:
        raise ValueError('Oppgi en konkret IPv4-mottakeradresse (unicast).')
    enabled = config['enabled']
    base, count = config['base'], config['universes']
    if type(enabled) is not bool or type(base) is not int or type(count) is not int:
        raise ValueError('Ugyldig Art-Net-konfigurasjon.')
    if not (1 <= count <= 8 and 0 <= base <= 32768-count):
        raise ValueError('Velg 1–8 universer innen Port-Address 0–32767.')
    return dict(enabled=enabled, host=str(ip), base=base, universes=count)


def load_artnet_config(path):
    if not path.exists():
        return default_artnet_config()
    return validate_artnet_config(json.loads(path.read_text(encoding='utf-8')))


class ArtNetOutput(threading.Thread):
    """Latest final DMX frames; independent UDP sender, at most 40 Hz."""
    def __init__(self, config, hz=40):
        super().__init__(name='ArtNetOutput', daemon=True)
        self.config = validate_artnet_config(config)
        self.interval = 1 / min(40, max(1, hz))
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.snapshot = None
        self.blackout = False
        self.packets = 0
        self.last_send = None
        self.error = ''

    def publish(self, frames):
        data = tuple(bytes(frames[i]) for i in range(1, self.config['universes'] + 1))
        if any(len(frame) != 512 for frame in data):
            raise ValueError('Forventet 512 DMX-kanaler per univers')
        with self.lock:
            self.snapshot = data

    def stop(self, blackout=False):
        self.blackout = blackout
        self.stopped.set()

    def diagnostics(self):
        with self.lock:
            return dict(running=self.is_alive() and not self.stopped.is_set(),
                        packets=self.packets, last_send=self.last_send, error=self.error)

    def run(self):
        base = self.config['base']
        count = self.config['universes']
        sequence = [0] * count
        previous = [None] * count
        timestamps = [0.] * count
        dest = (self.config['host'], PORT)
        def send(sock, i, frame):
            sequence[i] = sequence[i] % 255 + 1
            sock.sendto(encode_artdmx(base+i, frame, sequence[i]), dest)
            with self.lock:
                self.packets += 1
                self.last_send = time.monotonic()
            previous[i], timestamps[i] = frame, time.monotonic()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                while not self.stopped.is_set():
                    with self.lock:
                        frames = self.snapshot
                    failure = ''
                    if frames is not None:
                        for i, frame in enumerate(frames):
                            if self.stopped.is_set(): break
                            if frame != previous[i] or time.monotonic()-timestamps[i] >= 1.0:
                                try: send(sock, i, frame)
                                except OSError as exc: failure = str(exc)
                        with self.lock:
                            # Retain error until a new successful send.
                            if failure: self.error = failure
                            elif all(frame == previous[i] for i, frame in enumerate(frames)): self.error = ''
                    self.stopped.wait(self.interval)
                if self.blackout:
                    for i in range(count):
                        try: send(sock, i, bytes(512))
                        except OSError: pass
        except OSError as exc:
            with self.lock: self.error = str(exc)


class ArtNetReceiver:
    """Nonblocking single-universe receiver. Locks onto one source until timeout."""
    def __init__(self, host='127.0.0.1'):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind((str(ipaddress.IPv4Address(host)), PORT))
            self.socket.setblocking(False)
        except Exception:
            self.socket.close()
            raise
        self.address = None
        self.reset()

    def reset(self):
        self.source = None
        self.source_endpoint = None
        self.last_seen = None
        self.last_sequence = 0
        self.frame = None

    def poll(self, address):
        if address != self.address:
            self.reset()
            self.address = address
        for _ in range(256):
            try: packet, endpoint = self.socket.recvfrom(2048)
            except BlockingIOError: break
            result = parse_artdmx(packet)
            if result is None or result[0] != address: continue
            _, seq, frame = result
            now = time.monotonic()
            active = self.last_seen is not None and now-self.last_seen < TIMEOUT
            if active and endpoint[0] != self.source: continue
            if active and endpoint == self.source_endpoint and seq and self.last_sequence:
                delta = (seq-self.last_sequence) % 255
                if not 1 <= delta <= 127: continue
            self.source, self.source_endpoint = endpoint[0], endpoint
            self.last_sequence, self.last_seen, self.frame = seq, now, frame
        return self.frame

    def close(self):
        self.socket.close()


def axis_word(frame, coarse, fine=0):
    """1-based channel mapping; fine=0 expands 8-bit to exact full-range 16-bit."""
    if not 1 <= coarse <= len(frame) or not 0 <= fine <= len(frame):
        raise ValueError('Valgt kanal finnes ikke i mottatt DMX-ramme.')
    c = frame[coarse-1]
    return (c << 8) | (frame[fine-1] if fine else c)
