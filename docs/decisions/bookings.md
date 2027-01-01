### Bookings over several turns

**Decision (The model talks, rules decide):** The language model understands the customer and writes the
replies. Which car, which slot, and whether the customer agreed are settled by rules, and nothing is stored
until the customer confirms the exact car, date, and hour just read back to them.

### How it was measured

`eval/eval_tasks.py` plays 33 scripted customers against the whole app: they change their mind, switch cars,
interrupt, ask for closed days, cancel one viewing of two, and write in Arabic. A task passes only if the
database holds exactly the right bookings at the end, whatever the replies said. Each runs three times and
counts only if all three pass, since a booking assistant that is right most of the time is not good enough.

Ten of the tasks were written before the main fixes and kept aside.

| Version | GPU 9B, 23 tuning tasks | GPU 9B, 10 kept aside | CPU 4B, 23 tuning | CPU 4B, 10 kept aside |
|---------|-------------------------|-----------------------|-------------------|-----------------------|
| Before the main fixes | 20 | 7 | not run | not run |
| After | 23 | 10 | 23 | 10 |

### What was wrong

1. **The wrong car:** A customer who said "I'd rather see the jeep" was asked about the Porsche again, and "yes"
   then booked the Porsche. Naming another stocked car now switches to it and asks for a new confirmation.
2. **Bookings that did not exist:** The model sometimes told customers "I'll book a viewing for Friday" in
   ordinary conversation, with nothing stored. Replies are now checked one sentence at a time while they stream,
   and a sentence is dropped if it promises a booking or states a number or colour found in neither the listing
   nor the conversation.
3. **Arabic:** "نعم" was not taken as yes, days and times were missed, and the CPU model refused a request for a
   Lexus as a question about a competitor. Rules now cover Arabic confirmations, days, times, and the stocked
   makes.
4. **Losing the thread:** The app forgot which car "it" meant, asked twice for a budget it already had, and read
   "cancel the jeep viewing" as a new booking when another was in progress.

### Limits

The customers are scripted, so they never react to a surprising reply; real ones will find paths these do not.
One kept-aside task failed again in a later run and led to a further fix, so that set is no longer fully
independent. The promise check in the eval uses the same pattern as the live guard: it counts the wordings
already known, not every possible one. Invented features, such as "one owner", are not caught by the live guard.

Raw numbers and full transcripts: `experiments/results/tasks-*.json`.
