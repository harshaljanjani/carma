import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

from assistant.agent import CLASSIFY_SYSTEM, FILTER_SYSTEM
from assistant.llm import LLMError, gateway, parse, schema_format
from assistant.schemas import FilterQuery, IntentClassification
from eval.eval_conversational import INTENT_CASES
from eval.eval_holdout import HELDOUT
from eval.eval_intent import CASES as INTENTS
from eval.eval_retrieval import CASES
from experiments.manifest import save

ASK_JSON = "\n<output>Reply with one JSON object and nothing else. It must match this JSON schema:\n{schema}\n</output>"


def run(mode, schema, system, message):
    options = {"temperature": 0, "max_tokens": 400}
    if mode == "constrained":
        options["response_format"] = schema_format(schema)
    elif mode == "constrained, schema shown":
        options["response_format"] = schema_format(schema)
        system += ASK_JSON.format(schema=json.dumps(schema.model_json_schema()))
    elif mode == "json mode":
        options["response_format"] = {"type": "json_object"}
        system += ASK_JSON.format(schema=json.dumps(schema.model_json_schema()))
    else:
        system += ASK_JSON.format(schema=json.dumps(schema.model_json_schema()))
    reply = gateway().chat(
        [{"role": "system", "content": system}, {"role": "user", "content": message}], step=mode, **options
    )
    try:
        return parse(schema, reply.content), reply.call
    except LLMError:
        return None, reply.call


def filters_correct(query, message, gold):
    from assistant.data import all_listings
    from assistant.retrieval import search

    want = {listing.listing_id for listing in all_listings() if gold(listing)}
    return {listing.listing_id for listing in search(query, limit=200)} == want


def measure(mode, workers):
    intents = [(m, e) for _, m, e in INTENT_CASES] + list(INTENTS)
    filters = [(m, g) for _, m, g in [*CASES, *HELDOUT]]
    rows = []
    for task, schema, system, cases in (
        ("intent", IntentClassification, CLASSIFY_SYSTEM, intents),
        ("filters", FilterQuery, FILTER_SYSTEM, filters),
    ):
        start = time.perf_counter()
        with ThreadPoolExecutor(workers) as pool:
            answers = list(pool.map(lambda case, schema=schema, system=system: run(mode, schema, system, case[0]), cases))
        took = time.perf_counter() - start
        right = 0
        for (message, gold), (answer, _) in zip(cases, answers, strict=True):
            if answer is not None:
                right += answer.intent == gold if task == "intent" else filters_correct(answer, message, gold)
        latency = [call.latency_ms for _, call in answers]
        rows.append({
            "task": task, "mode": mode, "cases": len(cases), "valid": sum(a is not None for a, _ in answers),
            "correct": right, "p50_ms": round(statistics.median(latency)),
            "p95_ms": round(statistics.quantiles(latency, n=20)[18]),
            "prompt_tokens": round(statistics.mean(c.prompt_tokens for _, c in answers)),
            "completion_tokens": round(statistics.mean(c.completion_tokens for _, c in answers), 1),
            "workers": workers, "seconds": round(took, 1),
        })
        print(rows[-1], flush=True)
    return rows


if __name__ == "__main__":
    modes = ["free text", "json mode", "constrained", "constrained, schema shown"]
    run("constrained", IntentClassification, CLASSIFY_SYSTEM, "warm up")
    results = [row for mode in modes for row in measure(mode, 1)]
    model = "RedHatAI/Qwen3.5-9B-quantized.w4a16 on vLLM 0.35.0"
    print(save("structured", {"model": model, "temperature": 0}, results, ["openai"]))
