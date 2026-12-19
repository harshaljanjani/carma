import json
from typing import List, Type, TypeVar

import litellm
from pydantic import BaseModel, ValidationError

from .config import HAS_LLM, LLM_API_BASE, LLM_TIMEOUT_S, MODEL

litellm.drop_params = True

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    pass


def _call(system, messages, **options):
    if not HAS_LLM:
        raise LLMUnavailable("No model is configured; set GEMINI_API_KEY or LLM_API_BASE.")
    try:
        return litellm.completion(
            model=MODEL,
            api_base=LLM_API_BASE,
            timeout=LLM_TIMEOUT_S,
            messages=[{"role": "system", "content": system}, *messages],
            **options,
        )
    except Exception as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from exc


def complete(system: str, messages: List[dict], temperature: float = 0.3) -> str:
    content = _call(system, messages, temperature=temperature).choices[0].message.content
    if not content:
        raise LLMError("the model returned an empty reply")
    return content


def stream_complete(system: str, messages: List[dict], temperature: float = 0.3):
    parts = _call(system, messages, temperature=temperature, stream=True)
    try:
        for part in parts:
            delta = part.choices[0].delta.content
            if delta:
                yield delta
    except Exception as exc:
        raise LLMError(f"stream broke: {type(exc).__name__}: {exc}") from exc


def structured(schema: Type[T], system: str, user: str, temperature: float = 0.0) -> T:
    response = _call(
        system, [{"role": "user", "content": user}], temperature=temperature, response_format=schema
    )
    return _parse(schema, response.choices[0].message.content or "")


def _parse(schema: Type[T], content: str) -> T:
    start, end = content.find("{"), content.rfind("}")
    try:
        return schema.model_validate(json.loads(content[start : end + 1]))
    except (ValueError, ValidationError) as exc:
        raise LLMError(f"reply does not match {schema.__name__}: {content[:200]!r}") from exc
