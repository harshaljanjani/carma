### Waiting for the dealer

**Decision (A table, not a workflow engine):** A booking waits in Postgres until a dealer confirms or declines
it, and the customer is told the next time they write. The wait can last hours, so nothing about it lives in a
running process.

### What was compared

LangGraph is built for this; a workflow pauses, saves its place in Postgres, and resumes when a person answers.
It was set against four extra columns on the `bookings` table. Each design handled 60 bookings, and the process
was killed twice in each one at a random moment, then started again.

| Design | Processes killed | Decisions lost | Customers never told | Told twice | Added packages |
|--------|------------------|----------------|----------------------|------------|----------------|
| Columns on the table (chosen) | 120 | 0 | 0 | 9 | 0 |
| LangGraph with Postgres checkpoints | 120 | 0 | 0 | 0 | 17 |

1. **Crashes:** Both survive. The table's repeats come from a deliberate order; the customer is told first and
   marked as told afterwards. The other order could lose the message, and hearing "the dealer confirmed" twice
   does no harm. LangGraph has the same gap between a step and its checkpoint; the kills did not happen to land
   in it.
2. **Size of the problem:** The table is enough for one decision. There is a single step, taken by a person, and
   the booking row already exists. A workflow engine would start to pay off with several steps, deadlines, and
   reminders.

### Rules the database enforces

- A viewing is decided once. If two dealers answer at the same moment one wins, and the other is told so.
- Declining frees the slot for other customers.
- A viewing that the customer has cancelled can no longer be confirmed.
- Moving a viewing creates a new one, so the dealer is asked again.

Staff use `dealer.py` or the two `/staff/viewings` endpoints, both behind `CARMA_STAFF_KEY`. Without that
variable they are closed to everyone.

### Limits

A customer who never writes again is never told, because there is no email or text message. Sending those needs
either a paid service or a personal account, which this project does not use.
