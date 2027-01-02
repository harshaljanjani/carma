import json
import tomllib

import httpx
import openai
import pytest

from assistant import gateway as gw
from assistant.config import BASE_DIR
from assistant.gateway import Breaker, Cache, Gateway, LLMError, Provider

ASK = [{"role": "user", "content": "hi"}]


def ok(text="hello"):
    message = {"role": "assistant", "content": text}
    return httpx.Response(200, json={
        "id": "1", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
                  "prompt_tokens_details": {"cached_tokens": 8}},
    })


def failing(status):
    return lambda request: httpx.Response(status, json={"error": {"message": "no"}})


def refused(request):
    raise httpx.ConnectError("refused")


def slow(request):
    raise httpx.ReadTimeout("slow")


def sse(*texts, broken=False):
    def body():
        for text in texts:
            choice = {"index": 0, "delta": {"content": text}, "finish_reason": None}
            part = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [choice]}
            yield f"data: {json.dumps(part)}\n\n".encode()
        if broken:
            raise httpx.ReadError("gone")
        yield b"data: [DONE]\n\n"

    return lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())


@pytest.fixture
def build(monkeypatch):
    monkeypatch.setattr(gw.time, "sleep", lambda s: None)

    def make(**handlers):
        calls = []
        gateway = Gateway([Provider(name, "http://x/v1", "m") for name in handlers], {"chat": list(handlers)}, [calls.append])
        for name, handler in handlers.items():
            transport = httpx.MockTransport(handler)
            gateway.clients[name] = openai.OpenAI(
                base_url="http://x/v1", api_key="k", max_retries=0, http_client=httpx.Client(transport=transport)
            )
        return gateway, calls

    return make


def test_usage_is_recorded(build):
    gateway, calls = build(a=lambda r: ok())
    assert gateway.chat(ASK, step="reply").content == "hello"
    assert (calls[0].step, calls[0].prompt_tokens, calls[0].cached_tokens, calls[0].completion_tokens) == ("reply", 10, 8, 2)


@pytest.mark.parametrize("handler", [refused, slow, failing(429), failing(503), failing(401)])
def test_a_failing_provider_falls_back_to_the_next(build, handler):
    gateway, calls = build(a=handler, b=lambda r: ok("from b"))
    reply = gateway.chat(ASK)
    assert reply.content == "from b" and reply.call.provider == "b"
    assert calls[0].provider == "a" and calls[0].error


def test_a_brief_failure_is_retried_on_the_same_provider(build):
    answers = iter([failing(503), lambda r: ok("second try")])
    gateway, calls = build(a=lambda r: next(answers)(r))
    assert gateway.chat(ASK).content == "second try"
    assert [c.attempts for c in calls] == [1, 2]


def test_a_rejected_request_is_not_retried(build):
    gateway, calls = build(a=failing(400))
    with pytest.raises(LLMError, match="400"):
        gateway.chat(ASK)
    assert len(calls) == 1


def test_a_dead_provider_is_skipped_until_the_pause_ends(build):
    gateway, calls = build(a=refused, b=lambda r: ok())
    now = [100.0]
    gateway.breakers["a"] = Breaker(clock=lambda: now[0])
    for _ in range(6):
        gateway.chat(ASK)
    assert sum(c.provider == "a" for c in calls) == gw.BREAKER_FAILURES
    now[0] += gw.BREAKER_OPEN_S + 1
    gateway.chat(ASK)
    assert sum(c.provider == "a" for c in calls) == gw.BREAKER_FAILURES + 1


def test_repeatable_calls_are_cached_and_others_are_not(build):
    gateway, calls = build(a=lambda r: ok())
    gateway.chat(ASK, cache=True, temperature=0)
    assert gateway.chat(ASK, cache=True, temperature=0).call.cache_hit
    assert not gateway.chat(ASK, cache=True, temperature=0.5).call.cache_hit
    assert not gateway.chat(ASK).call.cache_hit


def test_cache_entries_expire():
    now = [0.0]
    cache = Cache(clock=lambda: now[0])
    cache.put("k", "v")
    assert cache.get("k") == "v"
    now[0] = gw.CACHE_TTL_S + 1
    assert cache.get("k") is None


def dying(*lines, error=None):
    def body():
        yield from lines
        if error:
            raise error

    return lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body())


@pytest.mark.parametrize("handler", [
    dying(error=httpx.RemoteProtocolError("peer closed")),
    dying(error=httpx.ReadError("gone")),
    dying(b'data: {"error": {"code": 500, "message": "shutting down", "type": "server_error"}}\n\n'),
    dying(b"data: {broken\n\n"),
    dying(),
    dying(b"data: [DONE]\n\n"),
], ids=["closed", "gone", "error event", "cut line", "nothing", "only the end"])
def test_a_server_dying_before_the_first_word_is_replaced(build, handler):
    gateway, _ = build(a=handler, b=sse("from b"))
    assert "".join(gateway.stream(ASK)) == "from b"


def test_streaming_falls_back_before_the_first_word_only(build):
    gateway, calls = build(a=refused, b=sse("one ", "two"))
    assert "".join(gateway.stream(ASK)) == "one two"
    assert calls[-1].first_token_ms is not None and calls[-1].error is None

    gateway, calls = build(a=sse("one ", broken=True), b=sse("never"))
    received = []
    with pytest.raises(LLMError, match="stream broke"):
        for text in gateway.stream(ASK):
            received.append(text)
    assert received == ["one "] and calls[-1].error


@pytest.mark.parametrize(
    "url",
    ["https://api.openai.com/v1", "https://generativelanguage.googleapis.com/v1beta/openai/", "http://8.8.8.8/v1",
     "http://169.254.169.254/v1", "http://localhost.example.com/v1", "http:///v1"],
)
def test_hosted_models_are_refused(url):
    with pytest.raises(ValueError, match="never calls a hosted model"):
        Provider("x", url, "m")


@pytest.mark.parametrize("url", ["http://localhost:8001/v1", "http://127.0.0.1:1/v1", "http://10.0.0.5/v1", "http://model:8080/v1"])
def test_self_hosted_models_are_accepted(url):
    assert Provider("x", url, "m").base_url == url


def test_the_shipped_configuration_is_self_hosted():
    assert set(Gateway.from_file(only=None).roles["chat"]) == {"gpu", "cpu"}


def test_a_small_model_reads_with_its_own_prompt_and_the_next_one_with_the_usual(build):
    seen = []

    def keep(status):
        def handler(request):
            seen.append(json.loads(request.content)["messages"])
            return ok() if status == 200 else httpx.Response(status, json={"error": {"message": "no"}})

        return handler

    gateway, _ = build(reader=keep(400), big=keep(200))
    gateway.roles["IntentClassification"] = ["reader", "big"]
    gateway.providers["reader"].prompts["IntentClassification"] = "short"
    messages = [{"role": "system", "content": "long"}, *ASK]
    gateway.chat(messages, step="IntentClassification")
    assert [sent[0]["content"] for sent in seen] == ["short", "long"]
    assert [sent[1:] for sent in seen] == [ASK, ASK]


def test_both_model_files_give_the_reader_the_prompts_it_was_trained_on():
    files = [tomllib.loads((BASE_DIR / name).read_text()) for name in ("models.toml", "serving/models.container.toml")]
    assert files[0]["providers"]["reader"]["prompts"] == files[1]["providers"]["reader"]["prompts"]
    assert set(files[0]["providers"]["reader"]["prompts"]) == set(files[0]["roles"]) - {"chat"}


def test_the_example_settings_name_every_server():
    line = (BASE_DIR / ".env.example").read_text().splitlines()[0]
    assert set(line.removeprefix("LLM_PROVIDERS=").split(",")) == set(Gateway.from_file(only=None).providers)
