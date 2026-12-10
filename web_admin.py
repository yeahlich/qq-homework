"""Single-flight login, with isolated candidate credentials and verified promotion."""
import fcntl
import threading
import tempfile
from pathlib import Path
from datetime import datetime, timezone

from homework import HomeworkClient, HomeworkError
from qq_http import Session, start_login, poll_login


class LoginManager:
    def __init__(self, client):
        self.client = client
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self.state = "idle"
        self.image = None
        self.generation = 0
        self.checked_at = None
        self.available = "unknown"
        self.on_login = None

    def snapshot(self):
        with self.lock:
            return {"state": self.state, "available": self.available, "checked_at": self.checked_at,
                    "generation": self.generation}

    def check(self):
        try:
            self.client.list(1, 1)
            available = "ready"
        except HomeworkError as error:
            available = "login_required" if str(error).startswith("LOGIN_REQUIRED") else "unavailable"
        with self.lock:
            self.available = available
            self.checked_at = datetime.now(timezone.utc).isoformat()
        return self.snapshot()

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return False
            self.generation += 1
            self.state, self.image = "preparing", None
            self.stop.clear()
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()
            return True

    def run(self):
        try:
            with (self.client.directory / "login.lock").open("w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    self.update("busy")
                    return
                with tempfile.TemporaryDirectory(prefix="login-", dir=self.client.directory) as temp:
                    directory = Path(temp)
                    start_login(directory)
                    with self.lock:
                        self.image = (directory / "login-qr.png").read_bytes()
                        self.state = "waiting_scan"
                    for _ in range(60):
                        if self.stop.is_set():
                            self.update("cancelled")
                            return
                        result = poll_login(directory)
                        if result["code"] == "0":
                            self.update("verifying")
                            # Serialize promotion with all active reads to avoid overwriting a new login with an old cookie jar.
                            with self.client.lock:
                                HomeworkClient(directory, self.client.group).list(1, 1)
                                candidate = Session(directory)
                                candidate.directory = self.client.directory
                                candidate.save("cookies.txt")
                            with self.lock:
                                self.state, self.available = "success", "ready"
                                self.image = None
                                self.checked_at = datetime.now(timezone.utc).isoformat()
                            if self.on_login:
                                self.on_login()
                            return
                        if result["code"] not in {"66", "67"}:
                            self.update("expired" if result["code"] == "65" else "failed")
                            return
                        self.update("waiting_confirmation" if result["code"] == "67" else "waiting_scan")
                        if self.stop.wait(3):
                            break
                    self.update("expired")
        except (OSError, ValueError, HomeworkError):
            self.update("failed")

    def update(self, state):
        with self.lock:
            self.state = state
            if state not in {"waiting_scan", "waiting_confirmation"}:
                self.image = None

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=1)
