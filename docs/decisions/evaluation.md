### Measuring whether it works

**Decision (Check outcomes with code, use a model only for wording, and say how far it can be trusted):** A
booking is right if the database says so, and a search is right if it returns the cars whose listing text fits.
Those need no opinion. A model is used for two things only, playing customers, and marking claims in a reply
that the listing does not support. Both were tested themselves before their results were used.

| Question | How it is measured | Judge |
|----------|--------------------|-------|
| Did the customer get the right booking? | 36 scripted customers (`eval_tasks.py`), 30 simulated ones (`eval_simulated.py`) | the database |
| Did the search find the right cars? | 72 queries with typos, Arabic, and exclusions (`eval_search.py`) | labels made from the listing text |
| Are the facts on each car right? | 100 listings read field by field (`eval_extraction.py`) | the same labels |
| Does a reply claim something the listing does not say? | 200 real replies (`experiments/judge`) | rules, then a model |
| Did this change break anything? | 234 cases replayed on every push (`gate.py`) | recorded answers |

### The check on every push

CI has no GPU and takes too long to run a model on its CPU. `eval/gate.py` therefore stores every answer the
small model gave and replays them, with the clock set to a fixed Wednesday. The app's own code runs for real, so
a change that breaks search, dates, or bookings is caught within seconds, without a model.

Cases that already failed when the answers were recorded are listed by name, and only a new failure blocks. If a
prompt changes, its recorded answers no longer match and the check asks for a new recording instead of passing
quietly.

To test the check itself, seven bugs were put into the code on purpose. The replay caught all seven, and the
unit tests alone four. It cannot see changes in how replies are worded.

### Can a model judge the replies?

1. **Planted errors:** The judge looked perfect. Fifty replies were given one false fact each. Gemma 12B and
   Qwen 9B both found all fifty, plus all 37 subtle ones such as a wrong gearbox, with 3 and 2 false alarms.
   Since they tied, the one already running was kept.
2. **Real replies:** The same judge did far worse. These are replies the app actually gave, each marked
   beforehand for claims without support.

   | Judge | First 120 replies, found | False alarms | 80 new replies, found | False alarms |
   |-------|--------------------------|--------------|-----------------------|--------------|
   | Whole reply at once | 2 of 14 | 20 | 6 of 11 | 18 |
   | One sentence at a time | 14 of 14 | 56 | 10 of 11 | 43 |
   | Rules first, then one sentence at a time (chosen) | 14 of 14 | 21 | 9 of 11 | 11 |

   Planted errors contradict the listing. Real ones are softer, such as calling an engine "reliable", and a test
   made only of the first kind would have approved a judge that misses most of the second.
3. **The raw score:** It should not be quoted. The judge flags 20% of the newest replies where the labels say
   5%. Correcting for its known mistakes, as [this paper](https://arxiv.org/abs/2511.21140) describes, gives
   0.2%, with a 95% interval from 0 to 22%. Eighty replies are too few for a better answer. So the judge is used
   to find replies worth reading, not to report a quality figure.
4. **What it led to:** Reading its findings showed the assistant praising cars on its own account. One line in
   the prompt forbids that, and unsupported claims fell from 9 of 40 replies to 2 of 40 (p = 0.016).

### Customers played by a model

A 9B model plays six goals in five styles; polite, terse, wandering, impatient, and Arabic. It reacts to what
the assistant says, which a script cannot, and found three faults that the scripts had missed; the assistant
told a customer that their own booking belonged to someone else, booked again after everything was done, and
misread a cancellation in Arabic.

Scored the same way, the first version got 24 of 30 right and the design described here 53 of 60. (The raw file
of the first version says 25; one chat that "cancelled" a booking it never made has since stopped counting.)
That is better, but a difference of this size could still be chance. The faults behind it were worth more than
the score, and each became a test. How the two other designs did is in [agents.md](agents.md).

Not every failure is the assistant's. Some customers forget their goal, or agree to something they were told not
to want. [A comparison with real people](https://arxiv.org/abs/2601.17087) also found that simulated customers
make some tasks look easier and others harder than they are. The figure is for comparing versions, not for
predicting real customers.

### Limits

1. **Labels:** No person has checked them. They were written by a language model before the system under test
   ran. `uv run streamlit run eval/label.py` opens a page to correct them, and every score that rests on them
   says so.
2. **One model in three roles:** The same 9B model plays the customer, answers as the assistant, and judges the
   replies, so it may share its own blind spots.
3. **Kept-aside sets:** They were opened once the design was final. They have been seen now, and the next round
   needs new ones.

Raw numbers are in `experiments/results/judge-*.json`, `simulated-*.json`, `tasks-*.json`, and `search-*.json`.
The 118 behaviour checks and the seven planted bugs only print their result.
