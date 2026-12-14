"""uDMX output worker. No Tk calls are made from this thread."""
import threading
import time


class DMXOutput(threading.Thread):
    def __init__(self, hz=25):
        super().__init__(name='uDMX', daemon=True)
        self.period = 1 / hz
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.frame = bytes(512)
        self.status = 'Kobler til uDMX ...'

    def publish(self, frame):
        snapshot = bytes(frame)
        if len(snapshot) != 512:
            raise ValueError('DMX-buffer må ha 512 kanaler')
        with self.lock:
            self.frame = snapshot

    def get_status(self):
        with self.lock:
            return self.status

    def _status(self, text):
        with self.lock:
            self.status = text

    def stop(self):
        self.stop_event.set()

    @staticmethod
    def _send(dev, frame):
        count = dev.ctrl_transfer(0x40, 2, len(frame), 0, frame, timeout=1000)
        if count != len(frame):
            raise IOError(f'Ufullstendig USB-overføring: {count}/{len(frame)}')

    def run(self):
        try:
            import usb.core
            import usb.util
            import libusb_package
        except ImportError as exc:
            self._status(f'Mangler DMX-bibliotek: {exc}')
            return
        dev = None
        try:
            while not self.stop_event.is_set():
                try:
                    if dev is None:
                        dev = usb.core.find(idVendor=0x16C0, idProduct=0x05DC,
                            backend=libusb_package.get_libusb1_backend())
                        if dev is None:
                            raise RuntimeError('Fant ikke uDMX-adapteren')
                    start = time.monotonic()
                    with self.lock:
                        frame = self.frame
                    self._send(dev, frame)
                    self._status('uDMX tilkoblet · Univers 1')
                    self.stop_event.wait(max(0, self.period - (time.monotonic()-start)))
                except Exception as exc:
                    self._status(f'DMX frakoblet: {exc}')
                    if dev is not None:
                        try:
                            usb.util.dispose_resources(dev)
                        except Exception:
                            pass
                        dev = None
                    self.stop_event.wait(2)
        finally:
            if dev is not None:
                try:
                    self._send(dev, bytes(512))
                except Exception:
                    pass
                finally:
                    try:
                        usb.util.dispose_resources(dev)
                    except Exception:
                        pass
            self._status('DMX stoppet')
