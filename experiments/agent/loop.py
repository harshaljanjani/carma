import datetime as dt
import json

from pydantic import BaseModel, Field, ValidationError

from assistant import booking, memory
from assistant.agent import _is_affirmative, _matches_offer
from assistant.data import car_name, get_listing
from assistant.gateway import LLMError
from assistant.llm import gateway
from assistant.slots import SlotError, find_date, resolve
from assistant.tools import READ_ONLY, definition

MOST_STEPS = 6
RULES = """You are Carma, an assistant for a used-car dealer in Dubai. You help customers find cars and book viewings.
Today is {today}. The customer is {name}.

- Use the tools for every fact about cars, recalls and viewings. Never state a fact that no tool returned.
- Most listings state no price. Never guess one. A budget never stops a viewing, so do not ask for one or compare it.
- Viewings run Monday to Saturday, start on the hour, 8 AM to 7 PM.
- Before a viewing is booked you need the exact car, the day and the hour. Ask for whatever is missing.
- {booking}
- Only talk about cars and viewings. Politely decline anything else.
- Answer in the customer's language, in two or three short sentences."""
TRUSTED = ("Read the exact car, day and hour back to the customer, and call book_viewing only after they agree. "
           "To move a viewing, cancel the old one and book the new one.")
GUARDED = ("Call book_viewing as soon as you know the car, day and hour, and again whenever the customer changes any of them. "
           "It shows the customer an offer, and the booking is made when they say yes.")


class BookViewing(BaseModel):
    listing_id: int
    day: str = Field(description="As the customer said it, such as saturday, tomorrow or 19 december")
    hour: int = Field(description="0 to 23")


class CancelViewing(BaseModel):
    booking_id: int


class MyViewings(BaseModel):
    pass


WRITES = {
    "book_viewing": ("Book a viewing of one car.", BookViewing),
    "cancel_viewing": ("Cancel one of the customer's viewings.", CancelViewing),
    "my_viewings": ("List the customer's booked viewings.", MyViewings),
}


class ToolAgent:
    def __init__(self, guarded):
        self.guarded = guarded
        self.threads = {}
        self.offers = {}

    def _start(self, arguments):
        try:
            return resolve(find_date(arguments["day"], booking.now_local().date()), dt.time(arguments["hour"]))
        except (SlotError, ValueError) as issue:
            raise LookupError(str(issue)) from issue

    def _book(self, user, listing, start):
        same = next((b for b in memory.list_bookings(user) if b["listing_id"] == listing.listing_id), None)
        try:
            memory.create_booking(user, listing.listing_id, start, instead_of=same and same["id"])
        except memory.SlotTaken as clash:
            return {"error": str(clash)}
        return {"booked": f"{car_name(listing.listing_id)} on {booking.describe(start)}"}

    def _write(self, user, name, arguments):
        if name == "my_viewings":
            return {"viewings": [
                {"booking_id": b["id"], "car": car_name(b["listing_id"]), "when": booking.describe(b["starts_at"])}
                for b in memory.list_bookings(user)
            ]}
        if name == "cancel_viewing":
            return {"cancelled": memory.cancel_booking(user, arguments["booking_id"])}
        listing = get_listing(arguments["listing_id"])
        if listing is None:
            return {"error": "there is no such listing"}
        start = self._start(arguments)
        if not self.guarded:
            return self._book(user, listing, start)
        self.offers[user] = (listing, start)
        return {"shown_to_customer": f"Shall I book the {car_name(listing.listing_id)} for {booking.describe(start)}? Just say yes to confirm."}

    def _call(self, user, call):
        try:
            arguments = json.loads(call["arguments"] or "{}")
            if call["name"] in READ_ONLY:
                _, schema, run = READ_ONLY[call["name"]]
                return run(**schema(**arguments).model_dump())
            return self._write(user, call["name"], WRITES[call["name"]][1](**arguments).model_dump())
        except (ValueError, ValidationError, KeyError, LookupError) as issue:
            return {"error": str(issue)[:300]}

    def reply(self, session, user, message):
        offer = self.offers.pop(user, None)
        thread = self.threads.setdefault(session, [])
        thread.append({"role": "user", "content": message})
        if offer and _is_affirmative(message) and _matches_offer(message, *offer):
            done = self._book(user, *offer)
            text = f"You're booked for the {done['booked']}." if "booked" in done else f"{done['error']} Could you pick another time?"
            thread.append({"role": "assistant", "content": text})
            return text
        system = RULES.format(today=f"{booking.now_local():%A %d %B %Y}", name=memory.get_profile(user).name,
                              booking=GUARDED if self.guarded else TRUSTED)
        tools = [definition(name, *described[:2]) for name, described in (READ_ONLY | WRITES).items()]
        for _ in range(MOST_STEPS):
            try:
                answer = gateway().chat([{"role": "system", "content": system}, *thread], step="agent", tools=tools,
                                        temperature=0, max_tokens=500)
            except LLMError:
                return "Sorry, something went wrong. Could you say that again?"
            if not answer.tool_calls:
                thread.append({"role": "assistant", "content": answer.content})
                return answer.content
            thread.append({"role": "assistant", "content": answer.content, "tool_calls": [
                {"id": t["id"], "type": "function", "function": {"name": t["name"], "arguments": t["arguments"]}}
                for t in answer.tool_calls
            ]})
            results = [self._call(user, call) for call in answer.tool_calls]
            thread += [
                {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False)}
                for call, result in zip(answer.tool_calls, results, strict=True)
            ]
            shown = next((r["shown_to_customer"] for r in results if "shown_to_customer" in r), None)
            if shown:
                thread.append({"role": "assistant", "content": shown})
                return shown
        return "Sorry, I could not work that out. Could you put it another way?"
