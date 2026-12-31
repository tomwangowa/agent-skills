"""A stand-in for the Messages API on this machine, so a real Claude Code session runs without an account or cost.

Every request is kept in `requests`. A request to lay out a note is answered by `layout`, any other with "ok". The reply
reports `layout_tokens`: what haiku really spent on a short note, nearly all of it on thinking (measured 2026-12-31).
"""
import http.server
import json
import threading


def is_layout(request):
    return "personal note as Markdown" in json.dumps(request.get("system", ""))


def note_of(request):
    """The note as sent: Claude Code may put blocks of its own before the prompt."""
    content = request["messages"][-1]["content"]
    return content if isinstance(content, str) else content[-1].get("text", "")


def system_of(request):
    system = request.get("system", "")
    blocks = [system] if isinstance(system, str) else [b.get("text", "") for b in system]
    return next(b for b in blocks if "personal note as Markdown" in b)


class FakeApi:
    def __init__(self):
        self.requests = []
        self.layout_tokens = 3353
        self.layout = lambda request: "\n".join(["# Note", *(f"- {l}" for l in note_of(request).split("\n") if l.strip())])
        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def send(self, body, kind="application/json"):
                self.send_response(200)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def do_HEAD(self):
                self.send(b"")

            def do_GET(self):
                self.send(b"{}")

            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
                if "/messages" not in self.path or "count_tokens" in self.path:
                    return self.send(b'{"input_tokens":10}')
                api.requests.append(request)
                text = api.layout(request) if is_layout(request) else "ok"
                message = {"id": "msg_local", "type": "message", "role": "assistant", "model": request.get("model"), "content": [],
                           "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 1}}
                if not request.get("stream"):
                    message.update(content=[{"type": "text", "text": text}], stop_reason="end_turn")
                    message["usage"]["output_tokens"] = api.layout_tokens if is_layout(request) else 5
                    return self.send(json.dumps(message).encode())
                events = [
                    ("message_start", {"message": message}),
                    ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
                    ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}}),
                    ("content_block_stop", {"index": 0}),
                    ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": api.layout_tokens if is_layout(request) else 5}}),
                    ("message_stop", {}),
                ]
                body = "".join(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n" for name, data in events)
                self.send(body.encode(), "text/event-stream")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def layouts(self):
        return [r for r in self.requests if is_layout(r)]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
