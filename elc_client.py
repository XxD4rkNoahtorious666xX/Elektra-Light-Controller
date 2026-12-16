"""Small standard-library EKS client for the ELC+ API."""
import json
import socket
import threading


class ELCClient:
    def __init__(self, host="127.0.0.1", port=8765, token="", timeout=8):
        self.host, self.port, self.token, self.timeout = host, port, token, timeout
        self.sock = self.reader = None
        self.lock = threading.RLock()

    def connect(self):
        with self.lock:
            if self.sock is None:
                self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
                self.reader = self.sock.makefile("rb")
            return self

    def close(self):
        with self.lock:
            if self.reader is not None:
                self.reader.close()
            if self.sock is not None:
                self.sock.close()
            self.reader = self.sock = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    def request(self, action, **fields):
        with self.lock:
            self.connect()
            try:
                msg = dict(fields, action=action, token=self.token)
                self.sock.sendall((json.dumps(msg, ensure_ascii=False, allow_nan=False)+"\n").encode("utf-8"))
                line = self.reader.readline(1024*1024+1)
                if not line or len(line)>1024*1024 or not line.endswith(b"\n"):
                    raise ConnectionError("Ufullstendig svar fra ELC+")
                return json.loads(line)
            except (OSError, ValueError):
                # Never silently retry a lighting command: it may already have run.
                self.close()
                raise

    def get_buttons(self):
        return self.request("get_buttons")

    def get_status(self):
        return self.request("get_status")

    def start_sequence(self, name):
        return self.request("start_sequence", name=name)

    def stop_sequence(self, name=None, run_id=None):
        return self.request("stop_sequence", **({"run_id":run_id} if run_id else {"name":name} if name else {}))

    def trigger_preset(self, name):
        return self.request("trigger_preset", name=name)

    def flash_on(self, name, hold_seconds=10):
        return self.request("flash_on", name=name, hold_seconds=hold_seconds)

    def flash_off(self, name):
        return self.request("flash_off", name=name)
