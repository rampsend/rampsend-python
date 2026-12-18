import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List

import pytest

KEY = "rs_test_0123456789abcdefSECRET"


class MockServer:
    """A real local HTTP server that answers from a queue and records requests."""

    def __init__(self) -> None:
        self.queue: List[Dict[str, Any]] = []
        self.calls: List[Dict[str, Any]] = []
        server = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _handle(self) -> None:
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n) if n else b""
                server.calls.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                r = server.queue.pop(0) if server.queue else {"status": 200, "body": {}}
                raw = r.get("raw")
                payload = raw if raw is not None else (b"" if r.get("body") is None else json.dumps(r["body"]).encode())
                self.send_response(r["status"])
                self.send_header("content-type", "application/json")
                self.send_header("x-request-id", "req_123")
                for k, v in (r.get("headers") or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/api/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.httpd.shutdown()


@pytest.fixture
def server():
    s = MockServer()
    yield s
    s.close()


@pytest.fixture
def client(server):
    from rampsend import Rampsend

    return Rampsend(KEY, base_url=server.url)
