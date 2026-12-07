"""Stand-in model services on 127.0.0.1, so tests never reach a real model."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading


class FakeService:
    """Answers both the Anthropic Messages API (streaming) and OpenAI chat completions."""

    def __init__(self, reply="Transcribed text", *, status=200, stop_reason="end_turn"):
        self.reply = reply
        self.status = status
        self.stop_reason = stop_reason
        self.requests = []
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                service.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": None})
                if self.path.startswith("/v1/models"):
                    data = {"data": [{"id": "vision-a", "object": "model", "type": "model", "created": 0,
                                      "created_at": "2026-01-01T00:00:00Z", "display_name": "A", "owned_by": "x"},
                                     {"id": "vision-b", "object": "model", "type": "model", "created": 0,
                                      "created_at": "2026-01-01T00:00:00Z", "display_name": "B", "owned_by": "x"}],
                            "object": "list", "has_more": False, "first_id": "vision-a", "last_id": "vision-b"}
                    self._json(200, data)
                else:
                    self._json(404, {"error": {"type": "not_found_error", "message": "no"}})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                service.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                if service.status != 200:
                    self._json(service.status, {"type": "error", "error": {"type": "authentication_error", "message": "bad key"}})
                    return
                if self.path.startswith("/v1/messages"):
                    self._anthropic_stream(body)
                elif self.path.endswith("/chat/completions"):
                    self._json(200, {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                                     "choices": [{"index": 0, "finish_reason": "stop",
                                                  "message": {"role": "assistant", "content": service.reply}}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})
                else:
                    self._json(404, {"error": {"message": "no"}})

            def _json(self, status, data):
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _anthropic_stream(self, body):
                def event(name, data):
                    return f"event: {name}\ndata: {json.dumps(data)}\n\n"
                message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                           "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 12, "output_tokens": 0}}
                chunks = [event("message_start", {"type": "message_start", "message": message})]
                if service.stop_reason != "refusal":
                    chunks += [event("content_block_start", {"type": "content_block_start", "index": 0,
                                                             "content_block": {"type": "text", "text": ""}}),
                               event("content_block_delta", {"type": "content_block_delta", "index": 0,
                                                             "delta": {"type": "text_delta", "text": service.reply}}),
                               event("content_block_stop", {"type": "content_block_stop", "index": 0})]
                chunks += [event("message_delta", {"type": "message_delta",
                                                   "delta": {"stop_reason": service.stop_reason, "stop_sequence": None},
                                                   "usage": {"output_tokens": 7}}),
                           event("message_stop", {"type": "message_stop"})]
                raw = "".join(chunks).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class StubSettings:
    """Just enough of config.Settings for llm and pipeline."""

    def __init__(self, **values):
        from copyist.config import DEFAULTS
        self.data = {**DEFAULTS, **values}

    def get(self, key):
        return self.data.get(key)

    def api_key(self):
        return self.data.get("api_key") or ""

    def prompt(self):
        from copyist.config import DEFAULT_PROMPT
        return self.data.get("prompt") or DEFAULT_PROMPT
