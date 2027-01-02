import uuid

import pytest

from assistant import agent, db, memory, telemetry
from assistant.gateway import Call


def rows(session):
    with db.connect() as conn:
        return conn.execute("SELECT * FROM turns WHERE session_id = %s ORDER BY id", (session,)).fetchall()


def test_every_turn_is_recorded_without_its_text(database):
    session = uuid.uuid4().hex
    reply = agent.handle_chat(session, session, "show me a toyota")
    [row] = rows(session)
    assert row["id"] == reply.turn_id and row["intent"] == "inventory_query" and row["degraded"]
    assert row["total_ms"] >= row["first_text_ms"] >= 0 and row["model_calls"] == 0
    assert "toyota" not in str(row).lower()


def test_calls_and_dropped_sentences_belong_to_their_own_turn(database, monkeypatch):
    def reply(*_, **__):
        telemetry.on_call(Call("reply", "cpu", "carma", 0, prompt_tokens=900, completion_tokens=20))
        yield "It is a tidy car. "
        yield "It costs 5,555 AED. "
        yield "Come and see it."

    monkeypatch.setattr(agent, "stream_complete", reply)
    first, second = uuid.uuid4().hex, uuid.uuid4().hex
    streams = [agent.stream_chat(session, session, "show me a toyota") for session in (first, second)]
    texts = ["", ""]
    for _ in range(6):
        for index, stream in enumerate(streams):
            texts[index] += next(stream, {}).get("text", "")
    for session, text in zip((first, second), texts, strict=True):
        assert "5,555" not in text and "Come and see it." in text
        [row] = rows(session)
        assert (row["model_calls"], row["prompt_tokens"], row["dropped"]) == (1, 900, ["not in the facts"])


def test_only_the_customer_can_rate_a_reply(client):
    def signed_in():
        return {"Authorization": f"Bearer {client.post('/auth/guest').json()['token']}"}

    mine, theirs = signed_in(), signed_in()
    chat = client.post("/chat", json={"session_id": uuid.uuid4().hex, "message": "show me a toyota"}, headers=mine).json()
    path = f"/turns/{chat['turn_id']}/rating"
    assert client.post(path, json={"helpful": True}, headers=theirs).status_code == 404
    assert client.post(path, json={"helpful": False}, headers=mine).status_code == 204


def test_forgetting_removes_the_turns_too(database):
    session = uuid.uuid4().hex
    agent.handle_chat(session, session, "show me a toyota")
    memory.forget(session)
    assert rows(session) == []


def test_exported_spans_are_nested_and_carry_no_text(database, monkeypatch):
    pytest.importorskip("opentelemetry.exporter.otlp.proto.http")
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from assistant.otel import Exporter

    spans, reader = InMemorySpanExporter(), InMemoryMetricReader()
    exporter = Exporter("test", SimpleSpanProcessor(spans), reader)
    monkeypatch.setattr(telemetry, "exporter", lambda: exporter)

    def reply(*_, **__):
        telemetry.on_call(Call("reply", "cpu", "carma", 0, latency_ms=1200, prompt_tokens=900, completion_tokens=20))
        telemetry.on_call(Call("reply", "gpu", "carma", 0, latency_ms=5, error="gpu: APIConnectionError"))
        yield "A tidy car."

    monkeypatch.setattr(agent, "stream_complete", reply)
    session = uuid.uuid4().hex
    agent.handle_chat(session, session, "show me a toyota, my number is 0501234567")
    good, bad, turn = spans.get_finished_spans()
    assert turn.name == "chat turn" and {good.parent.span_id, bad.parent.span_id} == {turn.context.span_id}
    assert bad.attributes["error.type"] == "APIConnectionError" and not bad.status.is_ok
    assert "0501234567" not in str([span.to_json() for span in (good, bad, turn)])
    names = {m.name for r in reader.get_metrics_data().resource_metrics for s in r.scope_metrics for m in s.metrics}
    assert {"carma.turns", "carma.turn.duration", "gen_ai.client.operation.duration"} <= names


def test_warming_up_reads_each_prompt_once_and_stops_without_a_model(monkeypatch):
    read = []
    monkeypatch.setattr(agent, "read_ahead", lambda system, step: read.append((system, step)))
    agent.warm_up()
    assert len(read) == len(set(read)) == 4

    def unavailable(system, step):
        read.append(step)
        raise agent.LLMError("no model")

    monkeypatch.setattr(agent, "read_ahead", unavailable)
    agent.warm_up()
    assert len(read) == 5


def test_ready_only_while_the_database_answers(client, monkeypatch):
    assert client.get("/ready").status_code == 200

    def no_database():
        raise memory.OperationalError("connection refused")

    monkeypatch.setattr(memory, "connect", no_database)
    assert client.get("/ready").status_code == 503
    assert client.get("/health").status_code == 200


def test_the_matching_cars_arrive_before_the_words(database):
    events = list(agent.stream_chat("cards", "cards", "show me a jeep"))
    assert [event["type"] for event in events[:2]] == ["listings", "token"]
    assert events[0]["listings"] == events[-1]["listings"] != []
    greeting = list(agent.stream_chat("cards", "cards", "hello"))
    assert "listings" not in {event["type"] for event in greeting}
