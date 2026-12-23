import socket

import pytest

from emerus import netguard


def test_blocks_remote_allows_loopback():
    netguard.install()
    with pytest.raises(netguard.NetworkBlocked):
        socket.create_connection(("example.com", 80), timeout=1)
    with pytest.raises(netguard.NetworkBlocked):
        s = socket.socket()
        s.connect(("93.184.216.34", 80))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.create_connection(srv.getsockname(), timeout=1)
    c.close()
    srv.close()


def test_ollama_client_rejects_remote_and_cloud():
    from emerus.assistant.llm import OllamaClient

    with pytest.raises(ValueError):
        OllamaClient("http://example.com:11434", "llama3.2:3b")
    with pytest.raises(ValueError):
        OllamaClient("http://127.0.0.1:11434", "gpt-oss:120b-cloud")
    OllamaClient("http://127.0.0.1:11434", "llama3.2:3b")
