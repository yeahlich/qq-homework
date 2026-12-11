"""Local homework queries; only sync() and its worker contact QQ."""
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from homework import HomeworkError


_MEANINGFUL = ("title", "subject", "text", "attachments", "submission_required", "qq_status")
_CHINA = ZoneInfo("Asia/Shanghai")


def _now():
    return datetime.now(timezone.utc).isoformat()


class HomeworkCache:
    def __init__(self, client, interval=600):
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("interval must be positive and finite")
        group = str(client.group)
        if not group.isascii() or not group.isdecimal():
            raise ValueError("group must be numeric")
        self.client, self.interval = client, interval
        directory = Path(client.directory)  # /data in the default deployment.
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / f"homework-{int(group)}.sqlite3"
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS homework (
                id TEXT PRIMARY KEY, latest TEXT NOT NULL, previous TEXT,
                changed_at TEXT NOT NULL, available INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS metadata (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
        """)
        row = self._db.execute("SELECT value FROM metadata WHERE id=1").fetchone()
        self._meta = json.loads(row[0]) if row else {
            "last_success": None, "last_attempt": None, "error": None,
            "coverage": {"complete": False, "oldest_date": None}, "changed_at": None,
        }
        self._lock = threading.RLock()
        self._flight = threading.Lock()
        self.wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._closed = False
        self._refreshing = False
        self._failures = 0
        self.on_sync = None

    def _save_meta(self, meta):
        self._db.execute("INSERT OR REPLACE INTO metadata VALUES (1, ?)", (json.dumps(meta),))

    def snapshot(self):
        """Safe sync metadata, including freshness, coverage and pause state."""
        with self._lock:
            result = json.loads(json.dumps(self._meta))
            success = result["last_success"]
            result.update(refreshing=self._refreshing,
                          stale=not success or (datetime.now(timezone.utc) - datetime.fromisoformat(success)).total_seconds() > 2 * self.interval,
                          paused=result["error"] in {"LOGIN_REQUIRED", "QQ_ERROR"})
            return result

    def _ready(self):
        if self._closed:
            raise RuntimeError("cache is closed")
        if self._meta["last_success"] is None:
            raise HomeworkError("CACHE_NOT_READY: no successful homework sync yet")

    @staticmethod
    def _item(row):
        item = json.loads(row[1])
        item.update(previous=json.loads(row[2]) if row[2] else None, changed_at=row[3])
        return item

    def list(self, page=1, page_size=10):
        if not 1 <= page <= 1000 or not 1 <= page_size <= 20:
            raise ValueError("page must be 1..1000; page_size must be 1..20")
        with self._lock:
            self._ready()
            rows = self._db.execute("""SELECT * FROM homework WHERE available=1
                ORDER BY json_extract(latest, '$.published_at') DESC, id DESC LIMIT ? OFFSET ?""",
                (page_size + 1, (page - 1) * page_size)).fetchall()
            more = len(rows) > page_size
            return {"items": [self._item(row) for row in rows[:page_size]], "page": page,
                    "has_more": more, "next_page": page + 1 if more else None, "sync": self.snapshot()}

    def detail(self, homework_id):
        if not homework_id.isascii() or not homework_id.isdecimal():
            raise ValueError("homework_id must be numeric")
        with self._lock:
            self._ready()
            row = self._db.execute("SELECT * FROM homework WHERE id=? AND available=1", (homework_id,)).fetchone()
            if row is None:
                raise HomeworkError("HOMEWORK_NOT_FOUND: no available cached record")
            return {**self._item(row), "sync": self.snapshot()}

    def by_date(self, date):
        if datetime.strptime(date, "%Y-%m-%d").strftime("%Y-%m-%d") != date:
            raise ValueError("date must be YYYY-MM-DD")
        with self._lock:
            self._ready()
            rows = self._db.execute("""SELECT * FROM homework WHERE available=1
                AND substr(json_extract(latest, '$.published_at'), 1, 10)=?
                ORDER BY json_extract(latest, '$.published_at') DESC, id DESC""", (date,)).fetchall()
            status = self.snapshot()
            return {"date": date, "date_basis": "publication date, Asia/Shanghai",
                    "items": [self._item(row) for row in rows],
                    "complete": bool(status["coverage"]["complete"] and not status["stale"]
                                     and not status["error"] and not status["refreshing"]),
                    "note": "No matching publication is not proof that no homework was assigned.",
                    "sync": status}

    def sync(self):
        """Attempt one staged sync; concurrent callers return current status immediately."""
        if not self._flight.acquire(blocking=False):
            return self.snapshot()
        attempted = False
        try:
            with self._lock:
                if self._closed:
                    raise RuntimeError("cache is closed")
                attempted = True
                self._refreshing = True
                meta = {**self._meta, "last_attempt": _now()}
                with self._db:
                    self._save_meta(meta)
                self._meta = meta
                known = {row[0]: row for row in self._db.execute("SELECT * FROM homework")}
            today = datetime.now(_CHINA).date()
            cutoff = (today - timedelta(days=6)).isoformat()
            def recent(item):
                date = (item.get("published_at") or "")[:10]
                return cutoff <= date <= today.isoformat()

            listed, staged, complete = {}, {}, False
            # shortcut: at most 400 listings per sync, exhaustive coverage requires an end flag.
            for page in range(1, 21):
                if self._stop.is_set():
                    raise RuntimeError("cache is closing")
                result = self.client.list(page, 20)
                for item in result["items"]:
                    listed[item["id"]] = item
                if not result["has_more"]:
                    complete = True
                    break
            for ident, item in listed.items():
                old = known.get(ident)
                if not meta["last_success"] or old is None or recent(item) or recent(json.loads(old[1])):
                    if self._stop.is_set():
                        raise RuntimeError("cache is closing")
                    detail = self.client.detail(ident)
                    if detail["id"] != ident:
                        raise ValueError("detail ID mismatch")
                    staged[ident] = detail
            stamp, changed = _now(), False
            dates = [(item.get("published_at") or "")[:10] for item in listed.values()]
            meta = {**meta, "last_success": stamp, "error": None,
                    "coverage": {"complete": complete, "oldest_date": min(filter(None, dates), default=None)}}
            with self._lock, self._db:
                for ident, item in staged.items():
                    old = known.get(ident)
                    previous = old[2] if old else None
                    changed_at = old[3] if old else stamp
                    meaningful = old is None or any(json.loads(old[1]).get(k) != item.get(k) for k in _MEANINGFUL)
                    if meaningful:
                        previous = old[1] if old else None
                        changed_at = stamp
                    changed |= meaningful or bool(old and not old[4])
                    self._db.execute("INSERT OR REPLACE INTO homework VALUES (?, ?, ?, ?, 1)",
                                     (ident, json.dumps(item), previous, changed_at))
                # Rediscovered older IDs keep their last full detail, but become available again.
                for ident in listed.keys() - staged.keys():
                    changed |= not bool(known[ident][4])
                    self._db.execute("UPDATE homework SET available=1 WHERE id=?", (ident,))
                if complete:
                    for ident in known.keys() - listed.keys():
                        if known[ident][4] and recent(json.loads(known[ident][1])):
                            self._db.execute("UPDATE homework SET available=0 WHERE id=?", (ident,))
                            changed = True
                if changed:
                    meta["changed_at"] = stamp
                self._save_meta(meta)
            with self._lock:
                self._meta = meta
                self._failures = 0
        except Exception as error:
            if not attempted:
                raise
            category = str(error).split(":", 1)[0] if isinstance(error, HomeworkError) else "SYNC_FAILED"
            if category not in {"LOGIN_REQUIRED", "QQ_ERROR", "UPSTREAM_UNAVAILABLE"}:
                category = "SYNC_FAILED"
            with self._lock:
                meta = {**self._meta, "error": category}
                with self._db:
                    self._save_meta(meta)
                self._meta = meta
                self._failures = min(self._failures + 1, 12)
        finally:
            with self._lock:
                self._refreshing = False
            # Coalesce wakes received during this attempt; notification never changes sync outcome.
            if attempted:
                self.wake.clear()
            try:
                if attempted:
                    self._notify()
            finally:
                self._flight.release()
        return self.snapshot()

    def _notify(self):
        if self.on_sync:
            try:
                self.on_sync()
            except Exception:
                pass

    def _run(self):
        self.wake.set()
        while not self._stop.is_set():
            status = self.snapshot()
            delay = self.interval if status["paused"] else min(3600, self.interval * 2 ** self._failures)
            triggered = self.wake.wait(delay)
            self.wake.clear()
            if self._stop.is_set():
                break
            if triggered or not self.snapshot()["paused"]:
                self.sync()
            else:
                self._notify()

    def start(self):
        """Start one daemon worker, with an immediate startup attempt."""
        with self._lock:
            if self._closed:
                raise RuntimeError("cache is closed")
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, name="homework-cache", daemon=True)
            self._thread.start()

    def close(self):
        """Stop the worker, finish an in-flight request, and close SQLite; idempotent."""
        self._stop.set()
        self.wake.set()
        if self._thread:
            self._thread.join()
        with self._flight, self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True
