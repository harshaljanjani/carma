### Bookings over several turns

**Decision (The model talks, rules decide):** The language model understands the customer and writes the
replies. Which car, which slot, and whether the customer agreed are settled by rules, and nothing is stored
until the customer confirms the exact car, date, and hour just read back to them.

### How it was measured

`eval/eval_tasks.py` plays 36 scripted customers against the whole app; they change their mind, switch cars,
interrupt, ask for closed days, cancel one viewing of two, and write in Arabic. A task passes only if the
database holds exactly the right bookings at the end, whatever the replies said. Each runs three times and
counts only if all three pass, since a booking assistant that is right most of the time is not good enough.

Ten of the tasks were written before the main fixes and kept aside. Three more were added later, after simulated
customers had found new faults, and are only in the second table, as are eight who write two or three words at a
time.

| Version | GPU 9B, 23 tuning tasks | GPU 9B, 10 kept aside | CPU 4B, 23 tuning | CPU 4B, 10 kept aside |
|---------|-------------------------|-----------------------|-------------------|-----------------------|
| Before the main fixes | 20 | 7 | not run | not run |
| After | 23 | 10 | 23 | 10 |

The default on a CPU has since changed to two models, with [a small trained one](reader.md) reading the
messages. All were run again, three times per customer; the GPU model and the default on the final code, the 4B
model alone shortly before the last repairs.

| Scripted customers | GPU 9B | CPU 4B alone | CPU 4B with the reader (default) |
|--------------------|--------|--------------|----------------------------------|
| All 36 | 36 | 36 | 36 |
| 8 new ones who write very short messages | 8 | 8 | 8 |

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
5. **Cancelling:** The CPU model sometimes could not say which viewing to cancel when there was only one. The
   first repair let the rules decide whenever the model was unsure. A review then showed that "cancel my
   Mercedes viewing" would have removed two of them, and "what happens if I cancel?" the only one. The rules now
   act alone only if there is one viewing and the message says nothing but to cancel it; otherwise the assistant
   asks.
6. **Denying a car that is in stock:** "got a genesis g90" was taken for small talk, and the model, which had
   not searched, said there was none. A stocked name outside a thank-you or goodbye now always starts a search.
7. **Losing the car in a short question:** After one Porsche was shown, "how many kilometres?" in Arabic became
   a new search with the CPU's small reader. A question of up to four words about the only car on screen now
   stays with that car, unless it asks for others.
8. **Forgetting what was just shown:** In a last chat by hand, "is it automatic?" after a list of Toyotas was
   answered about five other cars, and "what else do you have?" was taken for small talk and answered with "five
   cars in stock". Short questions now stay with the cars on screen, and asking for more cars always searches.
   No scripted customer had asked either, which says something about scripts.
9. **Cancelling the wrong one:** A second review found that "cancel it", said to turn down a new car, cancelled
   the viewing already booked, and that "can I cancel?" cancelled without asking. Turning down an offer now
   leaves existing viewings alone, and a question about cancelling, or about confirming, never acts.

### Limits

The customers are scripted, so they never react to a surprising reply; real ones will find paths these do not.
One kept-aside task failed again in a later run and led to a further fix, so that set is no longer fully
independent. The promise check in the eval uses the same pattern as the live guard, so it counts the wordings
already known, not every possible one. Invented features, such as "one owner", are not caught by the live guard.

Raw numbers and full transcripts are in `experiments/results/tasks-*.json`.
