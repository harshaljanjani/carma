import hashlib
import ipaddress
import json
import logging
import random
import threading
import time
import tomllib
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import httpx
import openai

from .config import LLM_PROVIDERS, MODELS_FILE

log = logging.getLogger(__name__)

RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError, openai.InternalServerError)
BROKEN = (openai.APIError, httpx.HTTPError, ValueError)
BREAKER_FAILURES = 3
BREAKER_OPEN_S = 30
CACHE_SIZE = 2048
CACHE_TTL_S = 3600


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    pass


def is_self_hosted(url):
    host = urlsplit(url).hostname or ""
    try:
        address = ipaddress.ip_address(host)
        return address.is_loopback or (address.is_private and not address.is_link_local)
    except ValueError:
        return host == "localhost" or ("." not in host and host != "")


@dataclass
class Provider:
    name: str
    base_url: str
    model: str
    timeout_s: float = 30
    retries: int = 1
    thinking_switch: bool = False
    prompts: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if not is_self_hosted(self.base_url):
            raise ValueError(f"{self.name}: {self.base_url} is not self-hosted; Carma never calls a hosted model")

    def messages(self, step, messages):
        if step not in self.prompts:
            return messages
        return [{"role": "system", "content": self.prompts[step]}, *messages[1:]]


@dataclass
class Call:
    step: str
    provider: str
    model: str
    started_at: float
    latency_ms: float = 0.0
    first_token_ms: Optional[float] = None
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    attempts: int = 1
    cache_hit: bool = False
    error: Optional[str] = None


@dataclass
class Reply:
    content: str
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)
    finish_reason: Optional[str] = None
    call: Optional[Call] = None


class Breaker:
    def __init__(self, clock=time.monotonic):
        self.clock, self.failures, self.open_until = clock, 0, 0.0
        self.lock = threading.Lock()

    def allows(self):
        with self.lock:
            if self.failures < BREAKER_FAILURES:
                return True
            if self.clock() < self.open_until:
                return False
            self.open_until = self.clock() + BREAKER_OPEN_S
            return True

    def record(self, ok):
        with self.lock:
            self.failures = 0 if ok else self.failures + 1
            if self.failures >= BREAKER_FAILURES:
                self.open_until = self.clock() + BREAKER_OPEN_S


class Cache:
    def __init__(self, clock=time.monotonic):
        self.clock, self.items, self.lock = clock, OrderedDict(), threading.Lock()

    def get(self, key):
        with self.lock:
            expires, value = self.items.get(key, (0, None))
            if expires <= self.clock():
                self.items.pop(key, None)
                return None
            self.items.move_to_end(key)
            return value

    def put(self, key, value):
        with self.lock:
            self.items[key] = (self.clock() + CACHE_TTL_S, value)
            self.items.move_to_end(key)
            while len(self.items) > CACHE_SIZE:
                self.items.popitem(last=False)


class Gateway:
    def __init__(self, providers, roles, listeners=()):
        self.providers = {p.name: p for p in providers}
        self.roles = roles
        self.listeners = list(listeners)
        self.breakers = {name: Breaker() for name in self.providers}
        self.cache = Cache()
        self.clients = {}

    @classmethod
    def from_file(cls, path=MODELS_FILE, only=LLM_PROVIDERS):
        config = tomllib.loads(path.read_text())
        providers = [Provider(name=name, **options) for name, options in config["providers"].items()]
        roles = {
            role: [name for name in names if only is None or name in only]
            for role, names in config["roles"].items()
        }
        return cls(providers, roles)

    def _client(self, provider):
        if provider.name not in self.clients:
            self.clients[provider.name] = openai.OpenAI(
                base_url=provider.base_url, api_key="none", max_retries=0,
                timeout=openai.Timeout(provider.timeout_s, connect=2),
            )
        return self.clients[provider.name]

    def _candidates(self, step, role):
        names = self.roles.get(step) or self.roles.get(role)
        if not names:
            raise LLMUnavailable(f"No model is configured for {step}")
        return [self.providers[name] for name in names]

    def _options(self, provider, options, thinking):
        options = dict(options)
        if provider.thinking_switch:
            options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": thinking}}
        return options

    def _finish(self, call, start, usage=None, error=None):
        call.latency_ms = (time.perf_counter() - start) * 1000
        call.error = error
        if usage:
            details = usage.prompt_tokens_details
            call.prompt_tokens = usage.prompt_tokens
            call.completion_tokens = usage.completion_tokens
            call.cached_tokens = (details.cached_tokens if details else 0) or 0
        for listener in self.listeners:
            listener(call)

    def _open(self, step, role, send):
        problems = []
        for provider in self._candidates(step, role):
            breaker = self.breakers[provider.name]
            for attempt in range(1, provider.retries + 2):
                if not breaker.allows():
                    problems.append(f"{provider.name}: paused after repeated failures")
                    break
                call = Call(step, provider.name, provider.model, time.time(), attempts=attempt)
                start = time.perf_counter()
                try:
                    result = send(provider, call, start)
                    breaker.record(True)
                    return result
                except RETRYABLE as exc:
                    breaker.record(False)
                    problem = f"{provider.name}: {type(exc).__name__}"
                    self._finish(call, start, error=problem)
                    problems.append(problem)
                    if isinstance(exc, openai.APIConnectionError) and not isinstance(exc, openai.APITimeoutError):
                        break
                    if attempt <= provider.retries:
                        time.sleep(random.uniform(0.1, 0.5) * 2 ** (attempt - 1))
                except openai.APIStatusError as exc:
                    problem = f"{provider.name}: {exc.status_code} {exc.message[:200]}"
                    self._finish(call, start, error=problem)
                    problems.append(problem)
                    break
                except BROKEN as exc:
                    breaker.record(False)
                    problem = f"{provider.name}: {type(exc).__name__}"
                    self._finish(call, start, error=problem)
                    problems.append(problem)
                    break
        log.warning("no model answered %s: %s", step, "; ".join(problems))
        raise LLMError("; ".join(problems))

    def chat(self, messages, step="chat", role="chat", thinking=False, cache=False, **options):
        key = None
        if cache:
            payload = json.dumps([role, thinking, messages, options], sort_keys=True, default=str)
            key = hashlib.sha256(payload.encode()).hexdigest()
            hit = self.cache.get(key)
            if hit:
                call = Call(step, hit.call.provider, hit.call.model, time.time(), cache_hit=True)
                self._finish(call, time.perf_counter())
                return Reply(hit.content, hit.tool_calls, hit.finish_reason, call)

        def send(provider, call, start):
            response = self._client(provider).chat.completions.create(
                model=provider.model, messages=provider.messages(step, messages), **self._options(provider, options, thinking)
            )
            self._finish(call, start, response.usage)
            choice = response.choices[0]
            tools = [
                {"id": t.id, "name": t.function.name, "arguments": t.function.arguments}
                for t in choice.message.tool_calls or []
            ]
            return Reply(choice.message.content or "", tools, choice.finish_reason, call)

        reply = self._open(step, role, send)
        if key and reply.finish_reason != "length":
            self.cache.put(key, reply)
        return reply

    def stream(self, messages, step="chat", role="chat", thinking=False, **options):
        def send(provider, call, start):
            parts = self._client(provider).chat.completions.create(
                model=provider.model, messages=messages, stream=True, stream_options={"include_usage": True},
                **self._options(provider, options, thinking),
            )
            first = next((part for part in parts if part.choices and part.choices[0].delta.content), None)
            if first is None:
                raise ValueError("the stream ended before its first word")
            call.first_token_ms = (time.perf_counter() - start) * 1000
            return parts, first, call, start

        parts, first, call, start = self._open(step, role, send)
        usage, error = None, "closed early"
        try:
            yield first.choices[0].delta.content
            for part in parts:
                usage = part.usage or usage
                if part.choices and part.choices[0].delta.content:
                    yield part.choices[0].delta.content
            error = None
        except BROKEN as exc:
            error = f"{call.provider}: stream broke: {type(exc).__name__}"
            self.breakers[call.provider].record(False)
            raise LLMError(error) from exc
        finally:
            parts.close()
            self._finish(call, start, usage, error)
