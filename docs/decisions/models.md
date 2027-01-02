### Models and how the app reaches them

**Decision (Self-hosted only, 4B on CPU by default, 9B on GPU for development):** The app ships with Qwen3.5-4B
on llama.cpp, which runs on an ordinary computer, next to a 0.8B model trained to read messages
([reader.md](reader.md)). A 9B model on vLLM is used instead when its server is up. Both sit behind a small
gateway built on the OpenAI client, in place of LiteLLM.

### Requirements

| Requirement | Threshold |
|-------------|-----------|
| Nothing can be billed | no hosted model, key, or account anywhere in the shipped app |
| Intents are understood | at least 90% of 91 labelled messages |
| Searches are understood | at least 85% of 40 queries return exactly the right cars |
| A turn feels responsive | the slowest of 8 typical turns finishes within 10 seconds on 4 CPU cores |
| It fits a laptop | under 4 GB of memory |

### CPU model

`experiments/cpu/bench.py` limits llama.cpp to 4 cores and runs the labelled sets, then one 8-turn conversation
twice, first with nothing cached, then again with the prompts already read once.

| Model (4-bit) | Intents | Searches | Median turn, warm | Slowest turn, warm | Memory |
|---------------|---------|----------|-------------------|--------------------|--------|
| Qwen3.5-0.8B | 64/91 | 10/40 | 2.1 s | 25.1 s | 2.1 GB |
| Qwen3.5-2B | 86/91 | 32/40 | 5.7 s | 29.6 s | 2.3 GB |
| Qwen3.5-4B | 88/91 | 36/40 | 8.1 s | 42.7 s | 6.1 GB |

No model passes every requirement. The 4B model is the only one that understands both intents and searches, so
it is the default. It was also too slow and 2 GB over on memory. Memory is now 3.9 GB with the trained reader
included. The slowest turn still takes 29 seconds, so the 10-second limit is not met; what improved is that the
cars are on screen after a second or so. [serving.md](serving.md) has the steps and the numbers. The 40 search
queries are a small set, and 32 against 36 could be chance; on the 72 harder ones used since, the 4B model gets
49 right as it reads them.

1. **The bottleneck:** It is reading, not writing. The slowest turn is the first car search, where the model
   reads five full listings before it replies; nothing cached takes it to 61.6 seconds. The small models lose
   their time differently, by writing until they hit the limit, so structured replies are now capped at 200
   tokens instead of
   500. These timings were taken before that cap.
2. **A live demo:** It is not practical on a free host with this model. Free tiers commonly offer 2 cores; there
   the median warm turn takes 13.6 seconds and the slowest 85.8.

### JSON output

`experiments/structured/bench.py` compares four ways of asking the 9B model for JSON on the same 131 messages.

| How JSON is requested | Valid | Intents | Searches | Searches p95 | Prompt tokens (intent / search) |
|-----------------------|-------|---------|----------|--------------|---------------------------------|
| Described in the prompt only | 131/131 | 89/91 | 34/40 | 2,660 ms | 788 / 842 |
| JSON mode | 131/131 | 89/91 | 34/40 | 2,660 ms | 788 / 842 |
| Constrained by schema | 131/131 | 90/91 | 37/40 | 997 ms | 571 / 470 |
| Constrained, schema also in the prompt | 131/131 | 89/91 | 37/40 | 939 ms | 788 / 842 |

1. **Reasons that did not hold:** Constraints are usually said to prevent broken replies, but this model never
   returned invalid JSON. The three extra correct searches are not strong evidence either, since a gain that
   size can arise by chance (p = 0.25 at best).
2. **Reasons that did:** The app constrains by schema and leaves the schema out of the prompt. That keeps
   prompts shorter, which matters most on a CPU, and the guarantee itself is something the smaller models do
   need.

### Client

`experiments/gateway/bench.py` measures each client against a local server that answers instantly, so the
numbers are the client's own overhead.

| Client | p50 per call | Import time | Memory | Packages | Installed |
|--------|--------------|-------------|--------|----------|-----------|
| LiteLLM | 3.64 ms | 4.8 s | 230 MB | 48 | 122.5 MB |
| OpenAI client | 1.83 ms | 0.6 s | 75 MB | 16 | 15.6 MB |
| httpx alone | 0.84 ms | 0.1 s | 41 MB | 7 | 1.9 MB |

Two milliseconds mean nothing beside a reply that takes seconds, so speed did not decide this. LiteLLM's value
is translating between many hosted providers, and this app will never call one; what remains is a large
dependency with two compromised releases on PyPI in 2026. The version used here was not one of them. Plain httpx
is lighter still, but would mean rewriting the streaming and error handling the OpenAI client already has.

The gateway adds what the app needs on top; a retry for brief failures, a pause after three failures in a row,
fallback to the next server, a cache for repeatable calls, and token counts per step. It never switches server
once a reply has started streaming, since the user would see two answers joined together.

### Limits

Every timing is from one Xeon at 2.2 GHz limited to 4 or 2 cores; a recent laptop core is faster. The labelled
messages were written alongside the original prompts, so they flatter every model equally. GPU serving is for
development and for the experiments in this repository; nothing shipped depends on it.

Raw numbers are in `experiments/results/cpu-4-cores.json`, `cpu-2-cores.json`, `structured.json`, and
`gateway.json`.
