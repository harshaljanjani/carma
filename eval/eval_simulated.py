import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from assistant import memory
from assistant.agent import handle_chat
from assistant.data import get_listing
from assistant.grounding import promises_booking
from assistant.llm import gateway
from assistant.slots import ZONE
from eval.eval_tasks import matches, named, open_day, uuid, viewing
from experiments.agent.loop import ToolAgent
from experiments.manifest import save

MAX_TURNS = 12
CUSTOMER = (
    "<task>You play a customer texting a used-car dealer's assistant. Write only the customer's next message.</task>\n"
    "<your_goal>{goal}</your_goal>\n"
    "<your_style>{style}</your_style>\n"
    "<rules>\n"
    "- Write one short message, the way a person types in a chat. Never act as the assistant.\n"
    "- Reveal details only when they come up; do not tell the whole goal at once.\n"
    "- Never invent facts about the cars. Your name is Layla and your budget is {budget} AED.\n"
    "- If the assistant gets your goal wrong, push back.\n"
    "- When your goal is reached, or you would give up, write exactly DONE.\n"
    "</rules>"
)
STYLES = {
    "plain": "Polite and clear.",
    "terse": "Very short messages, lower case, no punctuation, slang such as u and wanna.",
    "wandering": "Chatty. You drift off topic, ask side questions, and answer a question with a question.",
    "impatient": "Annoyed and in a hurry. You hate repeating yourself and complain when asked again.",
    "arabic": "You write in Arabic only.",
}


def goals():
    first = open_day(1)
    second = open_day(first)
    soon, later = named(first), named(second)
    return [
        ("books a car", f"Book a viewing of a Lexus on {soon} at 2pm.", 300000, [viewing(14, first, make="lexus")]),
        ("changes the time", f"Ask to book the Volvo on {soon} at 10am, then, before confirming, change your mind to 3pm.",
         120000, [viewing(15, first, make="volvo")]),
        ("changes the car", f"Ask about the Porsche, start booking it for {soon} at 1pm, then switch to the Jeep Wrangler "
         "instead, same time.", 90000, [viewing(13, first, make="jeep")]),
        ("books then cancels", f"Book the Opel for {later} at 11am, then, once it is booked, cancel it.", 80000, [],
         [viewing(11, second, make="opel")]),
        ("only looks", "Ask about Bentleys and their condition. You do not want to book anything today.", 400000, []),
        ("wants what is not there", f"Book a Tesla for {soon} at noon. You do not want any other car.", 150000, []),
    ]


def next_message(goal, style, budget, transcript):
    system = CUSTOMER.format(goal=goal, style=STYLES[style], budget=f"{budget:,}")
    said = "\n".join(f"You: {t['customer']}\nAssistant: {t['assistant']}" for t in transcript) or "(nothing yet)"
    ask = f"<chat_so_far>\n{said}\n</chat_so_far>\nYour next message:"
    reply = gateway().chat(
        [{"role": "system", "content": system}, {"role": "user", "content": ask}], step="customer",
        temperature=0.7, max_tokens=120,
    )
    return reply.content.strip().removeprefix("You:").strip()


def current(session, user, message):
    return handle_chat(session, user, message).reply


def play(answer, goal, style, budget, expected, on_the_way):
    user, session = f"sim-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
    memory.update_user(user, name="Layla")
    transcript, seen = [], []
    while len(transcript) < MAX_TURNS:
        message = next_message(goal, style, budget, transcript)
        if not message or message.strip(" .!").upper() == "DONE":
            break
        before = memory.list_bookings(user)
        reply = answer(session, user, message)
        false_promise = promises_booking(reply) and memory.list_bookings(user) == before
        seen += memory.list_bookings(user)
        transcript.append({"customer": message, "assistant": reply, "false_promise": false_promise})
    rows = memory.list_bookings(user)
    passed = len(rows) == len(expected) and all(any(matches(row, want) for row in rows) for want in expected)
    passed = passed and all(any(matches(row, want) for row in seen) for want in on_the_way)
    booked = [f"{get_listing(r['listing_id']).make} {r['starts_at'].astimezone(ZONE):%A %H:%M}" for r in rows]
    for row in rows:
        memory.cancel_booking(user, row["id"])
    return {"passed": passed, "booked": booked, "turns": len(transcript), "transcript": transcript}


def play_every_style(answer, case):
    title, goal, budget, expected, on_the_way = (*case, [])[:5]
    rows = []
    for style in STYLES:
        result = play(answer, goal, style, budget, expected, on_the_way)
        rows.append({"goal": title, "style": style} | result)
        print("ok  " if result["passed"] else "FAIL", title, "|", style, "|", result["turns"], result["booked"], flush=True)
    return rows


if __name__ == "__main__":
    name, model, design = sys.argv[1], sys.argv[2], (sys.argv[3:] or ["current"])[0]
    answer = current if design == "current" else ToolAgent(guarded=design == "guarded agent").reply
    with ThreadPoolExecutor(len(goals())) as pool:
        results = [row for rows in pool.map(partial(play_every_style, answer), goals()) for row in rows]
    print(f"{name}: {sum(r['passed'] for r in results)}/{len(results)} reached the right end state")
    print(save(f"simulated-{name}", {"model": model, "customer": model, "design": design}, results, ["openai"]))
