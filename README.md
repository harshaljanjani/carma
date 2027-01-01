### Carma

A FastAPI backend and Streamlit client that lets a user explore a used-car inventory through a contextual
conversation, book viewings, qualify leads, and be remembered across sessions. The design is data-driven.

![System Diagram](https://i.ibb.co/cKGPFznf/system-diagram-1.png)

### Quick start

Requires [uv](https://docs.astral.sh/uv/) and Docker. No API key or account is needed: the model runs on your
own machine, which should have 4 CPU cores and 8 GB of free memory. Expect replies in seconds rather than
instantly; the first car search can take a minute. Commands below assume a Linux/WSL shell (bash).

```bash
python3 -m venv .venv
source .venv/bin/activate

uv sync
cp .env.example .env
# start Postgres (accounts, sessions, bookings) and the model server; the first run downloads a 2.7 GB model
docker compose up -d --wait db model
```

The catalog of extracted facts ships ready-made in `enriched_dataset.json`; `uv run python -m assistant.enrich`
rebuilds it with the running model. With an NVIDIA GPU of 24 GB, `serving/gpu.sh` serves a larger model on port
8001, which the app prefers whenever it is up; with neither server running, the app answers from fixed rules and
says so.

**Terminal 1 (Backend):**

```bash
uv run uvicorn main:app --reload --port 8000
```

**Terminal 2 (Client):**

```bash
uv run streamlit run app.py
```

Open the Streamlit URL and chat as a guest, or create an account from the header to be remembered. To prove
cross-session recall, chat while signed in, refresh the page for a fresh session, sign in again, and greet the
assistant; you should see that your name, budget, and preferences persist. Set `CARMA_SECRET` to keep sign-ins
valid across backend restarts.

### Demo

1. **Multi-turn conversation:** The user explores the inventory.
2. **Cross-session recall:** The agent recalls a returning user's preferences and history in a completely new
   session:

![Cross-session recall in a new session](https://i.ibb.co/yBFbFvLT/Screenshot-2026-07-04-141208.png)

### Design choices

1. **Client (Streamlit):** The assessment grades a reactive chat UI and wants screenshots of a seamless
   multi-turn conversation and cross-session recall. Streamlit's `st.session_state` maps directly onto the
   short-term memory model. The client is a thin `httpx` transport with no LLM keys or business logic; swap it
   for a notebook without touching `main.py`.
2. **Model access (OpenAI client to self-hosted servers):** vLLM and llama.cpp speak the same protocol, so one
   small gateway covers both, with timeouts, retries, a circuit breaker, fallback, a cache for repeatable calls,
   and token counts per step. It replaced LiteLLM; see [the model decision](docs/decisions/models.md). A heavier
   agent framework would be over-engineering for a single tool-routing loop over 100 rows.
3. **Retrieval (Hybrid, structured-first (no vector DB)):** With only 100 clean rows, an in-memory pandas filter
   answers instantly; a vector database would be bloat. Reliable structured fields (`year` as exact + range,
   `make`, `model`) drive deterministic filtering; a lexical keyword score (NLTK's stopword list + domain terms)
   over an LLM-normalised English summary handles soft attributes like colour and body type. The LLM extracts a
   typed `FilterQuery`, <ins>never free-form SQL</ins>, so numeric constraints can't silently fail.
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
   retrieval path - safer, cheaper, and jailbreak-resistant.

### A note on the data (why price isn't a filter)

The dataset has no `Price` or `Mileage` column. Across both provided files, a genuine sale price appears in at
most ~1 in 3 listings (most of the rest state none; many quotes are monthly installments), and 17% of
descriptions are in Arabic. So the assistant **captures the user's budget at booking as a qualified lead**
rather than filtering on price it doesn't have, and the one-time enrichment pass doubles as a multilingual
normaliser so English queries can match Arabic listings. Extracted price/mileage are nullable and shown for
display only; the agent never invents them.

### Evaluation

`eval/eval_retrieval.py` runs a labelled set of natural-language queries whose ground truth is computed
deterministically from the data (e.g. "mercedes between 2015 and 2018" = listings where make==mercedes-benz and
2015<=year<=2018), and reports precision, recall, F1, and exact-set-match per query and in aggregate. Building
this harness surfaced concrete number-handling errors (open-ended year ranges collapsing to a single year, km
figures misread as budget, extracted numbers leaking into keywords and destroying recall) that were then fixed;
dev-set macro F1 went from 0.57 to 1.00.

`eval/eval_holdout.py` re-runs the same metric on a disjoint set of queries the logic was never tuned against
(different makes, aliases, year phrasings) to guard against overfitting; it also scores 1.00, confirming the
fixes are general. `eval/eval_intent.py` measures intent-classification accuracy (16/16 on the Gemini path).
`eval/eval_conversational.py` is a broader behavioural harness: 118 assertions across every intent class with
quirky/slang phrasings plus multi-turn booking, cancellation, reference resolution, relative dates, conflicts,
grounding, and confused/browse requests, asserting structural outcomes (intent, real listings/bookings,
actually-recorded leads) rather than exact prose; it scores 99.2% (the lone miss is a documented slang
ambiguity).

Run from the repo root with `.venv` active:

```bash
# deterministic retrieval metrics: precision / recall / F1 / exact-set-match
uv run python eval/eval_retrieval.py
# same metric on a disjoint held-out query set, guarding against overfitting
uv run python eval/eval_holdout.py
# intent-classification accuracy (uses the model server when one is running)
uv run python eval/eval_intent.py
# 118-assertion behavioural harness across every intent class (same)
uv run python eval/eval_conversational.py
```

The scores above describe the original system on `gemini-2.5-pro`, which Google retired on 1 December 2026, and
they flatter it: the expected answers come from the same enriched fields the search filters on, eight of the 37
queries match no car and scored 1.00 for returning nothing, and "after 2020" was counted as including 2020 on
both sides. The scripts now use strict bounds, report empty queries separately, and cover exclusions ("not
black") and alternatives ("bmw or audi"), which the original answered wrongly. On the behavioural harness, the
default CPU model passes 115 of 118 assertions, the larger GPU model 116, and the fixed rules alone 74, against
72 for the original without a model.

1. **Extraction accuracy (`eval/eval_extraction.py`):** The facts shown for each car are scored against what its
   listing says. The original regex extractor invented 15 of the 38 colours it showed, mostly from a black
   interior or the "Black Badge" edition, and once read a Bentley's top speed as its mileage. The local 9B model
   invents nothing on these listings.

   | Field | Rules: shown correctly | Rules: found | Model: shown correctly | Model: found |
   |-------|------------------------|--------------|------------------------|--------------|
   | Colour | 23 of 38 | 23 of 24 | 22 of 22 | 22 of 24 |
   | Mileage | 33 of 38 | 33 of 39 | 39 of 39 | 39 of 39 |
   | Cash price | 6 of 6 | 6 of 14 | 11 of 11 | 11 of 14 |

   The prompt and a minimum price were adjusted after seeing these listings, so expect somewhat worse on new
   ones. The reference answers in `eval/gold/listings.json` were read from the text by a language model and
   still need a person's check.
2. **Multi-turn bookings (`eval/eval_tasks.py`):** 33 scripted customers change their mind, interrupt, cancel,
   and write in Arabic, and are graded only on what ends up in the database. Both models complete all 33, three
   times out of three; see [the bookings decision](docs/decisions/bookings.md).
3. **Search accuracy (`eval/eval_search.py`):** 72 harder queries, with typos, Arabic, and exclusions, are
   graded against the listing text. On the 24 kept aside until the design was final, the default CPU model
   returned exactly the right cars for 18 and the GPU model for 20, up from 14 and 17; see [the search
   decision](docs/decisions/search.md).

The two retrieval evals use the deterministic heuristic extractor by default; set `EVAL_LLM=1` to route filter
extraction through the LLM instead.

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
| POST | `/chat/stream` | Same, streamed as NDJSON token events plus a final event (listings, bookings) |
| GET | `/inventory` | Structured inventory retrieval (`make`, `model`, `year_min/max`, `mileage_max`, `color`, `body_type`, `q`) |
| GET | `/inventory/{id}` | Single listing |
| POST | `/auth/guest`, `/auth/register`, `/auth/login` | Issue a signed token, sent as `Authorization: Bearer` |
| POST | `/leads` | Persist a qualified lead for the signed-in user |
| GET | `/leads.csv` | Export leads (staff key) |
| GET | `/users/me` | Long-term profile rehydration |
| GET | `/health` | Liveness + listing count |

### Out of scope / future work

The prototype favours local files and in-memory state. To productionise: migrate the inventory to a data
warehouse (Postgres to BigQuery/Snowflake) behind the same retrieval contract; promote lexical search to a
managed vector store (pgvector/Chroma) with multilingual embeddings and reranking once the catalog is large;
turn the one-off enrichment into a streaming pipeline that writes confidence-scored `price`/`mileage` columns
(the point at which price could finally become a gated filter); move short-term memory to Redis and long-term
memory to managed Postgres; and serve containerised FastAPI replicas behind a load balancer.

### Layout

```
main.py                FastAPI backend
app.py                 Streamlit client
assistant/
  agent.py             two-stage router + dispatch (orchestration)
  gateway.py           model routing, retries, fallback, caching, and usage
  llm.py               completion + structured output
  enrich.py            LLM extraction that builds enriched_dataset.json
  query.py             rule-based query parsing (negation, alternatives, year bounds)
  retrieval.py         hybrid structured + lexical search
  auth.py              signed tokens + passcodes
  memory.py            users, sessions, and bookings in Postgres
  slots.py, booking.py date resolution + lead export
  privacy.py           phone number masking
  grounding.py         checks each sentence of a reply against the facts
  guardrails.py        out-of-scope decline messages
  db.py, data.py, schemas.py, config.py, text.py
models.toml            which model servers to use, in order
serving/               model download and GPU server
experiments/           benchmarks behind each decision, with raw results
docs/decisions/        what was chosen, against what, and why
```
