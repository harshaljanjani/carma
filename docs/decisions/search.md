### Understanding a search

**Decision (The model reads the request, exact rules check it):** The language model turns a message into
filters, which is how typos, Arabic, and loose phrasing are understood. In English messages, rules then overrule
it on three things they read reliably, namely year phrases, mileage limits, and exclusions such as "not a
mitsubishi". A make, model, colour, or body type named outright in the message also wins over the model's
reading. In Arabic messages the rules only recognise the stocked makes.

### How it was measured

`eval/eval_search.py` asks for exactly the right set of cars, with the right answers taken from the listing text
rather than from the search index. There are three sets of 24 queries covering plain requests, alternatives,
exclusions, mileage, typos, and Arabic.

| Set | Used for |
|-----|----------|
| Tuning | finding and fixing faults |
| Held-out | the first check; it was then studied, so later scores on it are not independent |
| Fresh | written before the final design was built, and not looked at until that design was frozen |

### Results on the fresh set

| Version | GPU 9B | CPU 4B (default) | Only wrong cars shown (GPU / CPU) |
|---------|--------|------------------|-----------------------------------|
| Model alone (previous version) | 17/24 | 14/24 | 0 / 2 |
| Model with rules (chosen) | 20/24 | 18/24 | 0 / 1 |
| Model limited to stocked names, with rules | 19/24 | 16/24 | 1 / 3 |
| Rules alone, no model | 14/24 | 14/24 | 1 / 1 |

1. **The gain:** It is likely but not proven. The CPU model gained four queries and lost none (p = 0.125), and
   the GPU model gained four and lost one (p = 0.375). With 24 queries, only a larger gap would rule out chance.
2. **A later change:** One came after this table. The rules first covered only makes and models; they now cover
   colours and body types too, because the CPU model read "got anything in silver?" as a request to exclude
   silver. The CPU model then scores 19 on the fresh set and the GPU model still 20, but those queries had been
   seen by then, so the table keeps the earlier and fairer scores.
3. **After the photos:** Some colours are now read from [the photos](photos.md), and the right answers count
   those colours too. That makes the colour queries harder, since a photo read wrongly, or not read at all, now
   costs a point. On the fresh set the final code scores 19 with the GPU model and 17 with the CPU default. Over
   all 72 queries that is 54 and 51. The GPU model is not quite repeatable; the run before this one had 55, with
   one query read differently.

### What did not work

1. **Fixing queries one at a time:** The first round of fixes raised the tuning set from 16 to 20 and the
   held-out set only from 17 to 18 on the GPU model. One tuning query was also reworded in that round because it
   had two fair readings.
2. **Allowing only stocked names in the output:** The model sometimes writes a name no dealer uses, such as
   "range-rovers" or "any", so limiting it to real names looked like the complete answer. It scored lower on the
   fresh set and failed in a worse way; asked in Arabic for a Honda, which is not stocked, it was pushed into
   naming some other car. Finding nothing is more honest than showing the wrong thing. Placeholders such as
   "any" are now simply dropped, after one hid six white SUVs from a customer.
3. **Trusting a word in both languages:** The Arabic for Jeep also means "bring", so "bring me a white car"
   turned into a search for Jeeps. It counts as the make only if the message is very short or the model read it
   the same way.

### Limits

The queries were written by the same author as the system, and the choice between the last two designs was made
on the fresh set, so its scores are slightly generous to the winner. Four gaps are known; there is no minimum
mileage filter, two separate years are read as a range, some misspellings are missed ("mazarati"), and two
listings give their colour only as "Red / black interior", which the catalog leaves blank.

Raw numbers are in `experiments/results/search-*.json`. The `old` files are the previous version, the `frozen`
files are the chosen row in the table, and the files with neither word are the current code. In
`search-cpu-4b-reader.json` the small trained model reads the messages, as it does by default.
