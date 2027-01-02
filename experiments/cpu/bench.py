import os

os.environ["LLM_PROVIDERS"] = "cpu"

import statistics
import subprocess
import sys
import time
import uuid

import httpx

from assistant.agent import stream_chat
from assistant.config import BASE_DIR
from assistant.gateway import Cache
from assistant.llm import gateway
from experiments.manifest import RESULTS, save
from experiments.structured.bench import measure

IMAGE = "ghcr.io/ggml-org/llama.cpp@sha256:7a29ee87450829dc927eca94657029b1a62c951acadc4587c91a786b6e7a2c5a"
CONTAINER = "carma-cpu-bench"
MODE = "constrained"
CONVERSATION = [
    "hello there",
    "show me a toyota or a lexus",
    "what's the mileage on the first one?",
    "do you have any white suvs after 2018?",
    "who won the 2010 world cup?",
    "book the first one for friday at 2pm, my budget is 40k",
    "yes",
    "what have i booked so far?",
]


def start(model, cores, *extra):
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--name", CONTAINER, "-p", "127.0.0.1:8002:8002", "--cpus", str(cores),
         "-v", f"{BASE_DIR}/data/models:/models:ro", IMAGE, "-m", f"/models/{model}.gguf", "--host", "0.0.0.0",
         "--port", "8002", "--ctx-size", "16384", "--parallel", "4", "--threads", str(cores), "--jinja", *extra],
        check=True, capture_output=True,
    )
    began = time.perf_counter()
    while True:
        try:
            if httpx.get("http://localhost:8002/health", timeout=2).status_code == 200:
                return round(time.perf_counter() - began, 1)
        except httpx.HTTPError:
            pass
        if time.perf_counter() - began > 180:
            raise RuntimeError(f"{model} did not start")
        time.sleep(1)


def memory_gb(container=CONTAINER):
    path = "/sys/fs/cgroup/memory.peak"
    peak = subprocess.run(["docker", "exec", container, "cat", path], capture_output=True, text=True, check=True)
    return round(int(peak.stdout) / 1e9, 2)


def conversation():
    from assistant import memory

    gateway().cache = Cache()
    user = f"bench-{uuid.uuid4().hex[:8]}"
    memory.update_user(user, name="Layla")
    session, turns = uuid.uuid4().hex, []
    for message in CONVERSATION:
        began, first, cards = time.perf_counter(), None, None
        for event in stream_chat(session, user, message):
            if event["type"] == "listings":
                cards = round(time.perf_counter() - began, 2)
            if first is None and event["type"] == "token":
                first = time.perf_counter() - began
        turns.append({
            "message": message, "intent": event["intent"], "degraded": event["degraded"],
            "cards_s": cards, "first_text_s": round(first, 2), "done_s": round(time.perf_counter() - began, 2),
        })
    return turns


def main(models, cores):
    rows = []
    for model in models:
        row = {"model": model, "cores": cores, "ready_s": start(model, cores)}
        for state in ("cold", "warm"):
            turns = conversation()
            row[f"{state}_turns"] = turns
            row[f"{state}_median_first_text_s"] = statistics.median(t["first_text_s"] for t in turns)
            row[f"{state}_median_turn_s"] = statistics.median(t["done_s"] for t in turns)
            row[f"{state}_slowest_turn_s"] = max(t["done_s"] for t in turns)
        row["tasks"] = measure(MODE, 1)
        row["peak_memory_gb"] = memory_gb()
        rows.append(row)
        print({k: v for k, v in row.items() if not k.endswith(("turns", "tasks"))}, flush=True)
        save(f"cpu-{cores}-cores", {"image": IMAGE, "mode": MODE, "context": 16384, "slots": 4}, rows, ["openai"])
    subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
    print(RESULTS)


if __name__ == "__main__":
    main(sys.argv[2:], int(sys.argv[1]))
