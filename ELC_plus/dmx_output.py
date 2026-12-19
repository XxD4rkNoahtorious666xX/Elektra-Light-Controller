"""uDMX USB worker; the adapter maintains its own DMX output."""
import threading
import time


class DMXOutput(threading.Thread):
    def __init__(self, hz=20, block_size=32):
        super().__init__(name='uDMX', daemon=True)
        self.period = 1 / hz
        self.block_size = max(1, min(512, int(block_size)))
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.frame = bytes(512)
        self.status = 'Kobler til uDMX ...'
        self.last_transfer = None  # Last completed send that actually transferred USB data.

    def publish(self, frame):
        snapshot = bytes(frame)
        if len(snapshot) != 512:
            raise ValueError('DMX-buffer må ha 512 kanaler')
        with self.lock:
            self.frame = snapshot

    def get_status(self):
        with self.lock:
            return self.status

    def get_diagnostics(self):
        with self.lock:
            return dict(status=self.status, last_transfer=self.last_transfer)

    def _status(self, text):
        with self.lock:
            self.status = text

    def stop(self):
        self.stop_event.set()

    def _send(self, dev, frame, previous=None, stopping=False):
        # uDMX SetChannelRange: wValue=count, wIndex=zero-based channel.
        sent = False
        for start in range(0, 512, self.block_size):
            if not stopping and self.stop_event.is_set():
                return False
            end = min(start + self.block_size, 512)
            if previous is not None:
                changed = [i for i in range(start, end) if frame[i] != previous[i]]
                if not changed:
                    continue
                start, end = changed[0], changed[-1] + 1
            payload = frame[start:end]
            count = dev.ctrl_transfer(0x40, 2, len(payload), start, payload, timeout=300)
            if count != len(payload):
                raise IOError(f'Ufullstendig USB-overføring: {count}/{len(payload)}')
            sent = True
            time.sleep(.002)
        if sent:
            with self.lock:
                self.last_transfer = time.monotonic()
        return True

    def run(self):
        try:
            import usb.core
            import usb.util
            import libusb_package
        except ImportError as exc:
            self._status(f'Mangler DMX-bibliotek: {exc}')
            return
        dev = None
        previous = None
        failures = 0
        try:
            while not self.stop_event.is_set():
                start = time.monotonic()
                try:
                    if dev is None:
                        dev = usb.core.find(idVendor=0x16C0, idProduct=0x05DC,
                            backend=libusb_package.get_libusb1_backend())
                        if dev is None:
                            raise RuntimeError('Fant ikke uDMX-adapteren')
                        previous = None
                    with self.lock:
                        frame = self.frame
                    if not self._send(dev, frame, previous):
                        break
                    previous = frame
                    failures = 0
                    self._status('uDMX tilkoblet · Univers 1')
                    self.stop_event.wait(max(0, self.period - (time.monotonic()-start)))
                except Exception as exc:
                    previous = None  # partial write: force full resync
                    failures += 1
                    if dev is not None and failures < 3:
                        self._status(f'DMX USB-feil ({failures}/3), prøver igjen: {exc}')
                        self.stop_event.wait(.15)
                        continue
                    self._status(f'DMX frakoblet: {exc}')
                    if dev is not None:
                        try:
                            usb.util.dispose_resources(dev)
                        except Exception:
                            pass
                        dev = None
                    failures = 0
                    self.stop_event.wait(1)
        finally:
            if dev is not None:
                try:
                    self._send(dev, bytes(512), stopping=True)
                except Exception as exc:
                    self._status(f'Blackout mislyktes: {exc}')
                finally:
                    try:
                        usb.util.dispose_resources(dev)
                    except Exception:
                        pass
            if not self.get_status().startswith('Blackout mislyktes'):
                self._status('DMX stoppet')
