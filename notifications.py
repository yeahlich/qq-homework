"""Optional persistent login-state webhook; one serial checker per deployment."""
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Notifications:
    def __init__(self, manager, url, admin_url, interval=3600, token="", bark_key=""):
        self.manager, self.url, self.admin_url = manager, url, admin_url
        self.interval, self.token = interval, token
        self.bark_key = bark_key
        for value in (url, admin_url):
            parsed = urllib.parse.urlsplit(value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Webhook and admin URLs must be HTTP(S) URLs without user information")
        if interval < 60:
            raise ValueError("LOGIN_CHECK_INTERVAL must be at least 60 seconds")
        self.path = manager.client.directory / "notifications.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"notified": None, "pending": None}
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def save(self):
        fd, name = tempfile.mkstemp(prefix=".notifications-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(self.state, file)
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def tick(self, status=None):
        status = self.manager.check()["available"] if status is None else status
        if status not in {"ready", "login_required"}:
            return  # Network or QQ errors are not evidence of logout or recovery.
        pending = self.state["pending"]
        if pending and pending["status"] != status:
            self.state["pending"] = pending = None
            self.save()
        if not pending:
            if self.state["notified"] == status:
                return
            if self.state["notified"] is None and status == "ready":
                self.state["notified"] = status
                self.save()
                return
            pending = {"id": str(uuid.uuid4()), "event": "login.required" if status == "login_required" else "login.restored",
                       "status": status, "occurred_at": datetime.now(timezone.utc).isoformat(),
                       "admin_url": self.admin_url,
                       "message": "QQ 作业服务需要重新登录，请打开管理页扫码。" if status == "login_required" else "QQ 作业读取已恢复。"}
            self.state["pending"] = pending
            self.save()
        self.deliver(pending)
        self.state = {"notified": status, "pending": None}
        self.save()

    def send_test(self):
        self.deliver({"id": str(uuid.uuid4()), "event": "notification.test", "status": "test",
                      "occurred_at": datetime.now(timezone.utc).isoformat(), "admin_url": self.admin_url,
                      "message": "这是一条测试通知，点击可打开作业管理页。"})

    def deliver(self, pending):
        headers = {"Content-Type": "application/json", "User-Agent": "Homework-Webhook/1.0"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        payload = pending
        if self.bark_key:
            payload = {"device_key": self.bark_key,
                       "title": {"login_required": "QQ 作业需要重新登录", "ready": "QQ 作业已恢复", "test": "QQ 作业推送测试"}[pending["status"]],
                       "body": pending["message"], "url": self.admin_url, "group": "QQ 作业"}
        request = urllib.request.Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode(), headers=headers, method="POST")
        with self.opener.open(request, timeout=10) as response:
            if not 200 <= response.status < 300:
                raise OSError("Webhook did not acknowledge delivery")
            if self.bark_key and json.loads(response.read(65536)).get("code") != 200:
                raise OSError("Bark did not acknowledge delivery")

    def run(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                self.tick()
            except (OSError, ValueError):
                logging.getLogger(__name__).warning("Login notification check or delivery failed; retry on next interval")
            self.wake.wait(self.interval)

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=1)
