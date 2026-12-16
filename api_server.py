"""ELC+ TCP/JSON transport. This module never accesses Tk or the lighting state."""
from concurrent.futures import Future, TimeoutError
from pathlib import Path
import hmac
import ipaddress
import json
import queue
import secrets
import socket
import threading
import time
import uuid

DEFAULT_PORT = 8765
MAX_LINE = 8192
MAX_CLIENTS = 8
IDLE_TIMEOUT = 120
REQUEST_TIMEOUT = 5


def default_config():
    return dict(enabled=False, host="127.0.0.1", port=DEFAULT_PORT,
                token=secrets.token_hex(24))


def validate_config(config):
    enabled = config.get("enabled", False)
    if type(enabled) is not bool:
        raise ValueError("Ugyldig API-status")
    host = str(ipaddress.IPv4Address(config["host"]))
    if type(config["port"]) is not int or not 1024 <= config["port"] <= 65535:
        raise ValueError("API-port må være 1024–65535")
    token = config["token"]
    if not isinstance(token, str) or not 24 <= len(token) <= 128 or not token.isascii() or not token.isalnum():
        raise ValueError("API-nøkkelen må ha 24–128 bokstaver eller tall")
    return dict(enabled=enabled, host=host, port=config["port"], token=token)


def load_config(path):
    if not Path(path).exists():
        return default_config()
    return validate_config(json.loads(Path(path).read_text(encoding="utf-8")))


class ApiServer:
    """Bounded TCP listener. All commands are queued for the GUI thread."""

    def __init__(self, config):
        self.config = validate_config(config)
        self.commands = queue.Queue(maxsize=64)
        self.stopped = threading.Event()
        self.lock = threading.Lock()
        self.clients = {}
        self.listener = None
        self.thread = None

    @property
    def address(self):
        return self.listener.getsockname() if self.listener is not None else (self.config["host"], self.config["port"])

    def start(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # On Windows prefer exclusive bind; never share an API port.
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.config["host"], self.config["port"]))
            listener.listen(MAX_CLIENTS)
            listener.settimeout(.25)
        except BaseException:
            listener.close()
            raise
        self.listener = listener
        self.thread = threading.Thread(target=self._accept, name="ELC-API", daemon=True)
        self.thread.start()

    def connected(self, session):
        with self.lock:
            return not self.stopped.is_set() and session in self.clients

    def client_count(self):
        with self.lock:
            return len(self.clients)

    def stop(self):
        self.stopped.set()
        if self.listener is not None:
            self.listener.close()
        with self.lock:
            clients = list(self.clients.values())
            self.clients.clear()
        for conn in clients:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
        while True:
            try:
                _, _, future = self.commands.get_nowait()
            except queue.Empty:
                break
            future.cancel()

    def _accept(self):
        while not self.stopped.is_set():
            try:
                conn, addr = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            session = uuid.uuid4().hex
            with self.lock:
                allowed = not self.stopped.is_set() and len(self.clients) < MAX_CLIENTS
                if allowed:
                    self.clients[session] = conn
            if not allowed:
                conn.close()
                continue
            threading.Thread(target=self._client, args=(session, conn),
                             name="ELC-API-client", daemon=True).start()

    def _reply(self, conn, obj):
        conn.sendall((json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))

    def _request(self, session, line):
        try:
            request = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            return dict(success=False, error="Ugyldig JSON")
        if not isinstance(request, dict):
            return dict(success=False, error="Meldingen må være et JSON-objekt")
        token = request.pop("token", None)
        if not isinstance(token, str) or not token.isascii() or not hmac.compare_digest(token, self.config["token"]):
            return dict(success=False, error="Ugyldig API-nøkkel")
        # Never expose the key to the GUI or queue.
        if not self.connected(session):
            return dict(success=False, error="Forbindelsen er lukket")
        future = Future()
        try:
            self.commands.put_nowait((session, request, future))
        except queue.Full:
            return dict(success=False, error="API-køen er full")
        try:
            return future.result(timeout=REQUEST_TIMEOUT)
        except TimeoutError:
            if future.cancel():
                return dict(success=False, error="Kommandoen ble ikke utført før tidsfristen")
            return dict(success=False, error="Tidsavbrudd; utfallet er ukjent. Hent status før eventuelt nytt forsøk.")
        except Exception:
            return dict(success=False, error="API-serveren er stoppet")

    def _client(self, session, conn):
        buf = bytearray()
        last = time.monotonic()
        conn.settimeout(.5)
        try:
            while not self.stopped.is_set():
                if time.monotonic() - last > IDLE_TIMEOUT:
                    break
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                last = time.monotonic()
                buf.extend(chunk)
                while b"\n" in buf:
                    pos = buf.index(b"\n")
                    if pos > MAX_LINE:
                        self._reply(conn, dict(success=False, error="Meldingen er for stor"))
                        return
                    line = bytes(buf[:pos])
                    del buf[:pos+1]
                    # Each complete frame produces exactly one reply.
                    self._reply(conn, self._request(session, line))
                if len(buf) > MAX_LINE:
                    self._reply(conn, dict(success=False, error="Meldingen er for stor"))
                    return
        except (OSError, ValueError, RecursionError):
            pass
        finally:
            with self.lock:
                self.clients.pop(session, None)
            conn.close()
