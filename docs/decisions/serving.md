### Serving the model quickly

**Decision (Show the cars first, read with a small model, share instructions between requests):** Waiting is the
weakest part of an assistant that runs on an ordinary computer, so each step of the wait was measured and
shortened where it could be. On a CPU, a small trained model reads the message, the cars that match are sent
before the text is written, and the instructions are read when the app starts. On a GPU, requests share the part
of the prompt they have in common.

### On 4 processor cores

`experiments/serving/cpu.py` holds the same 8-turn conversation twice in a row, as two different customers. The
table gives the median wait until the first words, averaged over two runs, and the most memory used.

| Setup | First conversation | Second conversation | Memory |
|-------|--------------------|---------------------|--------|
| Model started, nothing else | 14.2 s | 6.7 s | 6.2 GB |
| Instructions read at start | 10.4 s | 7.8 s | 6.7 GB |
| The same, prompt cache held to 1 GB (chosen) | 10.5 s | 10.1 s | 3.6 GB |
| The same, prompt cache held to 3 GB | 11.2 s | 7.8 s | 5.3 GB |
| The chosen setup, guessing ahead from earlier text | 10.5 s | 10.1 s | 3.7 GB |

1. **Memory against speed:** A larger cache makes the second conversation faster and needs 2 to 3 GB more. The
   app has to fit on an ordinary laptop next to everything else, so the cache is held to 1 GB.
2. **Guessing ahead:** The server can guess the next words from text it has already seen and check them in one
   go. It made no difference here, because most of the time goes into reading, not writing.
3. **Shorter replies:** The text used to repeat what the cards below it already show. Told not to, the model
   finishes its slowest turn in 24 to 25 seconds instead of 39 to 43. The first words of that turn come later,
   after 23 seconds instead of 18 or 19.
4. **Cards first, and a small reader:** The cars used to appear together with the finished text. They are now
   sent as soon as the search is done, and [a small trained model](reader.md) does the reading before it. Both
   rows ran three times, with all servers sharing the same 4 cores.

   | Setup | Cars appear, median | First words, median | Slowest turn finished | Memory |
   |-------|---------------------|---------------------|-----------------------|--------|
   | Cards first, 4B model alone | 7.3 s | 8.8 s | 35 s | 3.6 GB |
   | Cards first, with the reader (chosen) | 1.3 s | 5.4 s | 29 s | 3.9 GB |

5. **A fast answer that was wrong:** In the first run of that test the 4B model alone had the quicker slowest
   turn. Asked for white SUVs after 2018, it had searched for a make called "any" and told the customer there
   were none; there are six. Such placeholders are now dropped, and both rows were measured again. The first
   table is older and still contains that mistake, so its times do not compare with the second.

### On a GPU

`experiments/serving/gpu.py` replays 238 requests recorded from the app, at random moments and at rising rates,
on one L4. A setup keeps up with a rate if at least 95% of the requests are answered in time, that is within 2.5
seconds until the first words of a reply, or until the whole answer where the app needs all of it.

| Setup | Highest rate in time | Waiting time of the slowest 5%, at 3 a second | Prompt reused |
|-------|----------------------|-----------------------------------------------|---------------|
| As first shipped | 2 a second | 2.6 s | 8% |
| Guessing ahead with a small second model | 3 a second | 1.6 s | 1% |
| Shared instructions (chosen) | 6 a second | 1.7 s | 72% |

1. **Why so little was reused before:** Every request starts with the same instructions, and the server is meant
   to remember them. This model can only continue from saved points, and vLLM saves one every 576 tokens, which
   is longer than most of the app's instructions. Two settings place the points where requests really part ways.
2. **Why not guess ahead as well:** [DFlash](https://arxiv.org/abs/2602.06036) is quicker than sharing at 1 and
   2 requests a second, and about half of its guesses are kept. It has to be loaded next to the main model, and
   this version of vLLM refuses to start with both settings on.
3. **Quality:** All three setups get the same number of labelled messages right, 90 of 91 intents and 28 of 40
   searches. The searches were 37 of 40 in [models.md](models.md), and the model is not worse; those older
   queries expect only the colours and shapes a dealer wrote down, and the search now finds more in the photos.

### What a GPU would cost

Nothing here is rented. This is what it would take if somebody wanted to, at about $0.70 an hour for one L4 (in
December 2026, [Google](https://cloud.google.com/products/compute/pricing/accelerator-optimized?hl=en) lists
$0.707 and [Runpod](https://www.runpod.io/pricing) $0.69). A customer's message takes 1.5 requests on average.

| Traffic | Cost per 1,000 messages |
|---------|-------------------------|
| As full as it can be, about 14,600 messages an hour | $0.05 |
| 1,000 messages a day | $17 |

A rented GPU is cheap only while it is busy. It costs about $516 a month either way, and a used-car dealer's
chat is idle most of the time. That is why the default is the CPU the customer or dealer already owns.

### Limits

- The time limit was 1 second at first. The unchanged server missed it even at 2 requests a second, so it was
  raised to 2.5 seconds after seeing that, and all three setups were then measured against the new limit.
- Each rate was tried once, for 45 seconds, and the rates are steps (1, 2, 3, 4, 6, 8, 12). The real limits lie
  somewhere between the steps.
- The requests come from scripted customers, who are quicker to answer than people are.

Raw numbers are in `experiments/results/serving-*.json`.
