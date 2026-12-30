import re
import time

from opentelemetry import context, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

SECONDS = (0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 12, 20, 30, 60, 120)
TOKENS = (1, 16, 64, 128, 256, 512, 1024, 2048, 4096, 8192, 16384)


class Exporter:
    def __init__(self, release, span_processor=None, metric_reader=None, every_s=15):
        resource = Resource.create({"service.name": "carma", "service.version": release})
        traces = TracerProvider(resource=resource)
        traces.add_span_processor(span_processor or BatchSpanProcessor(OTLPSpanExporter()))
        reader = metric_reader or PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=every_s * 1000)
        seconds = View(instrument_unit="s", instrument_name="*", aggregation=ExplicitBucketHistogramAggregation(SECONDS))
        tokens = View(instrument_unit="{token}", instrument_name="*", aggregation=ExplicitBucketHistogramAggregation(TOKENS))
        meters = MeterProvider(resource=resource, metric_readers=[reader], views=[seconds, tokens])
        self.tracer, meter = traces.get_tracer("carma"), meters.get_meter("carma")
        self.providers = (traces, meters)
        self.call_time = meter.create_histogram("gen_ai.client.operation.duration", "s")
        self.call_tokens = {
            kind: meter.create_histogram(f"gen_ai.client.inference.operation.{kind}_tokens", "{token}")
            for kind in ("input", "output")
        }
        self.first_text = meter.create_histogram("carma.turn.time_to_first_text", "s")
        self.turn_time = meter.create_histogram("carma.turn.duration", "s")
        self.turns = meter.create_counter("carma.turns")
        self.dropped = meter.create_counter("carma.sentences.dropped")
        self.ratings = meter.create_counter("carma.ratings")

    def open_turn(self):
        span = self.tracer.start_span("chat turn")
        context.attach(trace.set_span_in_context(span))
        return span

    def close_turn(self, span):
        span.end()

    def call(self, call):
        if call.cache_hit:
            return
        facts = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": call.provider, "gen_ai.request.model": call.model}
        if call.error:
            facts["error.type"] = re.search(r"\w+$|\b\d{3}\b", call.error)[0]
        self.call_time.record(call.latency_ms / 1000, facts)
        usage = {"input": call.prompt_tokens, "output": call.completion_tokens}
        for kind, count in usage.items():
            if count:
                self.call_tokens[kind].record(count, facts)
        ended = time.time_ns()
        span = self.tracer.start_span(
            f"chat {call.model}", kind=trace.SpanKind.CLIENT, start_time=ended - int(call.latency_ms * 1e6),
            attributes=facts | {
                "carma.step": call.step, "carma.attempt": call.attempts, "gen_ai.usage.input_tokens": call.prompt_tokens,
                "gen_ai.usage.output_tokens": call.completion_tokens,
                "gen_ai.usage.cache_read.input_tokens": call.cached_tokens,
            },
        )
        if call.error:
            span.set_status(trace.StatusCode.ERROR, facts["error.type"])
        span.end(ended)

    def turn(self, summary):
        facts = {"carma.intent": summary["intent"], "carma.degraded": summary["degraded"]}
        self.turns.add(1, facts)
        self.first_text.record(summary["first_text_ms"] / 1000, facts)
        self.turn_time.record(summary["total_ms"] / 1000, facts)
        for reason in summary["dropped"]:
            self.dropped.add(1, {"carma.reason": reason})
        trace.get_current_span().set_attributes(
            facts | {f"carma.{name}": summary[name] for name in ("first_text_ms", "total_ms", "model_calls", "dropped")}
        )

    def rated(self, helpful):
        self.ratings.add(1, {"carma.helpful": helpful})

    def close(self):
        for provider in self.providers:
            provider.shutdown()
