### What the assistant remembers

**Decision (A few facts in plain columns, with an age and an off switch):** The assistant remembers a customer's
name, budget, preferences, and the cars they liked, each in its own column or row. A budget or preference that
has not come up for 90 days is no longer used. Saying "forget me" clears everything at once, without asking a
language model.

| Choice | Why | Rejected |
|--------|-----|----------|
| Named facts in Postgres | four facts are all the app acts on, and each can be shown, corrected, and deleted | a memory framework or a vector store of past chats; nothing here needs a search through old conversations |
| Facts expire after 90 days | a budget from last spring misleads more than it helps | keeping them forever, or asking the customer to confirm them each time |
| Repeating a preference renews it | it shows the customer still cares | counting age from the first mention |
| The last 6 messages go to the model | the state of a booking is kept as data, so older text adds length and no meaning | sending the whole conversation, which a CPU model reads at about 60 tokens a second |

### Being forgotten

1. **"Forget me" in the chat:** This removes the name, budget, preferences, liked cars, past conversations, and
   the notes on bookings. Viewings that are still booked are kept, because the dealer expects the customer, and
   the reply says so.
2. **`DELETE /users/me`:** This removes the account and everything attached to it, including bookings.
3. **Recognising the request:** A fixed pattern does it, in English and Arabic. A model that misread it would
   leave data behind that the customer believes is gone. The pattern needs the message to start with the
   request, so "forget the Volvo" changes the car and deletes nothing.

### Limits

The 90 days are a judgment, not a measurement; there are no returning customers to learn from. Old facts are
hidden once they expire and only deleted when the customer asks. Backups of the database are outside the app's
reach.
