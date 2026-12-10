import asyncio
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

import xiaozhi_bridge as bridge


class Tests(unittest.TestCase):
    def test_configuration(self):
        with patch.dict(os.environ, {"MCP_TOKEN": "t" * 32, "XIAOZHI_MCP_ENDPOINT": "wss://example.com/mcp?token=secret"}):
            self.assertEqual(bridge.configuration()[1], "t" * 32)
            for endpoint in ("", "ws://example.com", "wss://user:password@example.com"):
                with patch.dict(os.environ, {"XIAOZHI_MCP_ENDPOINT": endpoint}):
                    with self.assertRaises(ValueError):
                        bridge.configuration()

    def test_websocket_http_roundtrip(self):
        received = []
        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.headers.get("Authorization"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                message = received[-1][1]
                self.send_response(200 if "id" in message else 202)
                self.end_headers()
                if "id" in message:
                    self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {"tools": []}}).encode())
            def log_message(self, *args):
                pass
        original = bridge.post_message
        with HTTPServer(("127.0.0.1", 0), Receiver) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def local_post(message, token):
                return original(message, token, "http://127.0.0.1:" + str(server.server_port) + "/mcp")
            async def exercise():
                async def remote(socket):
                    await socket.send(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
                    await socket.send(json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {}}))
                    result = json.loads(await socket.recv())
                    self.assertEqual(result, {"jsonrpc": "2.0", "id": 7, "result": {"tools": []}})
                async with serve(remote, "127.0.0.1", 0) as ws:
                    port = ws.sockets[0].getsockname()[1]
                    async with connect("ws://127.0.0.1:" + str(port)) as socket:
                        await bridge.relay(socket, "t" * 32)
            try:
                with patch.object(bridge, "post_message", side_effect=local_post):
                    asyncio.run(asyncio.wait_for(exercise(), 5))
                self.assertEqual(len(received), 2)
                self.assertTrue(all(auth == "Bearer " + "t" * 32 for auth, _ in received))
                with self.assertRaises(ValueError):
                    original('[]', "t" * 32)
            finally:
                server.shutdown()
                thread.join(2)


if __name__ == "__main__":
    unittest.main()
