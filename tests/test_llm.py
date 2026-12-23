import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from emerus import netguard
from emerus.assistant.llm import OllamaClient


class FakeOllama(BaseHTTPRequestHandler):
    reply = {"action": "music_play", "query": "jazz"}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/chat":
            assert body["format"]["properties"]["action"]["enum"]
            assert body["stream"] is False
            out = {"message": {"role": "assistant", "content": json.dumps(self.reply)}}
        elif self.path == "/api/show":
            out = {"details": {}}
        else:
            out = {}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def test_ollama_roundtrip_through_netguard():
    netguard.install()
    srv = HTTPServer(("127.0.0.1", 0), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c = OllamaClient(f"http://127.0.0.1:{srv.server_port}", "llama3.2:3b")
        assert c.check()[0]
        intent = c.parse_intent("put on something jazzy")
        assert intent.action == "music_play" and intent.args["query"] == "jazz" and intent.source == "llm"
    finally:
        srv.shutdown()
