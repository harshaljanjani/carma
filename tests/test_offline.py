import socket

import pytest

from assistant.gateway import Gateway, is_self_hosted


class OutsideCall(AssertionError):
    pass


@pytest.fixture
def only_local_connections(monkeypatch):
    connect, lookup = socket.socket.connect, socket.getaddrinfo
    tried = []

    def check(host):
        if not is_self_hosted(f"http://{host}"):
            tried.append(host)
            raise OutsideCall(f"tried to reach {host}")

    def guarded_connect(self, address):
        if self.family == socket.AF_INET:
            check(address[0])
        return connect(self, address)

    def guarded_lookup(host, *args, **kwargs):
        check(host)
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_lookup)
    return tried


def test_the_guard_notices_an_outside_call(only_local_connections):
    with pytest.raises(OutsideCall):
        socket.create_connection(("example.com", 443))
    assert only_local_connections == ["example.com"]


def test_a_whole_conversation_stays_on_this_machine(client, monkeypatch, only_local_connections):
    monkeypatch.setattr("assistant.llm.gateway", lambda: Gateway.from_file(only=None))
    monkeypatch.setattr("assistant.gateway.time.sleep", lambda s: None)
    token = client.post("/auth/guest").json()["token"]
    for message in ("hello", "show me a toyota", "book the first one for friday at 2pm", "Layla", "yes"):
        response = client.post(
            "/chat", headers={"Authorization": f"Bearer {token}"},
            json={"session_id": "offline-session", "message": message},
        )
        assert response.status_code == 200
    assert only_local_connections == []
