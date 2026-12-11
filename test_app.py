import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from starlette.testclient import TestClient
from app import create_app
from homework import HomeworkClient, HomeworkError
from cache import HomeworkCache


class Tests(unittest.TestCase):
    def setUp(self):
        background = patch.object(HomeworkCache, 'start')
        background.start()
        self.addCleanup(background.stop)

    def test_normalize(self):
        result = HomeworkClient.normalize({"hw_id": 1, "content": {"c": [
            {"type": "str", "text": "最好背诵"}, {"type": "img", "url": "https://example.com/a.png"}]},
            "need_feedback": 0})
        self.assertEqual(result["text"], "最好背诵")
        self.assertFalse(result["submission_required"])
        self.assertEqual(result["attachments"][0]["type"], "img")

    def test_missing_login_and_validation(self):
        with tempfile.TemporaryDirectory() as root:
            client = HomeworkClient(Path(root), "123")
            with self.assertRaises(HomeworkError): client.list()
            with self.assertRaises(ValueError): client.detail("../a")
            with self.assertRaises(ValueError): client.list(0)
            with self.assertRaises(ValueError): client.by_date("2026-2-03")

    def test_empty_upstream_page(self):
        client = HomeworkClient(Path("/unused"), "123")
        with patch.object(client, "request", return_value={"homework": None, "end_flag": 1}):
            self.assertEqual(client.list()["items"], [])
            self.assertFalse(client.list()["has_more"])

    def test_date_search_complete_and_limit(self):
        client = HomeworkClient(Path("/unused"), "123")
        item = {"id": "1", "published_at": "2026-12-09T15:00:00+08:00"}
        with patch.object(client, "list", return_value={"items": [item], "has_more": False}), patch.object(client, "detail", return_value=item):
            self.assertEqual(client.by_date("2026-12-09")["items"], [item])
            self.assertTrue(client.by_date("2026-12-08")["complete"])
        with patch.object(client, "list", return_value={"items": [], "has_more": True}):
            self.assertFalse(client.by_date("2026-12-09")["complete"])

    def test_admin_auth_and_csrf(self):
        import base64
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            "MCP_TOKEN": "t" * 32, "ADMIN_PASSWORD": "p" * 20, "QQ_GROUP_ID": "123", "QQ_STATE_DIR": root}):
            with TestClient(create_app()) as c:
                self.assertEqual(c.get("/admin").status_code, 401)
                self.assertEqual(c.get("/admin/status", headers={"Authorization": "Bearer " + "t" * 32}).status_code, 401)
                auth = {"Authorization": "Basic " + base64.b64encode(b"admin:" + b"p" * 20).decode()}
                r = c.get("/admin", headers=auth)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers["cache-control"], "no-store")
                self.assertEqual(c.post("/admin/login", headers=auth).status_code, 403)
                self.assertEqual(c.get("/admin/qr", headers=auth).status_code, 404)
                with patch("web_admin.LoginManager.start", return_value=True):
                    self.assertEqual(c.post("/admin/login", headers={**auth, "X-Admin-Action": "1"}).status_code, 202)

    def test_admin_preview_and_notification(self):
        import base64
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            'MCP_TOKEN': 't' * 32, 'ADMIN_PASSWORD': 'p' * 20, 'QQ_GROUP_ID': '123', 'QQ_STATE_DIR': root}):
            with TestClient(create_app()) as c:
                auth = {'Authorization': 'Basic ' + base64.b64encode(b'admin:' + b'p' * 20).decode(), 'X-Admin-Action': '1'}
                self.assertEqual(c.post('/admin/preview').status_code, 401)
                self.assertEqual(c.post('/admin/test-notification').status_code, 401)
                self.assertEqual(c.post('/admin/sync').status_code, 401)
                self.assertEqual(c.post('/admin/sync', headers={'Authorization': auth['Authorization']}).status_code, 403)
                self.assertEqual(c.post('/admin/sync', headers=auth).status_code, 202)
                with patch.object(HomeworkCache, 'list', return_value={'items': [{'id': '1', 'text': '<script>text</script>'}]}):
                    r = c.post('/admin/preview', headers=auth)
                    self.assertEqual(r.status_code, 200)
                    self.assertEqual(r.json()['items'][0]['text'], '<script>text</script>')
                self.assertEqual(c.post('/admin/test-notification', headers=auth).status_code, 400)
                self.assertEqual(c.post('/admin/preview', headers=auth).status_code, 502)

    def test_notifications_reuse_sync_status_without_qq_check(self):
        from web_admin import LoginManager
        from notifications import Notifications
        with tempfile.TemporaryDirectory() as root:
            manager = LoginManager(HomeworkClient(Path(root), '123'))
            notify = Notifications(manager, 'https://example.com/hook', 'https://example.com/admin')
            with patch.object(manager, 'check', side_effect=AssertionError('must not query QQ')), patch.object(notify, 'deliver') as deliver:
                notify.tick('login_required')
                self.assertEqual(deliver.call_args.args[0]['status'], 'login_required')

    def test_test_notification_preserves_state(self):
        from web_admin import LoginManager
        from notifications import Notifications
        import copy
        with tempfile.TemporaryDirectory() as root:
            notify = Notifications(LoginManager(HomeworkClient(Path(root), '123')), 'https://example.com/hook', 'https://example.com/admin')
            original = copy.deepcopy(notify.state)
            with patch.object(notify, 'deliver') as deliver:
                notify.send_test()
                self.assertEqual(deliver.call_args.args[0]['event'], 'notification.test')
            self.assertEqual(notify.state, original)
            self.assertFalse(notify.path.exists())

    def test_login_single_flight_and_expiry(self):
        from web_admin import LoginManager
        import threading
        with tempfile.TemporaryDirectory() as root:
            manager = LoginManager(HomeworkClient(Path(root), "123"))
            entered, release = threading.Event(), threading.Event()
            def block():
                entered.set()
                release.wait(2)
            with patch.object(manager, "run", side_effect=block):
                self.assertTrue(manager.start())
                self.assertTrue(entered.wait(1))
                self.assertFalse(manager.start())
                release.set()
                manager.thread.join(2)
            def prepare(path):
                (path / "login-qr.png").write_bytes(b"test-image")
            with patch("web_admin.start_login", side_effect=prepare), patch("web_admin.poll_login", return_value={"code": "65"}):
                manager.run()
            self.assertEqual(manager.snapshot()["state"], "expired")
            self.assertIsNone(manager.image)

    def test_login_candidate_promotion(self):
        from web_admin import LoginManager
        import http.cookiejar
        from qq_http import Session
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            def seed(path, value):
                s = Session(path)
                s.jar.set_cookie(http.cookiejar.Cookie(0, "test", value, None, False, "qun.qq.com", False, False,
                    "/", True, True, None, True, None, None, {}, False))
                s.save()
            seed(directory, "old")
            manager = LoginManager(HomeworkClient(directory, "123"))
            def prepare(path):
                (path / "login-qr.png").write_bytes(b"test-image")
                seed(path, "new")
            with patch("web_admin.start_login", side_effect=prepare), patch("web_admin.poll_login", return_value={"code": "0"}):
                with patch.object(HomeworkClient, "list", side_effect=HomeworkError("QQ_ERROR: wrong group")):
                    manager.run()
                self.assertEqual(manager.snapshot()["state"], "failed")
                self.assertEqual(Session(directory).cookie("test"), "old")
                with patch.object(HomeworkClient, "list", return_value={"items": []}):
                    manager.run()
                self.assertEqual(manager.snapshot()["state"], "success")
                self.assertEqual(Session(directory).cookie("test"), "new")
                self.assertFalse(list(directory.glob("login-*")))
                self.assertIsNone(manager.image)

    def test_login_failure_diagnostics_hide_secrets(self):
        from web_admin import LoginManager
        import json
        import urllib.error
        with tempfile.TemporaryDirectory() as root:
            manager = LoginManager(HomeworkClient(Path(root), '123'))
            secret = 'https://qq.com/?ticket=secret-ticket'
            error = urllib.error.HTTPError(secret, 403, secret, {}, None)
            with patch('web_admin.start_login', side_effect=error), self.assertLogs('web_admin') as logs:
                manager.run()
            self.assertEqual(manager.snapshot()['error'], {'stage': 'qr_request', 'code': 'HTTP_403'})
            self.assertNotIn('secret-ticket', json.dumps(manager.snapshot()) + str(logs.output))
            def prepare(path): (path / 'login-qr.png').write_bytes(b'image')
            with patch('web_admin.start_login', side_effect=prepare), patch('web_admin.poll_login', return_value={'code': '12'}):
                manager.run()
            self.assertEqual(manager.snapshot()['error']['code'], 'QQ_AUTH_12')

    def test_webhook_delivery_retry_and_restart(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from notifications import Notifications
        from web_admin import LoginManager
        received = []
        codes = [503, 204, 204]
        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((json.loads(self.rfile.read(int(self.headers['Content-Length']))), self.headers.get('Authorization')))
                self.send_response(codes.pop(0))
                self.end_headers()
            def log_message(self, *args): pass
        with HTTPServer(('127.0.0.1', 0), Receiver) as server, tempfile.TemporaryDirectory() as root:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                manager = LoginManager(HomeworkClient(Path(root), '123'))
                url = 'http://127.0.0.1:' + str(server.server_port)
                notify = Notifications(manager, url, 'https://example.com/admin', token='test-token')
                with patch.object(manager, 'check', return_value={'available': 'login_required'}):
                    with self.assertRaises(OSError): notify.tick()
                    notify = Notifications(manager, url, 'https://example.com/admin', token='test-token')
                    notify.tick()
                    notify.tick()
                self.assertEqual(len(received), 2)
                self.assertEqual(received[0][0]['id'], received[1][0]['id'])
                self.assertEqual(received[1][1], 'Bearer test-token')
                with patch.object(manager, 'check', return_value={'available': 'unavailable'}): notify.tick()
                with patch.object(manager, 'check', return_value={'available': 'ready'}): notify.tick()
                self.assertEqual(received[-1][0]['event'], 'login.restored')
                self.assertNotIn('cookie', json.dumps(received))
                self.assertEqual(len(received), 3)
            finally:
                server.shutdown()
                thread.join(2)

    def test_bark_payload_and_business_error(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from notifications import Notifications
        from web_admin import LoginManager
        received = []
        codes = [400, 200, 200]
        class BarkReceiver(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'code': codes.pop(0)}).encode())
            def log_message(self, *args): pass
        with HTTPServer(('127.0.0.1', 0), BarkReceiver) as server, tempfile.TemporaryDirectory() as root:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                manager = LoginManager(HomeworkClient(Path(root), '123'))
                notify = Notifications(manager, 'http://127.0.0.1:' + str(server.server_port) + '/push',
                                       'https://example.com/admin', bark_key='test-device-key')
                with patch.object(manager, 'check', return_value={'available': 'login_required'}):
                    with self.assertRaises(OSError): notify.tick()
                    self.assertIsNotNone(notify.state['pending'])
                    notify.tick()
                    notify.tick()
                with patch.object(manager, 'check', return_value={'available': 'ready'}): notify.tick()
                self.assertEqual(len(received), 3)
                path, payload = received[1]
                self.assertEqual(path, '/push')
                self.assertEqual(payload, {'device_key': 'test-device-key', 'title': 'QQ 作业需要重新登录',
                    'body': 'QQ 作业服务需要重新登录，请打开管理页扫码。',
                    'url': 'https://example.com/admin', 'group': 'QQ 作业'})
                self.assertEqual(received[-1][1]['title'], 'QQ 作业已恢复')
                self.assertNotIn('test-device-key', (Path(root) / 'notifications.json').read_text())
            finally:
                server.shutdown()
                thread.join(2)

    def test_webhook_initial_ready_is_silent(self):
        from notifications import Notifications
        from web_admin import LoginManager
        with tempfile.TemporaryDirectory() as root:
            manager = LoginManager(HomeworkClient(Path(root), '123'))
            notify = Notifications(manager, 'https://example.com/hook', 'https://example.com/admin')
            with patch.object(manager, 'check', return_value={'available': 'ready'}), patch.object(notify.opener, 'open') as send:
                notify.tick()
                send.assert_not_called()
            with self.assertRaises(ValueError):
                Notifications(manager, 'file:///tmp/a', 'https://example.com/admin')

    def test_mcp_reads_persisted_cache_without_qq(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            'MCP_TOKEN': 't' * 32, 'QQ_GROUP_ID': '123', 'QQ_STATE_DIR': root}):
            upstream = HomeworkClient(Path(root), '123')
            cache = HomeworkCache(upstream)
            item = {'id': '1', 'title': '作业', 'text': '老师原文', 'published_at': '2026-12-11T15:00:00+08:00', 'attachments': []}
            with patch.object(upstream, 'list', return_value={'items': [item], 'has_more': False}), patch.object(upstream, 'detail', return_value=item):
                cache.sync()
            cache.close()
            with patch.object(HomeworkClient, 'request', side_effect=AssertionError('MCP must not contact QQ')):
                with TestClient(create_app()) as client:
                    headers = {'Authorization': 'Bearer ' + 't' * 32, 'Accept': 'application/json, text/event-stream'}
                    for name, args in [('list_homework', {}), ('get_homework', {'homework_id': '1'}), ('get_homework_by_date', {'date': '2026-12-11'})]:
                        response = client.post('/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
                        self.assertEqual(response.status_code, 200)
                        self.assertFalse(response.json()['result'].get('isError', False))
                        self.assertIn('老师原文', response.text)
                        self.assertIn('last_success', response.text)

    def test_http_mcp_auth_and_tool_call(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {
            "MCP_TOKEN": "t" * 32, "QQ_GROUP_ID": "123", "QQ_STATE_DIR": root}):
            with TestClient(create_app()) as client:
                self.assertEqual(client.post("/mcp").status_code, 401)
                headers = {"Authorization": "Bearer " + "t" * 32,
                           "Accept": "application/json, text/event-stream"}
                def call(method, params):
                    response = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                    self.assertEqual(response.status_code, 200, response.text)
                    return response.json()
                init = call("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
                self.assertIn("serverInfo", init["result"])
                tools = call("tools/list", {})["result"]["tools"]
                self.assertEqual(len(tools), 3)
                with patch.object(HomeworkCache, "list", return_value={"items": [{"id": "1", "text": "原文"}]}):
                    result = call("tools/call", {"name": "list_homework", "arguments": {}})
                    self.assertNotIn("error", result)
                    self.assertFalse(result["result"].get("isError", False))
                result = call("tools/call", {"name": "list_homework", "arguments": {}})
                self.assertTrue(result["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
