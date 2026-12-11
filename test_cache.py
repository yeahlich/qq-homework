import copy
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from cache import HomeworkCache
from homework import HomeworkError


def item(ident="1", days=0, text="original"):
    return {"id": ident, "title": "Homework", "subject": "Math", "text": text,
            "published_at": (datetime.now(ZoneInfo("Asia/Shanghai")) - timedelta(days=days)).isoformat(),
            "attachments": [], "submission_required": False, "qq_status": 0}


class Client:
    group = "123"

    def __init__(self, directory):
        self.directory = Path(directory)
        self.items = [item()]
        self.complete = True
        self.calls = []
        self.failure = None

    def list(self, page, page_size):
        self.calls.append(("list", page, page_size))
        if self.failure:
            raise self.failure
        return {"items": copy.deepcopy(self.items if page == 1 else []), "has_more": not self.complete}

    def detail(self, ident):
        self.calls.append(("detail", ident))
        return copy.deepcopy(next(row for row in self.items if row["id"] == ident))


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.client = Client(self.directory.name)
        self.cache = HomeworkCache(self.client)
        self.addCleanup(self.cache.close)

    def test_not_ready_and_validation_without_network(self):
        for read in (self.cache.list, lambda: self.cache.detail("1"), lambda: self.cache.by_date("2026-12-11")):
            with self.assertRaisesRegex(HomeworkError, "CACHE_NOT_READY"):
                read()
        with self.assertRaises(ValueError):
            self.cache.list(0)
        with self.assertRaises(ValueError):
            self.cache.detail("../x")
        with self.assertRaises(ValueError):
            self.cache.by_date("2026-2-03")
        self.assertEqual(self.client.calls, [])

    def test_local_reads_restart_permissions_and_group_isolation(self):
        self.cache.sync()
        self.client.failure = AssertionError("reads must not call QQ")
        self.client.calls.clear()
        self.assertEqual(self.cache.list()["items"][0]["text"], "original")
        self.assertEqual(self.cache.detail("1")["subject"], "Math")
        date = self.client.items[0]["published_at"][:10]
        self.assertTrue(self.cache.by_date(date)["complete"])
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.cache.path.stat().st_mode & 0o777, 0o600)
        self.cache.close()
        restarted = HomeworkCache(self.client)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.detail("1")["text"], "original")
        self.assertEqual(self.client.calls, [])
        self.client.group = "456"
        other = HomeworkCache(self.client)
        self.addCleanup(other.close)
        self.assertNotEqual(restarted.path, other.path)
        with self.assertRaisesRegex(HomeworkError, "CACHE_NOT_READY"):
            other.list()

    def test_meaningful_versions_and_recent_calendar_window(self):
        self.client.items += [item("2", days=6), item("3", days=7)]
        self.cache.sync()
        initial = self.cache.detail("1")["changed_at"]
        self.client.items[0]["text"] = "updated"
        self.client.items[1]["text"] = "six days ago updated"
        self.client.items[2]["text"] = "old detail is not refreshed"
        self.client.items.append(item("4", days=30))
        self.client.calls.clear()
        self.cache.sync()
        self.assertEqual(self.cache.detail("1")["previous"]["text"], "original")
        self.assertNotEqual(self.cache.detail("1")["changed_at"], initial)
        self.assertEqual(self.cache.detail("2")["text"], "six days ago updated")
        self.assertEqual(self.cache.detail("3")["text"], "original")
        self.assertEqual(self.cache.detail("4")["text"], "original")
        self.assertNotIn(("detail", "3"), self.client.calls)
        changed = self.cache.snapshot()["changed_at"]
        self.cache.sync()
        self.assertEqual(self.cache.snapshot()["changed_at"], changed)
        self.assertEqual(self.cache.detail("1")["previous"]["text"], "original")
        self.client.items[0]["qq_status"] = 2
        self.cache.sync()
        self.assertEqual(self.cache.detail("1")["previous"]["text"], "updated")

    def test_failed_sync_preserves_entire_previous_data_and_safe_metadata(self):
        self.client.items.append(item("2"))
        self.cache.sync()
        before = self.cache.list()["items"]
        success = self.cache.snapshot()["last_success"]
        self.client.items[0]["text"] = "must roll back"
        original = self.client.detail
        def failing(ident):
            if ident == "2":
                raise HomeworkError("UPSTREAM_UNAVAILABLE: secret-cookie")
            return original(ident)
        with patch.object(self.client, "detail", side_effect=failing):
            self.cache.sync()
        self.assertEqual(self.cache.list()["items"], before)
        status = self.cache.snapshot()
        self.assertEqual(status["last_success"], success)
        self.assertEqual(status["error"], "UPSTREAM_UNAVAILABLE")
        self.assertNotIn("secret-cookie", json.dumps(status))
        self.assertFalse(status["refreshing"])
        self.assertFalse(self.cache.by_date(self.client.items[0]["published_at"][:10])["complete"])

    def test_database_failure_rolls_back_all_staged_updates(self):
        self.cache.sync()
        before = self.cache.detail("1")["text"]
        with self.cache._db:
            self.cache._db.execute("""CREATE TRIGGER fail_new BEFORE INSERT ON homework
                WHEN NEW.id='2' BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
        self.client.items[0]["text"] = "rolled back"
        self.client.items.append(item("2"))
        self.cache.sync()
        self.assertEqual(self.cache.detail("1")["text"], before)
        self.assertEqual(self.cache.snapshot()["error"], "SYNC_FAILED")
        self.assertEqual(len(self.cache.list()["items"]), 1)

    def test_initial_scan_is_bounded_and_fetches_all_400_details(self):
        self.client.items = [item(str(i)) for i in range(1, 401)]
        def paged(page, page_size):
            self.client.calls.append(("list", page, page_size))
            return {"items": self.client.items[(page - 1) * 20:page * 20], "has_more": True}
        with patch.object(self.client, "list", side_effect=paged):
            self.cache.sync()
        self.assertEqual(sum(call[0] == "list" for call in self.client.calls), 20)
        self.assertEqual(sum(call[0] == "detail" for call in self.client.calls), 400)
        self.assertFalse(self.cache.snapshot()["coverage"]["complete"])
        self.assertEqual(self.cache.list(20, 20)["items"][-1]["previous"], None)
        self.assertFalse(self.cache.list(20, 20)["has_more"])
        self.assertEqual(self.cache.snapshot()["coverage"]["oldest_date"], self.client.items[0]["published_at"][:10])

    def test_deletion_only_on_complete_listing_and_preserved_on_disk(self):
        self.client.items.append(item("2", days=30))
        self.cache.sync()
        self.client.items = []
        self.client.complete = False
        self.client.calls.clear()
        self.cache.sync()
        self.assertEqual(len(self.cache.list()["items"]), 2)
        self.assertEqual(len(self.client.calls), 20)
        self.assertFalse(self.cache.snapshot()["coverage"]["complete"])
        self.client.failure = HomeworkError("QQ_ERROR: secret")
        self.cache.sync()
        self.assertEqual(len(self.cache.list()["items"]), 2)
        self.client.failure = None
        self.client.complete = True
        self.cache.sync()
        self.assertEqual([r["id"] for r in self.cache.list()["items"]], ["2"])
        with self.assertRaisesRegex(HomeworkError, "HOMEWORK_NOT_FOUND"):
            self.cache.detail("1")
        with closing(sqlite3.connect(self.cache.path)) as db:
            self.assertEqual(db.execute("SELECT available FROM homework WHERE id='1'").fetchone()[0], 0)
        self.client.items = [item()]
        self.cache.sync()
        self.assertEqual(self.cache.detail("1")["text"], "original")

    def test_date_completeness_empty_fresh_stale_and_bounded(self):
        self.client.items = []
        self.cache.sync()
        self.assertTrue(self.cache.by_date("2026-01-01")["complete"])
        self.cache._meta["last_success"] = (datetime.now(timezone.utc) - timedelta(seconds=1201)).isoformat()
        self.assertTrue(self.cache.snapshot()["stale"])
        self.assertFalse(self.cache.by_date("2026-01-01")["complete"])
        self.client.complete = False
        self.cache.sync()
        self.assertFalse(self.cache.by_date("2026-01-01")["complete"])

    def test_singleflight_read_during_sync_and_callback_isolation(self):
        self.cache.sync()
        entered, release = threading.Event(), threading.Event()
        original = self.client.list
        def blocked(*args):
            entered.set()
            self.assertTrue(release.wait(2))
            return original(*args)
        notified = []
        def callback():
            notified.append(self.cache.snapshot())
            raise RuntimeError("notification failure")
        self.cache.on_sync = callback
        with patch.object(self.client, "list", side_effect=blocked):
            thread = threading.Thread(target=self.cache.sync)
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                self.assertTrue(self.cache.sync()["refreshing"])
                self.assertEqual(self.cache.detail("1")["text"], "original")
                self.cache.wake.set()
            finally:
                release.set()
                thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(notified), 1)
        self.assertIsNone(self.cache.snapshot()["error"])
        self.assertFalse(self.cache.wake.is_set())

    def test_worker_start_pause_notification_retry_and_manual_wake(self):
        self.cache.interval = 0.03
        self.client.failure = HomeworkError("LOGIN_REQUIRED: secret")
        notified, retried, recovered = threading.Event(), threading.Event(), threading.Event()
        count = []
        def callback():
            count.append(self.cache.snapshot())
            notified.set()
            if len(count) >= 2:
                retried.set()
            if self.cache.snapshot()["last_success"]:
                recovered.set()
        self.cache.on_sync = callback
        self.cache.start()
        self.cache.start()
        self.assertTrue(notified.wait(1))
        self.assertTrue(retried.wait(1))
        self.assertEqual(len(self.client.calls), 1)
        self.assertTrue(self.cache.snapshot()["paused"])
        self.client.failure = None
        self.cache.wake.set()
        self.assertTrue(recovered.wait(1))
        self.assertFalse(self.cache.snapshot()["paused"])

    def test_qq_error_pauses_and_manual_sync_bypasses_pause(self):
        self.client.failure = HomeworkError("QQ_ERROR: authorization unknown")
        self.cache.sync()
        self.assertTrue(self.cache.snapshot()["paused"])
        self.client.failure = None
        self.cache.sync()
        self.assertFalse(self.cache.snapshot()["paused"])


if __name__ == "__main__":
    unittest.main()
