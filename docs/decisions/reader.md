### A small model trained to read

**Decision (Shipped; a trained 0.8B model reads, the 4B model writes):** On a CPU, most of a customer's wait is
the 4B model reading its own long instructions, once to tell what the customer wants and once to turn it into a
search. A model a fifth of the size was trained to do only those two steps, from instructions of one line. The
4B model still writes the replies and reads the bookings.

### What it had to do

These limits were written down before the first result was known.

| Requirement | Limit |
|-------------|-------|
| Tells what customers want | at most 2 fewer right than the 4B model, of 91 messages |
| Turns messages into searches | at most 2 fewer exactly right, of 72 |
| Bookings still end up right | every scripted customer |
| Worth a second model | reads at least 3 times faster on 4 cores |

### How it was trained

1. **Messages:** The 9B model wrote messages a customer might type, in English and Arabic, from a description
   drawn at random, such as "not a Toyota, 2018 or newer". It then read each one without seeing the description,
   and only those it read back correctly were kept. About half of 11,376 were.
2. **Keeping the tests out:** Messages that share most of their letters with any test message were removed. No
   test message is in the training data, and the closest pairs are sentences such as "thanks so much" and "Thank
   you so much.".
3. **Training:** The result is a small add-on (LoRA, rank 16) to Qwen3.5-0.8B, trained for three rounds over
   9,456 examples. That took 14 minutes on one L4, after about an hour to write the messages.

### Results

| Reader, on 4 cores | Intents | Searches | Filters made up | Median time, intent / search |
|--------------------|---------|----------|-----------------|------------------------------|
| 4B, long instructions (as before) | 88/91 | 49/72 | 1 of 30 | 3.7 s / 2.2 s |
| 0.8B untrained, long instructions | 71/91 | 19/72 | not tested | 1.0 s / 1.5 s |
| 0.8B untrained, short instructions | 33/91 | 9/72 | not tested | 1.4 s / 7.1 s |
| 0.8B trained, first try | 91/91 | 52/72 | **30 of 30** | 0.5 s / 0.6 s |
| 0.8B trained, on a quarter of the messages | 89/91 | 49/72 | 0 of 30 | 0.5 s / 0.6 s |
| 0.8B trained (final) | 91/91 | 50/72 | 1 of 30 | 0.5 s / 0.6 s |

"Filters made up" counts follow-ups such as "is it automatic", which contain no search at all.

1. **The first try looked best and was broken:** It beat the 4B model on every score there was. With scripted
   customers, one who asked for an Opel in Arabic was told it was off-topic. The cause was the training data;
   each step had only seen its own kind of message, so the search step had never met one without a search and
   invented one every time. "Yes" in Arabic became a search for a Nokia. In the final version every message that
   can reach a step is an example for it.
2. **More data of the same kind hardly matters:** A quarter of the messages gives nearly the same scores. What
   the messages cover mattered far more than how many there were.
3. **Arabic names in short messages:** The final version still took "أريد لكزس" ("I want a Lexus") for small
   talk, since only 108 of 5,755 messages had three words or fewer. This was not solved by training. The app's
   own list already knows every stocked name in both languages, so a message with such a name is now a search
   unless it also says thanks, goodbye, or something about the customer's own profile. The larger models gain
   from it too; the 9B model had taken "got a genesis g90" for small talk and then denied having one.

### Inside the app

The reader was then put into the app and compared with the 4B model doing everything.

| Inside the app | 4B alone | With the reader |
|-------------------|----------|-----------------|
| Scripted customers with the right booking, three times out of three | 36 of 36 | 36 of 36 |
| The same for very short messages | 8 of 8 | 8 of 8 |
| Exact searches, after the app's own rules | 48 of 72 | 51 of 72 |
| Cars on screen, median on 4 cores | 7.3 s | 1.3 s |

The column for the 4B model alone is from shortly before the last repairs. All four limits are met, so it ships.
The very short messages were written to find its weak spots, and they did; one customer lost the car in question
at first, where the 4B model did not. [A rule](bookings.md) fixed that for every model, so that set is no longer
independent.

### Model card

| | |
|-|-|
| Base model | [Qwen3.5-0.8B](https://huggingface.co/Qwen/Qwen3.5-0.8B), Apache 2.0 |
| Files | `training/reader.gguf`, 17.5 MB, on top of a public 0.8 GB file checked against a fixed hash |
| Meant for | telling intents and search filters apart in messages to this one dealer |
| Not meant for | anything else; it was only trained and tested on these two steps |
| Memory | about 0.5 GB on top of the 4B model |
| Training data | written and labelled by Qwen3.5-9B; no customer's message was used |

### Limits

- All labels come from a model and none were checked by a person. The reader learns the 9B model's mistakes too.
- The topics of the training messages were chosen by someone who knew the kinds of test messages, and the
  instructions of the 9B model had been adjusted on the same 91 intents. 91 of 91 is therefore flattering.
- It was trained once, with one random seed. The difference between 50 and 49 searches means nothing.
- The messages were made in two passes as the gap became clear. `training/make_data.py` now does both at once,
  so a new run will not give exactly the same file.

`training/train.py` trains it, and `training/bench.py` gives the table above. Raw numbers are in
`experiments/results/reader-*.json`.
