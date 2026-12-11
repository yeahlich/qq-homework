"""Authenticated, single-account QQ homework MCP service."""
from contextlib import asynccontextmanager
import base64
import binascii
import hmac
import os

import anyio
from starlette.requests import Request
from starlette.responses import Response
from web_admin import LoginManager
from notifications import Notifications
from pathlib import Path

from mcp.server import MCPServer
from starlette.responses import JSONResponse

from homework import HomeworkClient, HomeworkError
from cache import HomeworkCache


def create_app():
    os.umask(0o077)
    token = os.environ.get("MCP_TOKEN", "")
    if len(token) < 32:
        raise ValueError("MCP_TOKEN must contain at least 32 characters")
    directory = Path(os.environ.get("QQ_STATE_DIR", "/data"))
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    client = HomeworkClient(directory, os.environ["QQ_GROUP_ID"])
    cache = HomeworkCache(client, int(os.environ.get("SYNC_INTERVAL", "600")))
    server = MCPServer("qq-homework", instructions=(
        "Read-only homework. Preserve teacher wording. QQ submission status does not prove real-world completion. "
        "Dates refer to publication in Asia/Shanghai. Results are local cached records: check sync status and coverage. "
        "Disclose stale data or failed sync. An empty result does not prove no homework was assigned."))

    @server.tool()
    def list_homework(page: int = 1, page_size: int = 10) -> dict:
        """List homework for the configured class, newest first. Follow next_page for older entries."""
        return cache.list(page, page_size)

    @server.tool()
    def get_homework(homework_id: str) -> dict:
        """Read cached teacher wording and attachment URLs. Check sync freshness and change metadata."""
        return cache.detail(homework_id)

    @server.tool()
    def get_homework_by_date(date: str) -> dict:
        """Get homework published on YYYY-MM-DD in China time. Not a deadline query. Check complete."""
        return cache.by_date(date)

    manager = LoginManager(client)
    inner = server.streamable_http_app(json_response=True, stateless_http=True, host="0.0.0.0",
                                       max_request_body_size=64 * 1024)

    webhook_url = os.environ.get("WEBHOOK_URL", "")
    bark_url = os.environ.get("BARK_SERVER_URL", "").rstrip("/")
    bark_key = os.environ.get("BARK_DEVICE_KEY", "")
    if bool(bark_url) != bool(bark_key):
        raise ValueError("BARK_SERVER_URL and BARK_DEVICE_KEY must be configured together")
    if bark_url and webhook_url:
        raise ValueError("Choose Bark or generic WEBHOOK_URL, not both")
    notifier = Notifications(manager, bark_url + "/push" if bark_url else webhook_url,
                             os.environ.get("ADMIN_URL", ""),
                             int(os.environ.get("SYNC_INTERVAL", "600")),
                             os.environ.get("WEBHOOK_TOKEN", "") if not bark_url else "",
                             bark_key=bark_key) if bark_url or webhook_url else None
    def sync_finished():
        status = cache.snapshot()
        error = status.get("error")
        available = "login_required" if error == "LOGIN_REQUIRED" else "unavailable" if error else "ready"
        with manager.lock:
            manager.available = available
            manager.checked_at = status.get("last_attempt")
        if notifier:
            notifier.tick(available)

    cache.on_sync = sync_finished
    manager.on_login = cache.wake.set
    original_lifespan = inner.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app) as state:
            cache.start()
            try:
                yield state
            finally:
                manager.close()
                cache.close()

    inner.router.lifespan_context = lifespan
    admin_password = os.environ.get("ADMIN_PASSWORD", "")
    if admin_password and len(admin_password) < 16:
        raise ValueError("ADMIN_PASSWORD must contain at least 16 characters")
    if notifier and not admin_password:
        raise ValueError("ADMIN_PASSWORD is required when notifications are configured")

    async def admin(scope, receive, send):
        request = Request(scope, receive)
        try:
            scheme, encoded = request.headers.get("authorization", "").split(" ", 1)
            decoded = base64.b64decode(encoded, validate=True).decode()
        except (ValueError, UnicodeError, binascii.Error):
            scheme, decoded = "", ""
        if scheme.lower() != "basic" or not hmac.compare_digest(decoded.encode(), ("admin:" + admin_password).encode()):
            response = Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="Homework admin", charset="UTF-8"'})
        elif request.method == "POST" and request.headers.get("x-admin-action") != "1":
            response = Response(status_code=403)
        elif request.url.path in {"/admin", "/admin/"} and request.method == "GET":
            response = Response(Path(__file__).with_name("admin.html").read_text(), media_type="text/html")
        elif request.url.path == "/admin/status" and request.method == "GET":
            response = JSONResponse({**manager.snapshot(), "sync": cache.snapshot()})
        elif request.url.path == "/admin/sync" and request.method == "POST":
            cache.wake.set()
            response = JSONResponse({"message": "已请求后台同步，请查看同步状态。"}, status_code=202)
        elif request.url.path == "/admin/check" and request.method == "POST":
            response = JSONResponse(await anyio.to_thread.run_sync(manager.check))
        elif request.url.path == "/admin/preview" and request.method == "POST":
            def preview():
                return cache.list(1, 2)
            try:
                response = JSONResponse(await anyio.to_thread.run_sync(preview))
            except (HomeworkError, OSError, ValueError):
                response = JSONResponse({"error": "作业读取失败，请检查连接状态或稍后重试。"}, status_code=502)
        elif request.url.path == "/admin/test-notification" and request.method == "POST":
            if not notifier:
                response = JSONResponse({"error": "尚未配置 Bark 或 Webhook。"}, status_code=400)
            else:
                try:
                    await anyio.to_thread.run_sync(notifier.send_test)
                    response = JSONResponse({"message": "推送服务已确认接收，请检查手机通知；这不代表手机已收到。"})
                except (OSError, ValueError):
                    response = JSONResponse({"error": "测试推送失败，请检查通知地址、Key及服务器网络。"}, status_code=502)
        elif request.url.path == "/admin/login" and request.method == "POST":
            started = manager.start()
            response = JSONResponse(manager.snapshot(), status_code=202 if started else 409)
        elif request.url.path == "/admin/qr" and request.method == "GET":
            with manager.lock:
                image = manager.image
            response = Response(image, media_type="image/png") if image else Response(status_code=404)
        else:
            response = Response(status_code=404)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                                 "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'"})
        await response(scope, receive, send)

    class BearerAuth:
        async def __call__(self, scope, receive, send):
            if scope["type"] != "http":
                return await inner(scope, receive, send)
            if scope["path"] == "/admin" or scope["path"].startswith("/admin/"):
                if not admin_password:
                    return await Response(status_code=404)(scope, receive, send)
                return await admin(scope, receive, send)
            headers = dict(scope["headers"])
            supplied = headers.get(b"authorization", b"")
            if not hmac.compare_digest(supplied, ("Bearer " + token).encode()):
                return await JSONResponse({"error": "unauthorized"}, status_code=401,
                                          headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return await inner(scope, receive, send)

    return BearerAuth()
