import contextvars
import os
import time
from dataclasses import dataclass, field
from functools import lru_cache

RELEASE = os.getenv("CARMA_RELEASE", "dev")
_turn = contextvars.ContextVar("turn", default=None)
_done = object()


@dataclass
class Turn:
    started: float = field(default_factory=time.perf_counter)
    first_text_ms: int = 0
    calls: list = field(default_factory=list)
    dropped: list = field(default_factory=list)

    def summary(self, intent, degraded):
        answered = [call for call in self.calls if not call.error and not call.cache_hit]
        return {
            "release": RELEASE, "intent": intent, "degraded": degraded, "dropped": self.dropped,
            "first_text_ms": self.first_text_ms, "total_ms": _elapsed(self.started), "model_calls": len(answered),
            "prompt_tokens": sum(call.prompt_tokens for call in answered),
            "cached_tokens": sum(call.cached_tokens for call in answered),
            "written_tokens": sum(call.completion_tokens for call in answered),
        }


def _elapsed(started):
    return round((time.perf_counter() - started) * 1000)


def on_call(call):
    turn = _turn.get()
    if turn:
        turn.calls.append(call)
    exporter().call(call)


def dropped(reason):
    turn = _turn.get()
    if turn:
        turn.dropped.append(reason.split(":")[0])


def finished(intent, degraded):
    turn = _turn.get()
    if turn is None:
        return None
    summary = turn.summary(intent, degraded)
    exporter().turn(summary)
    return summary


def watched(events):
    turn = Turn()
    context = contextvars.copy_context()
    context.run(_turn.set, turn)
    span = context.run(exporter().open_turn)
    try:
        event = context.run(next, events, _done)
        while event is not _done:
            if event["type"] == "token" and not turn.first_text_ms:
                turn.first_text_ms = _elapsed(turn.started)
            yield event
            event = context.run(next, events, _done)
    finally:
        events.close()
        exporter().close_turn(span)


class Silent:
    def open_turn(self):
        return None

    def close_turn(self, span):
        pass

    def call(self, call):
        pass

    def turn(self, summary):
        pass

    def rated(self, helpful):
        pass


@lru_cache(maxsize=1)
def exporter():
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return Silent()
    from .otel import Exporter

    return Exporter(RELEASE)
