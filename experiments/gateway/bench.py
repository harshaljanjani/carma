import json
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import distribution, distributions

from packaging.requirements import Requirement

from experiments.manifest import save

PORT = 18081
BASE = f"http://127.0.0.1:{PORT}/v1"
MESSAGES = [{"role": "system", "content": "You are helpful. " * 40}, {"role": "user", "content": "a camry?"}]
CALLS, THREADS = 600, 16


def caller(kind):
    if kind == "litellm":
        import litellm

        return lambda: litellm.completion(
            model="openai/mock", api_base=BASE, api_key="x", messages=MESSAGES, timeout=30
        ).choices[0].message.content
    if kind == "openai":
        import openai

        client = openai.OpenAI(base_url=BASE, api_key="x", timeout=30, max_retries=0)
        return lambda: client.chat.completions.create(model="mock", messages=MESSAGES).choices[0].message.content
    import httpx

    client = httpx.Client(base_url=BASE, timeout=30)
    body = {"model": "mock", "messages": MESSAGES}
    return lambda: client.post("/chat/completions", json=body).json()["choices"][0]["message"]["content"]


def child(kind):
    import resource

    start = time.perf_counter()
    call = caller(kind)
    imported = time.perf_counter() - start
    call()
    latencies = []
    for _ in range(CALLS):
        start = time.perf_counter()
        call()
        latencies.append((time.perf_counter() - start) * 1000)
    start = time.perf_counter()
    with ThreadPoolExecutor(THREADS) as pool:
        list(pool.map(lambda _: call(), range(CALLS * 2)))
    rate = CALLS * 2 / (time.perf_counter() - start)
    cut = statistics.quantiles(latencies, n=100)
    print(json.dumps({
        "client": kind, "import_s": round(imported, 2),
        "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "p50_ms": round(cut[49], 2), "p95_ms": round(cut[94], 2), "calls_per_s_16_threads": round(rate),
    }))


def footprint(name):
    installed = {d.metadata["Name"].lower().replace("_", "-") for d in distributions()}
    seen, queue = set(), [name]
    while queue:
        current = queue.pop().lower().replace("_", "-")
        if current in seen or current not in installed:
            continue
        seen.add(current)
        for line in distribution(current).requires or []:
            requirement = Requirement(line)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                queue.append(requirement.name)
    size = sum(
        f.locate().stat().st_size for n in seen for f in distribution(n).files or [] if f.locate().exists()
    )
    return {"packages": len(seen), "installed_mb": round(size / 1e6, 1)}


if __name__ == "__main__":
    if len(sys.argv) > 1:
        child(sys.argv[1])
        sys.exit()
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "experiments.gateway.mock:app", "--port", str(PORT), "--log-level", "error"]
    )
    time.sleep(3)
    rows = []
    try:
        for kind in ("litellm", "openai", "httpx"):
            out = subprocess.run([sys.executable, "-m", "experiments.gateway.bench", kind], capture_output=True, text=True, check=True)
            rows.append(json.loads(out.stdout.strip().splitlines()[-1]) | footprint(kind))
            print(rows[-1], flush=True)
    finally:
        server.terminate()
    print(save("gateway", {"calls": CALLS, "threads": THREADS}, rows, ["litellm", "openai", "httpx"]))
