### Fixed steps or a free agent

**Decision (Fixed steps for the chat, tools for other assistants):** In the app, code decides what happens next
and the model only reads messages and words replies. The usual alternative hands the model a set of tools and
lets it choose. That was built and tested too, and it booked viewings nobody wanted. The read-only tools are
still offered, to other assistants, over the Model Context Protocol (MCP).

### What was compared

All three designs use the same 9B model, the same stock, and the same booking rules in the database.

1. **Fixed steps (chosen):** The model names the intent and fills in a form; code searches, asks for what is
   missing, and books after a yes.
2. **Tool agent:** The model has six tools and instructions to read the details back and wait for agreement
   before booking.
3. **Guarded agent:** The same tools, but booking only prepares an offer. Code stores it when the customer's own
   next message says yes.

### Results

The 36 scripted customers from `eval/eval_tasks.py` were played twice against each design, and graded on what
the database holds at the end.

| Design | Tasks right both times | Unwanted bookings left | Median time per turn | Prompt tokens per turn |
|--------|------------------------|------------------------|----------------------|------------------------|
| Fixed steps (chosen) | 36 of 36 | 0 | 1.7 s | 402 |
| Tool agent | 27 of 36 | 18 | 2.7 s | 2,567 |
| Guarded agent | 32 of 36 | 0 | 2.0 s | 1,744 |

1. **Being told to ask is not enough:** The tool agent was told to wait for agreement and booked on the first
   mention of a day anyway. When one customer then said "no, forget it", it answered that nothing had been
   booked, while the booking stood.
2. **A guard in code fixes the dangerous part:** With the same model and tools, unwanted bookings went from 18
   to 0. The four tasks it still fails end without a booking, which is the safer way to fail.
3. **The guarded agent is closer than it looks:** Four tasks out of 36 could be chance (p = 0.125), and at least
   one script answers "skip" to a budget question that only the fixed steps ask. The gap to the unguarded agent
   is not chance (p = 0.004).
4. **Cost settles it:** The guarded agent reads four times as many tokens per turn. On a 4-core CPU, where
   reading is what the customer waits for, that rules it out.

### Customers who react

The scripts cannot react, so a 9B model also played 30 customers twice against each design, with six goals in
five styles.

| Design | Right booking at the end | Chats with a false "it is booked" |
|--------|--------------------------|-----------------------------------|
| Fixed steps (chosen) | 53 of 60 | 0 |
| Tool agent | 42 of 60 | 6 |
| Guarded agent | 37 of 60 | 6 |

Both agents are clearly behind here (p = 0.02 and p = 0.001, counting every chat as separate). The guard
protects the database but not the wording; it told six customers that something was booked when it was not. The
fixed steps drop such sentences before they are sent.

1. **The scoring was made stricter:** A first round scored 55, 45 and 46. A review then noticed that "book it,
   then cancel it" also passed if nothing had ever been booked. The booking now has to have existed, and all
   three were played again; the numbers above are from that second round, and the raw files of the first were
   not kept.
2. **What the fixed steps still lose:** In three of the seven lost chats the customer strayed from the goal,
   such as taking a Range Rover after asking only for a Tesla. In another the app asked for the budget four
   times, since naming the same car again restarted the booking. That was repaired after this test, as was a
   promise to book in Arabic that came up in the first round. The other three are customers who talked about two
   cars at once or booked again after cancelling.

### Tools for other assistants

`assistant/mcp_server.py` offers the same search, car details, and recall answers to any MCP client, such as a
desktop assistant. It can only read. Bookings are left out, because a server cannot tell whether the person
behind another assistant has really agreed.

### Limits

The scripts were first written for the fixed steps, so they favour them. An early version of this comparison was
worse in that respect and was thrown away; the agents had been asked to work out calendar dates by themselves,
which the app does in code. A larger model would also choose tools better than this one. The results say what is
right for a 9B model or smaller, on one computer.

Raw numbers and full transcripts are in `experiments/results/agent-gpu-9b.json` and `simulated-gpu-9b-*.json`.
