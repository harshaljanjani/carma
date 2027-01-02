import json
from functools import lru_cache
from typing import List, Type, TypeVar

from pydantic import BaseModel, ValidationError

from . import telemetry
from .gateway import Gateway, LLMError, LLMUnavailable

__all__ = ["LLMError", "LLMUnavailable", "complete", "gateway", "read_ahead", "stream_complete", "structured"]

T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=1)
def gateway():
    shared = Gateway.from_file()
    shared.listeners.append(telemetry.on_call)
    return shared


def _messages(system, messages):
    return [{"role": "system", "content": system}, *messages]


def complete(system: str, messages: List[dict], temperature: float = 0.3, step: str = "reply") -> str:
    reply = gateway().chat(_messages(system, messages), step=step, temperature=temperature, max_tokens=600)
    if not reply.content:
        raise LLMError("the model returned an empty reply")
    return reply.content


def stream_complete(system: str, messages: List[dict], temperature: float = 0.3, step: str = "reply"):
    yield from gateway().stream(_messages(system, messages), step=step, temperature=temperature, max_tokens=600)


def read_ahead(system: str, step: str = "read_ahead"):
    gateway().chat(_messages(system, [{"role": "user", "content": "hello"}]), step=step, max_tokens=1)


def schema_format(schema: Type[BaseModel]) -> dict:
    return {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}}


def structured(schema: Type[T], system: str, user: str, temperature: float = 0.0, max_tokens: int = 200) -> T:
    reply = gateway().chat(
        _messages(system, [{"role": "user", "content": user}]),
        step=schema.__name__, cache=temperature == 0, temperature=temperature, max_tokens=max_tokens,
        response_format=schema_format(schema),
    )
    return parse(schema, reply.content)


def parse(schema: Type[T], content: str) -> T:
    start, end = content.find("{"), content.rfind("}")
    try:
        return schema.model_validate(json.loads(content[start : end + 1]))
    except (ValueError, ValidationError) as exc:
        raise LLMError(f"reply does not match {schema.__name__}: {content[:200]!r}") from exc
