"""Isolated transport laboratory. No VK, mail, AI or personal data access."""
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.get("BRIDGE_TOKEN", "")
if len(TOKEN) < 32:
    raise SystemExit("BRIDGE_TOKEN must be configured securely")
TEST_TEXT = "Тест связи. Ответь: связь установлена."
TEST_REPLY = "Связь установлена."
MAX_BODY = 512
TTL = 600
LOCK = threading.Lock()
QUEUE = {}


def purge():
    now = time.monotonic()
    for key in list(QUEUE):
        if now - QUEUE[key]["created"] > TTL:
            del QUEUE[key]


class Handler(BaseHTTPRequestHandler):
    server_version = "RelayLab/1"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *_):
        pass

    def response(self, status, value):
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def authorized(self):
        value = self.headers.get("Authorization", "")
        if not hmac.compare_digest(value.encode(), ("Bearer " + TOKEN).encode()):
            self.response(401, {"error": "unauthorized"})
            return False
        return True

    def body(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise ValueError()
            obj = json.loads(self.rfile.read(size))
            if not isinstance(obj, dict):
                raise ValueError()
            return obj
        except (ValueError, UnicodeError, TimeoutError):
            self.response(400, {"error": "invalid_request"})
            return None

    def do_GET(self):
        if self.path == "/health":
            return self.response(200, {"status": "ok", "mode": "isolated-neutral-test", "vk_connected": False, "email_connected": False})
        if not self.authorized():
            return
        with LOCK:
            purge()
            if self.path == "/api/pending":
                return self.response(200, {"requests": [{"id": k, "text": TEST_TEXT} for k, v in QUEUE.items() if v["reply"] is None]})
            prefix = "/api/messages/"
            if self.path.startswith(prefix):
                record = QUEUE.get(self.path[len(prefix):])
                if record:
                    return self.response(200, {"text": TEST_TEXT, "reply": record["reply"], "state": "done" if record["reply"] else "pending"})
        return self.response(404, {"error": "not_found"})

    def do_POST(self):
        if not self.authorized():
            return
        if self.path != "/api/messages" and not self.path.startswith("/api/replies/"):
            return self.response(404, {"error": "not_found"})
        data = self.body()
        if data is None:
            return
        with LOCK:
            purge()
            if self.path == "/api/messages":
                if data != {"text": TEST_TEXT}:
                    return self.response(400, {"error": "test_phrase_only"})
                if len(QUEUE) >= 16:
                    return self.response(429, {"error": "queue_full"})
                key = uuid.uuid4().hex
                QUEUE[key] = {"created": time.monotonic(), "reply": None}
                return self.response(201, {"id": key, "state": "pending"})
            if data != {"reply": TEST_REPLY}:
                return self.response(400, {"error": "test_reply_only"})
            key = self.path[len("/api/replies/"):]
            if key not in QUEUE:
                return self.response(404, {"error": "not_found"})
            QUEUE[key]["reply"] = TEST_REPLY
            return self.response(200, {"id": key, "state": "done"})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler).serve_forever()
