import os

os.environ["LLM_PROVIDERS"] = "reader,cpu"

import json
import statistics
import subprocess
import sys
import time

from assistant.agent import warm_up
from assistant.config import BASE_DIR
from experiments.cpu.bench import CONTAINER, IMAGE, conversation, memory_gb, start
from experiments.manifest import RESULTS, save

MODEL = "Qwen3.5-4B-Q4_K_M"
VARIANTS = {
    "as before": (False, []),
    "instructions read at start": (True, []),
    "and a 1 GB prompt cache": (True, ["--cache-ram", "1024"]),
    "and guessing from earlier text": (True, ["--cache-ram", "1024", "--spec-type", "ngram-mod"]),
    "cards first": (True, ["--cache-ram", "1024"]),
    "cards first, with the trained reader": (True, ["--cache-ram", "1024"]),
}
READER = f"{CONTAINER}-reader"


def start_reader(cores):
    subprocess.run(
        ["docker", "run", "-d", "--name", READER, "-p", "127.0.0.1:8003:8003", "--cpus", str(cores),
         "-v", f"{BASE_DIR}/data/models:/models:ro", "-v", f"{BASE_DIR}/training/reader.gguf:/adapter/reader.gguf:ro", IMAGE,
         "-m", "/models/Qwen3.5-0.8B-Q8_0.gguf", "--lora", "/adapter/reader.gguf", "--host", "0.0.0.0", "--port", "8003",
         "--ctx-size", "16384", "--parallel", "4", "--threads", str(cores), "--cache-ram", "0", "--jinja"],
        check=True, capture_output=True,
    )
    while subprocess.run(["curl", "-sf", "http://localhost:8003/health"], capture_output=True).returncode:
        time.sleep(1)


def earlier(wanted):
    path = RESULTS / "serving-cpu-4-cores.json"
    return [row for row in json.loads(path.read_text())["results"] if row["variant"] not in wanted] if path.exists() else []


def main(cores, repeats, wanted):
    wanted = wanted or list(VARIANTS)
    rows = earlier(wanted)
    for name in wanted:
        warm, flags = VARIANTS[name]
        for attempt in range(repeats):
            row = {"variant": name, "attempt": attempt, "cores": cores, "ready_s": start(MODEL, cores, *flags)}
            subprocess.run(["docker", "rm", "-f", READER], capture_output=True)
            if name.endswith("reader"):
                start_reader(cores)
            running = [CONTAINER] + [READER] * name.endswith("reader")
            subprocess.run(["docker", "update", "--cpuset-cpus", f"0-{cores - 1}", *running], check=True, capture_output=True)
            if warm:
                warm_up()
            for state in ("first", "second"):
                turns = conversation()
                row[f"{state}_turns"] = turns
                row[f"{state}_median_first_text_s"] = statistics.median(t["first_text_s"] for t in turns)
                row[f"{state}_slowest_first_text_s"] = max(t["first_text_s"] for t in turns)
                row[f"{state}_median_turn_s"] = statistics.median(t["done_s"] for t in turns)
                row[f"{state}_slowest_turn_s"] = max(t["done_s"] for t in turns)
                row[f"{state}_cards_s"] = [t["cards_s"] for t in turns if t["cards_s"]]
            row["peak_memory_gb"] = memory_gb()
            if name.endswith("reader"):
                row["reader_memory_gb"] = memory_gb(READER)
            rows.append(row)
            print({k: v for k, v in row.items() if not k.endswith("turns")}, flush=True)
            save(f"serving-cpu-{cores}-cores", {"image": IMAGE, "model": MODEL, "flags": VARIANTS}, rows, ["openai"])
    subprocess.run(["docker", "rm", "-f", CONTAINER, READER], capture_output=True)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:])
