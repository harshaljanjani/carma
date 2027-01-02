### Knowing when it goes wrong

**Decision (One row per reply in Postgres, OpenTelemetry on request):** Every reply leaves a row with what was
asked for, how long it took, how many tokens it used, which sentences the fact check dropped, and whether fixed
rules had to answer. The row never holds what the customer wrote. The alarm, the release check, and the list of
replies rated unhelpful all read that one table, so they work with nothing else installed. Setting
`OTEL_EXPORTER_OTLP_ENDPOINT` also sends traces and metrics to any OpenTelemetry backend.

| Need | Chosen | Why not the alternative |
|------|--------|-------------------------|
| Alarms and release checks | SQL over the `turns` table | a metrics server would have to be running for them to work at all |
| Traces and graphs | Grafana's all-in-one image, behind a Compose profile | Langfuse needs several services of its own for the same views |
| Names of fields | the OpenTelemetry names for model calls | they are still marked "Development", so they live in one file, `assistant/otel.py` |

### What counts as trouble

| Signal | Alarm |
|--------|-------|
| Replies from fixed rules | clearly above 5% |
| Replies with a dropped sentence, or rated unhelpful | clearly above 10% |
| Time until a reply starts | 1 in 20 takes over 8 seconds |
| What customers ask for | the mix of intents moves by more than 0.25 (population stability index) |

"Clearly" means the lower end of a 90% interval is above the limit, and nothing is said about fewer than 30
replies. Simulated ordinary traffic sets off at most 4 alarms in 200 checks, and each kind of trouble is noticed
in at least 49 of 50 (`tests/test_watch.py`).

### Exercise, the model server stops

This was a planned test on one machine, not a real incident. Three scripted customers were chatting with the CPU
model when its server was stopped, and it was started again about two minutes later.

| Time | What happened |
|------|---------------|
| 22:05:24 | the model server is stopped |
| 22:05:41 | the first check raises the alarm; 871 of 1,596 replies came from fixed rules |
| 22:07:32 | **the alarm goes quiet while the model is still down** |
| 22:07:33 | the model server is started |
| 22:09 | the first full minute without a reply from rules |

1. **Customers:** They kept getting answers. Of 14,228 replies, one failed. The count is this high because
   replies from rules are nearly instant and the scripted customers did not pause.
2. **The alarm:** It learned the outage as normal. It compared each minute with everything before it, so after
   two minutes the outage itself had raised the limit from 5% to 53%. The limit can now never exceed twice the
   allowed rate.
3. **The one failed reply:** It was a bug. The server stopped during a reply, before its first word, and the
   customer got an empty message. The log of that moment was not kept, so the exact cause is an inference; tests
   that cut a stream in six ways found four that the app did not handle, including an error sent inside the
   stream. All six now move on to the next model or to the rules.

### When the alarm goes off

1. **Replies from fixed rules:** check the model server with `docker compose ps model` and `docker compose logs
   model`, then start it with `docker compose up -d --wait model`. The app notices by itself within 30 seconds.
2. **Dropped sentences:** look at the reasons on the dashboard. A new model or prompt is the usual cause, so go
   back to the previous release.
3. **Slow replies:** compare "model call time" with "replies per minute". If both rise, it is load.
4. **A different mix of questions:** read some conversations before changing anything; the customers may have
   changed, or the app may have stopped understanding them.

`eval/from_ratings.py` turns replies rated unhelpful into test cases with phone numbers hidden. A person has to
write the right answer before one counts as a test.

### Limits

The limits are starting values, not learned from real customers. On a 4-core CPU half of the replies start
within 6 seconds, but the slowest need about 27, so that alarm stays on (see `serving.md`). Nothing sends the
alarm anywhere; `python -m assistant.watch` exits with an error, which a scheduler can act on.

Raw numbers are in `experiments/results/outage-exercise.json`.
