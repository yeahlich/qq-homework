"""Forward Xiaozhi WebSocket MCP messages to the existing stateless HTTP MCP."""
import asyncio
import json
import logging
import os
import urllib.parse
import urllib.request

from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

LIMIT = 4 * 1024 * 1024
log = logging.getLogger("xiaozhi_bridge")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def configuration():
    endpoint = os.environ.get("XIAOZHI_MCP_ENDPOINT", "")
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "wss" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("XIAOZHI_MCP_ENDPOINT must be a wss URL without user information or fragment")
    token = os.environ.get("MCP_TOKEN", "")
    if len(token) < 32 or any(c in token for c in "\r\n"):
        raise ValueError("MCP_TOKEN must contain at least 32 characters and no newlines")
    return endpoint, token


def post_message(message, token, url="http://homework:8000/mcp"):
    if not isinstance(message, str) or len(message.encode()) > LIMIT:
        raise ValueError("Invalid MCP message")
    data = json.loads(message)
    if not isinstance(data, dict) or data.get("jsonrpc") != "2.0":
        raise ValueError("Expected a JSON-RPC object")
    request = urllib.request.Request(url, data=message.encode(), method="POST", headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    })
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=120) as response:
        body = response.read(LIMIT + 1)
        if len(body) > LIMIT:
            raise ValueError("MCP response too large")
        if response.status == 202 or not body:
            return None
        result = json.loads(body)
        if not isinstance(result, dict) or result.get("jsonrpc") != "2.0":
            raise ValueError("Expected a JSON-RPC response")
        return json.dumps(result, ensure_ascii=False)


async def relay(socket, token):
    async for message in socket:
        response = await asyncio.to_thread(post_message, message, token)
        if response is not None:
            await socket.send(response)


async def run(endpoint, token):
    delay = 1
    while True:
        try:
            async with connect(endpoint, max_size=LIMIT, open_timeout=20) as socket:
                log.info("Xiaozhi WebSocket connected; waiting for MCP initialization")
                delay = 1
                await relay(socket, token)
        except (OSError, ValueError, WebSocketException, TimeoutError) as error:
            # Exception text and URLs can contain the endpoint token or Authorization header.
            log.warning("Bridge disconnected (%s); retrying in %ss", type(error).__name__, delay)
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("websockets").setLevel(logging.CRITICAL)
    try:
        endpoint, token = configuration()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    try:
        asyncio.run(run(endpoint, token))
    except KeyboardInterrupt:
        pass
