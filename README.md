### Carma

A FastAPI backend and Streamlit client that lets a user explore a used-car inventory through a contextual
conversation, book viewings, qualify leads, and be remembered across sessions. The design is data-driven, and
every larger choice was measured against its alternatives before it was made. It runs entirely on your own
machine, with no API key, account, or paid service.

![System Diagram](https://i.ibb.co/cKGPFznf/system-diagram-1.png)

The diagram shows the first version, and a message still takes the same path. Since then, LiteLLM and Gemini
have made way for a small gateway to models on your own machine, SQLite and the in-memory sessions for Postgres,
and every sentence of a reply is checked against the facts before it is sent.

### What was measured

| Question | Answer |
|----------|--------|
| Do bookings end up right? | 36 of 36 scripted customers, three tries each, on the GPU and the CPU model |
| Would a free tool-calling agent do better? | No. It got 27 of 36 right and made 18 bookings nobody wanted |
| Can text hidden in a listing give orders? | 14 of 25 attacks worked before the word filter, none after it |
| Can a smaller model read the messages? | A trained 0.8B model understands as much as the 4B one and is 3.5 to 8 times faster |
| How long does a customer wait without a graphics card? | About 1 second until the cars appear and 5 until the first words; the slowest reply of a chat is complete after 29 on average |
| What can one GPU serve? | 6 requests a second in time instead of 2, after two settings |
| Are dealer decisions lost when a process dies? | None over 120 killed processes |
| Is a broken release noticed? | Yes, after 30 replies, with no failed message among 804 |

Negative results are kept as well: a price model that was accurate and still left out, an output restriction
that made search worse, and a judge that looked perfect on a test and failed on real replies. Each record in
[docs/decisions](docs/decisions) names what was compared, the numbers, and the limits.

### Quick start

Requires Docker. No API key or account is needed: the model runs on your own machine, which should have 4 CPU
cores and 6 GB of free memory. The first run downloads 3.5 GB of models. Commands below assume a Linux/WSL shell
(bash).

```bash
docker compose --profile app up -d --build --wait
```

Open http://localhost:8501 and chat as a guest, or create an account from the header to be remembered. The cars
that match appear within seconds and the written reply follows; on 4 cores it can take up to half a minute. To
prove cross-session recall, chat while signed in, refresh the page for a fresh session, sign in again, and greet
the assistant; you should see that your name, budget, and preferences persist.

```bash
# set your own staff key to open the dealer page on http://localhost:8502, where viewings are confirmed
CARMA_STAFF_KEY=choose-a-key docker compose --profile app up -d --wait
# dashboards on http://localhost:3000
OTEL_EXPORTER_OTLP_ENDPOINT=http://dashboards:4318 docker compose --profile app --profile observe up -d --wait
```

To work on the code, install [uv](https://docs.astral.sh/uv/) and run the two programs outside Docker:

```bash
uv sync
cp .env.example .env
docker compose up -d --wait db model reader
uv run uvicorn main:app --reload --port 8000
# in a second terminal
uv run streamlit run app.py
```

With an NVIDIA GPU of 24 GB, `serving/gpu.sh` serves a larger model on port 8001, which the app prefers whenever
it is up; with neither server running, the app answers from fixed rules and says so. Set `CARMA_SECRET` to keep
sign-ins valid across restarts. For more than one copy of the API, see [the deployment
record](docs/decisions/deployment.md).

### Demo

1. **Multi-turn conversation:** The user explores the inventory. The matching cars appear first and the text
   follows. A viewing is booked only after the customer says yes to the full date, time, and car.
2. **Cross-session recall:** The agent recalls a returning user's preferences and history in a completely new
   session:

![Cross-session recall in a new session](https://i.ibb.co/yBFbFvLT/Screenshot-2026-07-04-141208.png)

### Design choices

1. **Client (Streamlit):** A reactive chat UI is needed, and little else. Streamlit's `st.session_state` maps
   directly onto the short-term memory model. The client is a thin `httpx` transport with no LLM keys or
   business logic; swap it for a notebook without touching `main.py`.
2. **Model access (OpenAI client to self-hosted servers):** vLLM and llama.cpp speak the same protocol, so one
   small gateway covers both, with timeouts, retries, a circuit breaker, fallback, a cache for repeatable calls,
   and token counts per step. On a CPU, a small model trained for this app reads each message and a larger one
   writes the reply; see [the model decision](docs/decisions/models.md), [the reader](docs/decisions/reader.md),
   and [the serving decision](docs/decisions/serving.md).
3. **Retrieval (Hybrid, structured-first (no vector DB)):** With only 100 clean rows, an in-memory pandas filter
   answers instantly; a vector database would be bloat. Reliable structured fields (`year` as exact + range,
   `make`, `model`) drive deterministic filtering; a lexical keyword score (NLTK's stopword list + domain terms)
   over an LLM-normalised English summary handles soft attributes like colour and body type. The LLM extracts a
   typed `FilterQuery`, <ins>never free-form SQL</ins>, so numeric constraints can't silently fail. Fixed rules
   repair what the model misreads; see [the search decision](docs/decisions/search.md). Colours that a listing
   leaves out were read from its photos once, ahead of time; see [the photo decision](docs/decisions/photos.md).
4. **Memory (Postgres for long-term and session state):** Short-term memory keeps an ordered list of the last
   shown `Listing_ID`s, so "the mileage on the first one" resolves to a concrete row rather than fuzzy text; it
   is stored per conversation, so a restart loses nothing. Long-term memory joins users, preferences, liked
   listings, and bookings by the stable `Listing_ID`. The move away from SQLite was decided by measurement; see
   [the store decision](docs/decisions/store.md).
5. **Identity (Signed tokens, guest by default):** A typed name is a label and never proof: every request acts
   as the user in its signed token, and each read or cancellation is scoped to that user in the SQL itself. A
   name given in conversation changes how the assistant addresses someone, not whose bookings it can see.
6. **Bookings (Real dates, uniqueness in the schema):** "Tomorrow at 3pm" resolves to one date and hour in Dubai
   time and is read back in full before anything is written. A unique index allows one viewing per car and slot,
   so two people confirming at the same moment cannot both succeed.
7. **Intent & guardrails (Two-stage, routing decoupled from execution):** A cheap Pydantic-constrained
   classifier labels each message; the backend then dispatches in Python. Out-of-scope requests (non-automotive,
   competitors, other platforms, code, history) return a hardcoded decline immediately, never reaching the
   retrieval path. Two designs where the model picks its own tools were measured and did worse; see [the agent
   decision](docs/decisions/agents.md).
8. **Untrusted text (A word list before the prompt):** Dealers write the listings, so a listing can contain
   orders for the model. Only ordinary car words pass from a listing into a prompt, every sentence of a reply is
   checked against the facts, and only code can write to the database; see [the security
   decision](docs/decisions/security.md).
9. **Recall answers (The car first, then keyword search):** Questions about faults are answered from official US
   recall notices, with their campaign numbers; see [the recall decision](docs/decisions/recalls.md).
10. **Dealer approval (A table, not a workflow engine):** A viewing can wait hours for the dealer, so the wait
    lives in Postgres and not in a running process. It lost no decision over 120 killed processes, and neither
    did LangGraph, so the simpler design stayed; see [the dealer decision](docs/decisions/dealer.md).
11. **Operations (One row per reply, no text):** Alarms, the release check, and the dashboards read how each
    reply went, never what was said; see [the monitoring decision](docs/decisions/monitoring.md).

### A note on the data (why price isn't a filter)

The dataset has no `Price` or `Mileage` column. Across both provided files, a genuine sale price appears in at
most ~1 in 3 listings (most of the rest state none; many quotes are monthly installments), and 17% of
descriptions are in Arabic. So the assistant **captures the user's budget at booking as a qualified lead**
rather than filtering on price it doesn't have, and the one-time enrichment pass doubles as a multilingual
normaliser so English queries can match Arabic listings. Extracted price/mileage are nullable and shown for
display only; the agent never invents them.

### Evaluation

Outcomes are judged by code and the database wherever possible; see [the evaluation
decision](docs/decisions/evaluation.md) for how far the rest can be trusted.

1. **Bookings (`eval/eval_tasks.py`):** 36 scripted customers change their mind, interrupt, cancel, and write in
   Arabic, and are graded only on what ends up in the database. Eight more use very short messages. Both the GPU
   and the CPU setup complete all 44, three times each. See [the bookings decision](docs/decisions/bookings.md).
2. **Simulated customers (`eval/eval_simulated.py`):** A model plays 30 customers who react to what they are
   told. The app got 53 of 60 chats right, and two tool-calling agents 42 and 37. These chats found faults that
   the fixed tests had missed; see [the agent decision](docs/decisions/agents.md).
3. **Search accuracy (`eval/eval_search.py`):** 72 harder queries, with typos, Arabic, and exclusions, are
   graded against the listing text. The GPU model returns exactly the right cars for 54 of them and the CPU
   default for 51. See [the search decision](docs/decisions/search.md).
4. **Extraction accuracy (`eval/eval_extraction.py`):** The facts shown for each car are scored against what its
   listing says. The original regex extractor invented 17 of the 38 colours it showed, mostly from a black
   interior or the "Black Badge" edition, and once read a Bentley's top speed as its mileage. The local 9B model
   invents nothing on these listings.

   | Field | Rules: shown correctly | Rules: found | Model: shown correctly | Model: found |
   |-------|------------------------|--------------|------------------------|--------------|
   | Colour | 21 of 38 | 21 of 22 | 22 of 22 | 22 of 22 |
   | Mileage | 33 of 38 | 33 of 39 | 39 of 39 | 39 of 39 |
   | Cash price | 6 of 6 | 6 of 14 | 11 of 11 | 11 of 14 |

   The prompt and a minimum price were adjusted after seeing these listings, so expect somewhat worse on new
   ones. The reference answers in `eval/gold/listings.json` were read from the text by a language model and
   still need a person's check.
5. **Behaviour (`eval/eval_conversational.py`):** 118 assertions across every intent class with quirky/slang
   phrasings plus multi-turn booking, cancellation, reference resolution, relative dates, conflicts, grounding,
   and confused/browse requests, asserting structural outcomes rather than exact prose. Both setups pass 116.
6. **Every push (`eval/gate.py`):** CI replays recorded model answers through the real code, so a change that
   breaks search, dates, or bookings is caught within seconds without a model. It covers 234 cases.

Run from the repo root; the reference database listens on port 5432:

```bash
# bookings, search, and behaviour, with whichever model server is running
uv run python -m eval.eval_tasks cpu-4b
uv run python -m eval.eval_search cpu-4b tuning,held-out,fresh
uv run python eval/eval_conversational.py
# the check that runs on every push, no model needed
uv run python eval/gate.py
# tests
uv run pytest
```

The first version of this project reported a perfect 1.00 for retrieval (`eval/eval_retrieval.py` and
`eval/eval_holdout.py`, which still run). That score flattered it: the expected answers came from the same
enriched fields the search filters on, eight of the 37 queries matched no car and scored 1.00 for returning
nothing, and "after 2020" was counted as including 2020 on both sides. The sets above replaced it.

### Cost and privacy

1. **Cost (None, by construction):** Nothing in the app can be billed. There is no hosted model, no API key, and
   no account to configure; the gateway refuses to start with a model address outside the local machine or a
   private network, so a paid service cannot be added by mistake. Models are public Apache 2.0 downloads,
   fetched without a login and checked against a fixed hash.
2. **Privacy (Conversations stay local):** Usage reporting is turned off in Streamlit and vLLM, and the
   interface font is served by the app. The one exception is images: logos and listing photos load from
   `dubizzle.com` and `logosandtypes.com`, so those hosts see the visitor's address. Dealer phone numbers are
   masked before any text reaches the model.

### Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/chat` | Full conversational turn (intent to retrieval/booking to grounded reply) |
| POST | `/chat/stream` | Same, streamed as NDJSON token events plus a final event (bookings); matching cars are sent first |
| GET | `/inventory` | Structured inventory retrieval (`make`, `model`, `year_min/max`, `mileage_max`, `color`, `body_type`, `q`) |
| GET | `/inventory/{id}` | Single listing |
| POST | `/auth/guest`, `/auth/register`, `/auth/login` | Issue a signed token, sent as `Authorization: Bearer` |
| POST | `/leads` | Persist a qualified lead for the signed-in user |
| GET | `/leads.csv` | Export leads (staff key) |
| GET | `/users/me` | Long-term profile rehydration |
| DELETE | `/users/me` | Erase the profile, conversations, and bookings |
| POST | `/turns/{id}/rating` | Rate a reply as helpful or not |
| GET, POST | `/staff/viewings`, `/staff/viewings/{id}` | List viewings, confirm or decline one (staff key) |
| GET | `/health`, `/ready` | Liveness + listing count; ready once the database answers |

`assistant/mcp_server.py` offers the search, the recalls, and the free viewing times to other assistants over
MCP, read only.

### Out of scope / future work

1. **Left out on purpose:** Several agents working together, a hosted model, a managed cloud, and voice. Nothing
   measured here called for them.
2. **Known gaps:** There is no filter for a minimum mileage, two separate years are read as a range, the text of
   a reply sometimes names fewer cars than the cards beside it, and the price model stays out of the app until
   there are enough local prices to train it on.
3. **Still needs a person:** The reference answers behind the extraction, search, photo, and recall scores were
   written by a language model. `eval/label.py` opens a page for checking them.
4. **In front of a real dealer:** TLS, rate limits, database backups, and a real inventory feed.

### Layout

```
main.py                FastAPI backend
app.py, dealer.py      Streamlit pages for customers and for the dealer
assistant/mcp_server.py  read-only tools for other assistants
assistant/
  agent.py             two-stage router + dispatch (orchestration)
  gateway.py, llm.py   model routing, retries, fallback, caching, structured output
  query.py, matching.py  rule-based query parsing (negation, alternatives, spellings, Arabic)
  retrieval.py         hybrid structured + lexical search
  recalls.py           recall search for one car
  vetting.py           removes anything but car words from listings
  grounding.py         checks each sentence of a reply against the facts
  memory.py, db.py     users, sessions, and bookings in Postgres
  slots.py, booking.py date resolution + lead export
  telemetry.py, watch.py, otel.py  one row per reply, alarms, traces
pipelines/             listings, recalls, and photos, read once ahead of time
training/              the small reader, its data, training, and scores
models.toml            which model servers to use, in order
serving/               GPU server and dashboards
deploy/                Kubernetes files and the release check
eval/                  scores, the replayed check, and the labelling page
experiments/           benchmarks behind each decision, with raw results
site/                  builds the results page from those results
docs/decisions/        what was chosen, against what, and why
```
