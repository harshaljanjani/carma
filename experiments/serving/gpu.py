import os

os.environ["LLM_PROVIDERS"] = "gpu"

import asyncio
import json
import random
import sys
import time

import httpx
import openai

from experiments.manifest import save
from experiments.serving.record import WORKLOAD
from experiments.structured.bench import measure

URL = "http://localhost:8001"
RATES = (1, 2, 3, 4, 6, 8, 12, 16)
SECONDS = 45
TARGET_S = 2.5
ENOUGH = 0.95


def counters():
    names = ("prefix_cache_queries_total", "prefix_cache_hits_total", "spec_decode_num_draft_tokens_total",
             "spec_decode_num_accepted_tokens_total")
    found = dict.fromkeys(names, 0.0)
    for line in httpx.get(f"{URL}/metrics").text.splitlines():
        for name in names:
            if line.startswith(f"vllm:{name}{{"):
                found[name] += float(line.rsplit(" ", 1)[1])
    return found


async def ask(client, row):
    began, first, written = time.perf_counter(), None, 0
    options = dict(row["options"])
    if not row["streams"]:
        reply = await client.chat.completions.create(model="carma", messages=row["messages"], **options)
        return {"waited": time.perf_counter() - began, "written": reply.usage.completion_tokens}
    parts = await client.chat.completions.create(
        model="carma", messages=row["messages"], stream=True, stream_options={"include_usage": True}, **options
    )
    async for part in parts:
        if first is None and part.choices and part.choices[0].delta.content:
            first = time.perf_counter() - began
        if part.usage:
            written = part.usage.completion_tokens
    total = time.perf_counter() - began
    first = first or total
    return {"waited": first, "written": written, "per_token": (total - first) / max(written - 1, 1)}


def p95(values):
    ranked = sorted(values)
    return round(ranked[int(0.95 * (len(ranked) - 1))], 3) if ranked else None


async def at_rate(rows, rate, seed):
    rng, client, tasks = random.Random(seed), openai.AsyncOpenAI(base_url=f"{URL}/v1", api_key="none", timeout=120), []
    before, began = counters(), time.perf_counter()
    while time.perf_counter() - began < SECONDS:
        tasks.append(asyncio.create_task(ask(client, rng.choice(rows))))
        await asyncio.sleep(rng.expovariate(rate))
    done = await asyncio.gather(*tasks)
    took, after = time.perf_counter() - began, counters()
    change = {name: after[name] - before[name] for name in after}
    in_time = sum(d["waited"] <= TARGET_S for d in done) / len(done)
    drafted = change["spec_decode_num_draft_tokens_total"]
    return {
        "rate": rate, "requests": len(done), "in_time": round(in_time, 3), "p95_wait_s": p95([d["waited"] for d in done]),
        "p95_per_token_ms": round(1000 * p95([d["per_token"] for d in done if "per_token" in d]), 1),
        "written_per_s": round(sum(d["written"] for d in done) / took, 1),
        "prompt_reused": round(change["prefix_cache_hits_total"] / change["prefix_cache_queries_total"], 3),
        "guesses_kept": round(change["spec_decode_num_accepted_tokens_total"] / drafted, 3) if drafted else None,
    }


def main(name, setup):
    rows = [json.loads(line) for line in WORKLOAD.read_text().splitlines()]
    asyncio.run(at_rate(rows, 2, 0))
    loads = []
    for rate in RATES:
        loads.append(asyncio.run(at_rate(rows, rate, rate)))
        print(name, loads[-1], flush=True)
        if loads[-1]["in_time"] < 0.5:
            break
    within = [load["rate"] for load in loads if load["in_time"] >= ENOUGH]
    tasks = measure("constrained", 8)
    print(name, "highest rate in time:", max(within, default=0), tasks)
    config = {"setup": setup, "target_s": TARGET_S, "share_in_time": ENOUGH, "seconds_per_rate": SECONDS}
    save(f"serving-{name}", config, {"highest_rate": max(within, default=0), "loads": loads, "tasks": tasks}, ["openai"], [WORKLOAD])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
