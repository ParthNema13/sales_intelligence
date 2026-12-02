import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.config import get_settings
from app.research.llm import GroqClient, get_llm_client


class _Handler(BaseHTTPRequestHandler):
    seen: dict = {}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        _Handler.seen = {"path": self.path, "auth": self.headers.get("authorization"), "model": body["model"],
                         "system": body["messages"][0]["content"], "user": body["messages"][1]["content"]}
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": '{"ok": true}'}}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


async def test_groq_client_speaks_the_openai_chat_protocol(server):
    out = await GroqClient("key-abc", "groq-test", base_url=server).complete("SYS", "USER")
    assert out == '{"ok": true}'
    assert _Handler.seen == {"path": "/v1/chat/completions", "auth": "Bearer key-abc", "model": "groq-test",
                             "system": "SYS", "user": "USER"}


def test_factory_selects_groq_with_the_groq_endpoint_by_default(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    get_settings.cache_clear()
    try:
        client = get_llm_client()
        assert isinstance(client, GroqClient) and client.url == "https://api.groq.com/openai/v1/chat/completions"
        monkeypatch.setenv("LLM_BASE_URL", "http://localhost:9/")
        get_settings.cache_clear()
        assert get_llm_client().url == "http://localhost:9/v1/chat/completions"
    finally:
        get_settings.cache_clear()


def test_no_client_without_a_complete_configuration(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "m")
    get_settings.cache_clear()
    try:
        assert get_llm_client() is None
    finally:
        get_settings.cache_clear()
