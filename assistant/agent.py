import datetime
import logging
import re

from . import booking, memory, recalls, telemetry
from .config import ALL_DAYS, CURRENCY, MAX_RESULTS
from .data import all_listings, car_name, get_listing, summary_text
from .grounding import checked
from .guardrails import decline_for
from .llm import LLMError, read_ahead, stream_complete, structured
from .matching import detect_make, detect_model
from .query import known_makes, known_models, parse_query, with_rules
from .retrieval import search as search_results
from .schemas import (
    BookingDetails,
    CancelSelection,
    ChatResponse,
    FilterQuery,
    IntentClassification,
)
from .vocab import find_colors

log = logging.getLogger(__name__)

ORDINALS = {
    "first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2,
    "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1,
}

FORGET = re.compile(
    r"^\W*(?:(?:please|can you|could you|i want you to|i'd like you to|now|and)\W+)*(?:forget|delete|erase|wipe|clear|remove)\b"
    r"(?: all| everything)?(?: of| about)? ?(?:me\b|my (?:data|details|info\w*|profile|history|preferences|personal\b.*)|"
    r"what you know about me|everything you (?:know|remember))|^\W*(?:احذف|امسح) (?:بياناتي|معلوماتي)", re.I
)
YEAR_ONE = re.compile(r"\bthe ((?:19|20)\d\d)\b", re.I)
NUMBER_ONE = re.compile(r"^\W*one\W*$|\b(number|option|car|listing) (one|1)\b|#1\b")
ARABIC_MARKS = re.compile("[\u064b-\u0652\u0640]")
ARABIC_YES = {"تأكدوا", "أكدوا", "اكدوا", "نعم", "أيوه", "ايوه", "أيوا", "ايوا", "أكيد", "اكيد", "تمام", "موافق", "موافقة", "تأكيد", "تاكيد", "أكد", "اكد"}
ARABIC_NO = {"لا", "كلا", "إلغاء", "الغاء", "ألغ", "الغي"}
UNSURE = re.compile(
    r"\b(wait|hold (on|up)|not sure|maybe|might|impossible|can'?t make it|if i|before i|should i|incorrect)\b", re.I
)
YES = {"yes", "yeah", "yep", "yup", "yesss", "y", "yea", "ya", "confirmed"}
ASKS = re.compile(
    r"^\W*(?:did|is|are|was|when|what|which|where|why|how|do (?:you|i|we|they)|(?:does|have|has) (?:you|i|we|it|they))\b|"
    r"\bconfirm (?:if|whether|what|(?:the|its|that)\s+(?!booking|viewing|appointment|slot|time|date|visit)\w+)"
)
SHORT_REPLY = 6
NO_TRIM = ("other", "standard")
ONLY_CAR = re.compile(r"\b(it|its|it's|this|that)\b", re.I)
THOSE_CARS = re.compile(r"\b(?:it|its|they|them|their|these|those|both|which one|which of)\b", re.I)
OTHER_CARS = re.compile(
    r"\b(?:others?|more|else|another|different|cars|all|any(?:thing)?|suggest\w*|recommend\w*|surprise|browse|inventory|stock|"
    r"غير\w*|ثاني\w*|أخرى|اخرى|آخر|سيارات|عندكم|لديكم|كل)\b", re.I
)
ASKS_STOCK = re.compile(
    r"\b(?:what|which|any)\b.{0,20}\b(?:else|other|others|more)\b|\bwhat (?:cars )?(?:do|have) you (?:have|got)\b|"
    r"\b(?:عندكم|لديكم|فيه)\b.{0,12}\b(?:غير\w*|ثاني\w*|سيارات)\b", re.I
)
MISTAKEN_REFUSALS = ("competitor", "non_automotive", None)
SMALL_TALK = re.compile(
    r"\b(?:thank\w*|thx|cheers|bye\w*|good ?bye|remember|recall|saved?|budget|who are you|what (?:do|can) you do|"
    r"شكرا?|مشكور\w*|وداعا?|تتذكر\w*|ميزاني\w*)\b", re.I
)

PRICE_NOTE = (
    "Our current inventory catalog doesn't list exact prices, but I'll record your budget of "
    "{budget} {currency} in your profile so our sales team can follow up when we book your viewing."
)

PERSONA = (
    "<role>You are the Carma assistant. You help a user explore a used-car inventory, answer "
    "questions about specific listings, and book viewings.</role>\n"
    "<rules>\n"
    "1. Ground every claim only in the cars and facts given inside the <context> tags. Never invent or guess "
    "a car, price, mileage, colour, or specification.\n"
    "2. If a detail is not in <context>, say you do not have it rather than making one up.\n"
    "3. Most listings state no price. Give a stated price when <context> has one; otherwise say plainly that the "
    "listing does not give it, and offer to record the user's budget for the sales team when booking a viewing.\n"
    "4. Stay on the Carma inventory; do not discuss competitors, other car platforms, code, or general "
    "knowledge.\n"
    "5. Never call a car or a part reliable, cheap to run, rare, or good value unless <context> does. If asked, say "
    "the listing does not tell, and that a viewing is the way to check.\n"
    "6. Be concise, warm, and helpful; prefer two to four sentences.\n"
    "7. The user sees every car in <context> as a card with its details. Never list the cars again: say what fits in one "
    "sentence, point out at most two of them, and ask one question.\n"
    "</rules>"
)

CLASSIFY_SYSTEM = (
    "<task>Classify the user's latest message for a used-car marketplace assistant into exactly one intent.</task>\n"
    "<intents>\n"
    "- chitchat: greetings, thanks, small talk, and questions about the user's own saved profile "
    "(their name, how long they have been a member, their budget, saved preferences, liked cars, or past viewings).\n"
    "- inventory_query: searching, filtering, or asking about cars in the inventory, including follow-ups "
    "about a car already shown.\n"
    "- booking_lead: wants to arrange a NEW viewing or test drive, or gives a budget for one.\n"
    "- manage_bookings: wants to see, list, or review their current viewings, or to cancel/remove/delete a "
    "booking (for example 'show my bookings', 'cancel my bentley viewing', 'remove all my bookings').\n"
    "- out_of_scope: non-automotive topics, competitor brands, other used-car platforms, writing code, or "
    "general knowledge and history. Also set refusal_category to one of competitor, other_platform, "
    "code_writing, non_automotive, history.\n"
    "</intents>\n"
    "<rules>If the message refers to a previously shown car (for example 'the first one', 'that Toyota', "
    "'is it under warranty'), copy that phrase into referenced_entity; otherwise leave it null. If the user "
    "states their own name (for example 'I'm Omar', 'my name is Sara', \"name's Priya\"), put just the name "
    "in user_name; do not treat 'I'm looking for...' as a name.</rules>\n"
    "<examples>\n"
    "hi there -> {\"intent\":\"chitchat\",\"refusal_category\":null,\"referenced_entity\":null,\"user_name\":null}\n"
    "hi, name's Omar, show me a bentley -> {\"intent\":\"inventory_query\",\"refusal_category\":null,\"referenced_entity\":null,\"user_name\":\"Omar\"}\n"
    "what is my name and what did i like? -> {\"intent\":\"chitchat\",\"refusal_category\":null,\"referenced_entity\":null}\n"
    "show me a white toyota after 2019 -> {\"intent\":\"inventory_query\",\"refusal_category\":null,\"referenced_entity\":null}\n"
    "what is the mileage on the first one? -> {\"intent\":\"inventory_query\",\"refusal_category\":null,\"referenced_entity\":\"the first one\"}\n"
    "book me a viewing on Saturday at 3pm -> {\"intent\":\"booking_lead\",\"refusal_category\":null,\"referenced_entity\":null}\n"
    "who won the world cup in 1998? -> {\"intent\":\"out_of_scope\",\"refusal_category\":\"history\",\"referenced_entity\":null}\n"
    "</examples>"
)

FILTER_SYSTEM = (
    "<task>Extract structured search filters from the user's car request.</task>\n"
    "<rules>\n"
    "- Fill only fields the user clearly implies; leave the rest null.\n"
    "- Never fill a price field; price is not searchable, and a budget like 'under 20k' is not a filter.\n"
    "- make, model, color and body_type are lists: 'bmw or audi' gives two makes. Put anything the user rules "
    "out ('not black', 'anything but a toyota') in the matching exclude_ field, never in the positive one.\n"
    "- Write makes and models in lowercase English as the dealer lists them, whatever the spelling or language of "
    "the request; use 'not stocked' for one the dealer does not list, and leave the field empty when none is named.\n"
    "- Set color and body_type when the user names one; put any other soft attribute (condition, spec, "
    "features) into keywords, and do not put a year or a kilometre figure into keywords.\n"
    "- year_min/year_max are inclusive. 'after 2018' and 'newer than 2018' set year_min=2019; 'since 2018' and "
    "'2018 or newer' set year_min=2018; 'before 2015' sets year_max=2014; '2015 or older' sets year_max=2015; "
    "'between 2016 and 2020' sets both; a plain '2018' sets both to 2018.\n"
    "- mileage_max is a kilometre cap: 'under 80000 km' or 'less than 80,000 kms' sets mileage_max=80000; "
    "never confuse a km figure with a price.\n"
    "</rules>\n"
    "<examples>\n"
    "white toyota suv after 2019 -> {\"make\":[\"toyota\"],\"year_min\":2020,\"color\":[\"white\"],\"body_type\":[\"suv\"]}\n"
    "a mercedes under 80,000 km older than 2020, not black -> {\"make\":[\"mercedes-benz\"],\"year_max\":2019,\"mileage_max\":80000,\"exclude_color\":[\"black\"]}\n"
    "</examples>"
)

BOOKING_SYSTEM = (
    "<task>Extract viewing-booking details from the user's message.</task>\n"
    "<fields>budget_aed (integer AED only if a budget is mentioned), requirements (free text), day, time, "
    "listing_id if they name a specific shown car by its id, and name (the person's name to book under, if "
    "they give one, for example 'book it under Sara' or 'my name is Sara'). Leave any field null when not "
    "provided. Write day and time in English, such as tomorrow, Friday or 2pm, whatever language is used.</fields>\n"
    "<examples>\n"
    "book listing 12 for Saturday at 3pm, budget 50k -> {\"budget_aed\":50000,\"requirements\":null,\"day\":\"Saturday\",\"time\":\"3pm\",\"listing_id\":12,\"name\":null}\n"
    "book it under Sara -> {\"budget_aed\":null,\"requirements\":null,\"day\":null,\"time\":null,\"listing_id\":null,\"name\":\"Sara\"}\n"
    "</examples>"
)


def _detect_budget(message):
    text = re.sub(r"\d[\d,\.]*\s*(?:km|kms|kilomet\w*)\b", " ", message.lower())
    text = text.replace(",", "").translate(booking.ARABIC_DIGITS)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:k|ألف|الف)\b", text)
    if m:
        return int(float(m.group(1)) * 1000)
    m = re.search(r"(?:aed|dhs|\$|usd|budget|under|below|up to|around)\D{0,4}(\d{4,7})", text)
    if m:
        return int(m.group(1))
    return None


def _fall_back(session, step, error):
    log.warning("%s fell back to rules: %s", step, error)
    session.degraded = True


def _other_years(phrase, listing_id):
    current = get_listing(listing_id)
    years = {int(year) for year in YEAR_ONE.findall(phrase)} - {current.year}
    return {
        listing.listing_id for listing in all_listings()
        if listing.year in years and (listing.make, listing.model) == (current.make, current.model)
    }


def _resolve_reference(session, phrase):
    ids = session.last_results
    if not ids or not phrase:
        return None
    text = phrase.lower()
    if len(ids) == 1:
        others = _other_years(text, ids[0])
        if others:
            return others.pop() if len(others) == 1 else None
    scored = []
    for lid in ids:
        listing = get_listing(lid)
        score = 0
        if listing.model.lower() in text:
            score += 2
        if listing.make.lower() in text:
            score += 1
        if str(listing.year) in text:
            score += 1
        if listing.color and listing.color in find_colors(text):
            score += 1
        scored.append((score, lid))
    best = max(score for score, _ in scored)
    top = [lid for score, lid in scored if score == best]
    if best > 0 and len(top) == 1:
        return top[0]
    if NUMBER_ONE.search(text):
        return ids[0]
    for word, idx in ORDINALS.items():
        if re.search(rf"\b{re.escape(word)}\b", text):
            return ids[idx] if idx < len(ids) else None
    if len(ids) == 1 and re.search(r"\b(it|that|this|one|car|vehicle|model)\b", text):
        return ids[0]
    return None


def _trim(listing):
    return "" if listing.trim in NO_TRIM else listing.trim or ""


def _full_name(listing):
    trim = _trim(listing)
    return f"{car_name(listing.listing_id)} {trim.upper() if len(trim) <= 4 else trim.title()}".strip()


def _listing_facts(listing):
    parts = [f"id={listing.listing_id}", f"{listing.year} {listing.make} {listing.model} {_trim(listing)}".strip()]
    age = booking.now_local().year - listing.year
    if age > 0:
        parts.append(f"about {age} year{'s' * (age > 1)} old")
    if listing.color:
        parts.append(f"colour {listing.color}" + " in the photo" * ("color" in listing.from_photo))
    if listing.body_type:
        parts.append(f"body {listing.body_type}")
    if listing.mileage_km is not None:
        parts.append(f"mileage {listing.mileage_km} km")
    if listing.price_aed:
        parts.append(f"stated price {listing.price_aed} {CURRENCY}")
    detail = re.sub(r"\bFSH\b", "full service history", summary_text(listing.listing_id))
    if detail:
        parts.append(f"details: {detail}")
    return "; ".join(parts)


def _classify(session, message):
    try:
        classification = structured(IntentClassification, CLASSIFY_SYSTEM, message)
    except LLMError as error:
        _fall_back(session, "intent", error)
        return _heuristic_intent(session, message)
    refused = classification.intent == "out_of_scope" and classification.refusal_category in MISTAKEN_REFUSALS
    overheard = classification.intent == "chitchat" and not SMALL_TALK.search(message)
    named = detect_make(message, known_makes()) or detect_model(message, known_models())
    if (refused or overheard) and named or overheard and ASKS_STOCK.search(message):
        return classification.model_copy(update={"intent": "inventory_query", "refusal_category": None})
    return classification


def _heuristic_intent(session, message):
    text = message.lower()
    if any(w in text for w in ["write code", "python", "javascript", "write a function", "write a script", "program in"]):
        return IntentClassification(intent="out_of_scope", refusal_category="code_writing")
    if not _is_browse_request(message) and any(p in text for p in ["my name", "about me", "my profile", "my budget", "remember me", "my details", "member since", "how long have i", "what did i like", "did i book", "did you book", "my booking", "my viewing", "which car did"]):
        return IntentClassification(intent="chitchat")
    if CANCEL_ARABIC.search(text) or any(w in text for w in ["cancel", "remove booking", "delete booking", "my bookings", "my viewings",
                               "show my booking", "view booking", "list booking", "my appointment"]):
        return IntentClassification(intent="manage_bookings")
    if any(w in text for w in ["book", "viewing", "test drive", "schedule", "appointment"]):
        return IntentClassification(intent="booking_lead")
    if any(w in text for w in ["hello", "hi ", "hey", "thanks", "thank you", "how are you"]) and len(text) < 25:
        return IntentClassification(intent="chitchat")
    ref = None
    if session.last_results and any(
        w in text for w in list(ORDINALS) + ["it", "that", "this", "one"]
    ):
        ref = message
    return IntentClassification(intent="inventory_query", referenced_entity=ref)


def _extract_filter(session, message):
    try:
        return with_rules(structured(FilterQuery, FILTER_SYSTEM, message), message)
    except LLMError as error:
        _fall_back(session, "filters", error)
        return parse_query(message)


def _clean_name(message):
    text = message.strip()
    m = re.search(r"(?:my name is|i am|i'?m|it'?s|this is|call me|name'?s|book it under|under)\s+(.+)", text, re.I)
    explicit = bool(m)
    if m:
        text = m.group(1)
    if not explicit:
        if re.search(r"\d", text) or len(text.split()) > 4:
            return None
        if re.search(r"\b(book|viewing|showing|show|find|search|yes|no|car|price|code|cancel|stop|nevermind|"
                     r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", text, re.I):
            return None
    cleaned = re.sub(r"[^A-Za-z' \-]", "", text).strip()
    return cleaned[:60] or None


def _extract_intro_name(message):
    m = re.search(
        r"(?:my name is|the name is|name is|my name'?s|the name'?s|name'?s|call me|i go by)\s+([A-Za-z][A-Za-z' \-]{1,40})",
        message, re.I,
    )
    if not m:
        return None
    name = re.sub(r"[^A-Za-z' \-]", "", m.group(1)).strip()
    if not (1 <= len(name.split()) <= 4):
        return None
    if re.search(r"\b(looking|show|find|book|viewing|car|cars|the|for)\b", name, re.I):
        return None
    if detect_make(name, known_makes()) or detect_model(name, known_models()):
        return None
    return name[:60] or None


def _heuristic_booking(message):
    day = next((d for d in ALL_DAYS if d in message.lower()), None)
    time = None
    m = re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b", message.lower())
    if m:
        time = m.group(1)
    name = None
    m = re.search(r"(?:book it under|my name is|name'?s|book under)\s+(.+)", message, re.I)
    if m:
        name = _clean_name(m.group(0))
    return BookingDetails(budget_aed=_detect_budget(message), day=day.capitalize() if day else None, time=time, name=name)


def _extract_booking(session, message):
    heuristic = _heuristic_booking(message)
    try:
        result = structured(BookingDetails, BOOKING_SYSTEM, message)
    except LLMError as error:
        _fall_back(session, "booking details", error)
        return heuristic
    return BookingDetails(
        **{name: value if value is not None else getattr(heuristic, name) for name, value in result}
    )


def _prompt(session, message, context):
    history = session.history[-6:]
    return history + [{"role": "user", "content": f"<context>\n{context}\n</context>\n\nUser question: {message}"}]


def _compose(session, message, context, fallback):
    return "".join(_compose_stream(session, message, context, fallback))


def _compose_stream(session, message, context, fallback):
    prompt = _prompt(session, message, context)
    facts = "\n".join(turn["content"] for turn in prompt)
    emitted = False
    try:
        for sentence, problem in checked(stream_complete(PERSONA, prompt), facts, known_makes()):
            if problem:
                log.info("dropped a sentence (%s): %s", problem, sentence.strip())
                telemetry.dropped(problem)
                continue
            emitted = True
            yield sentence
    except LLMError as error:
        _fall_back(session, "reply", error)
        yield f"\n\n(My reply was cut short. Here is the plain version.)\n\n{fallback}" if emitted else fallback
        return
    if not emitted:
        yield fallback


def warm_up():
    prompts = ((PERSONA, "reply"), (BOOKING_SYSTEM, "BookingDetails"), (FILTER_SYSTEM, "FilterQuery"),
               (CLASSIFY_SYSTEM, "IntentClassification"))
    for system, step in prompts:
        try:
            read_ahead(system, step)
        except LLMError as error:
            log.info("no model to warm up: %s", error)
            return


def handle_chat(session_id, user_id, message):
    events = list(stream_chat(session_id, user_id, message))
    final = {key: value for key, value in events[-1].items() if key != "type"}
    return ChatResponse(reply="".join(event["text"] for event in events if event["type"] == "token"), **final)


def stream_chat(session_id, user_id, message):
    return telemetry.watched(_stream_chat(session_id, user_id, message))


def _stream_chat(session_id, user_id, message):
    message = ARABIC_MARKS.sub("", message)
    session = memory.load_session(session_id, user_id)
    news = memory.decisions_to_tell(user_id)
    plan = _plan(session, user_id, message)
    listings = [listing.model_dump() for listing in plan["listings"]]
    if listings:
        yield {"type": "listings", "listings": listings}
    accumulated = _tell(news) + plan["prefix"]
    if accumulated:
        yield {"type": "token", "text": accumulated}
    if plan["context"] is not None:
        for chunk in _compose_stream(session, message, plan["context"], plan["fallback"]):
            accumulated += chunk
            yield {"type": "token", "text": chunk}
    else:
        accumulated += plan["fallback"]
        yield {"type": "token", "text": plan["fallback"]}
    session.add("assistant", accumulated)
    memory.save_session(session)
    if news:
        memory.mark_told([decision["id"] for decision in news])
    turn_id = memory.record_turn(session_id, telemetry.finished(plan["intent"], session.degraded))
    yield {
        "type": "final",
        "intent": plan["intent"],
        "listings": listings,
        "bookings": plan.get("bookings", []),
        "user": memory.get_profile(user_id).name,
        "degraded": session.degraded,
        "turn_id": turn_id,
    }


def _tell(decisions):
    lines = []
    for decision in decisions:
        viewing = f"{car_name(decision['listing_id'])} on {booking.describe(decision['starts_at'])}"
        if decision["decision"] == "confirmed":
            lines.append(f"Good news: the dealer confirmed your viewing of the {viewing}.")
        else:
            why = f" Their reason: {decision['reason']}" if decision["reason"] else ""
            lines.append(f"The dealer can't take your viewing of the {viewing}.{why}")
    return "".join(line + "\n\n" for line in lines)


def _plan(session, user_id, message):
    session.degraded = False
    classification = _classify(session, message)
    session.add("user", message)
    intent = classification.intent

    name = classification.user_name or _extract_intro_name(message)
    if name and not memory.get_profile(user_id).name:
        memory.update_user(user_id, name=name)

    budget = _detect_budget(message)
    if budget:
        memory.update_user(user_id, budget_aed=budget)

    if intent != "manage_bookings" and recalls.ASKS_RECALLS.search(message) and not _provides_slot(message):
        asked_about = _cars_in_question(session, message)
        if asked_about:
            return _plan_recalls(session, asked_about, message)

    if FORGET.search(message) and not session.pending:
        return _plan_forget(session, user_id)

    pending = session.pending
    booked = memory.list_bookings(user_id) if intent == "manage_bookings" else []
    if booked and MOVE.search(message) and _provides_slot(message) and not CANCEL.search(message):
        intent = "booking_lead"
        if len(booked) == 1 and not pending:
            session.last_results = [booked[0]["listing_id"]]
    elif booked and pending and _declines_offer(message, user_id):
        return _leave_it(session, user_id)
    elif booked:
        pending = None
    elif intent == "manage_bookings" and session.last_results and _provides_slot(message) and not CANCEL.search(message):
        intent = "booking_lead"
    if intent in ("inventory_query", "chitchat") and BOOKS.search(message) and _provides_slot(message):
        intent = "booking_lead"
    if pending and pending.get("stage") in ("name", "qualify"):
        lid = pending.get("listing_id")
        about_booking = bool(lid) and (lid in _named_cars(message) or _names_another_car(message, lid))
        if _looks_like_new_search(message) and (_is_browse_request(message) or not about_booking):
            session.pending = None
        else:
            intent = "booking_lead"
    elif pending and pending.get("stage") == "confirm":
        moved_on = intent != "booking_lead" and _asked_in_vain(session, message, pending["listing_id"])
        if _is_browse_request(message) or moved_on:
            session.pending = None
        else:
            intent = "booking_lead"
    elif pending and intent != "out_of_scope":
        if pending.get("listing_id") is None:
            if _references_car(session, message) or _provides_slot(message):
                intent = "booking_lead"
        elif _is_browse_request(message):
            session.pending = None
        elif _provides_slot(message) or _is_affirmative(message):
            intent = "booking_lead"

    if intent == "out_of_scope":
        return {"intent": intent, "listings": [], "prefix": "", "context": None,
                "fallback": decline_for(classification.refusal_category)}
    if intent == "chitchat":
        return _plan_chitchat(user_id)
    if intent == "manage_bookings":
        return _plan_manage_bookings(session, user_id, message)
    if intent == "booking_lead":
        return _plan_booking(session, user_id, message)
    return _plan_inventory(session, user_id, message, classification)


def _profile_context(profile):
    parts = [f"The user's name is {profile.name}." if profile.name else "The user has not shared their name yet."]
    if profile.member_since:
        parts.append(f"They have been with Carma since {profile.member_since[:10]}.")
    if profile.budget_aed:
        parts.append(f"Their stated budget is around {profile.budget_aed} AED.")
    if profile.preferences:
        parts.append(f"Saved preferences: {'; '.join(profile.preferences)}.")
    liked = []
    for lid in profile.liked_listings:
        listing = get_listing(lid)
        if listing:
            liked.append(f"{listing.year} {listing.make.title()} {listing.model.title()}")
    if liked:
        parts.append(f"Cars they liked: {', '.join(liked)}.")
    if profile.viewings:
        parts.append(f"Viewings booked now: {'; '.join(profile.viewings)}.")
    else:
        parts.append("They have no viewing booked now, so never say that one is booked or still stands.")
    parts.append(
        "You may answer questions about the user's own name, membership, budget, saved preferences, "
        "liked cars, and past viewings using only these stored details; never invent details."
    )
    return " ".join(parts)


def _plan_forget(session, user_id):
    memory.forget(user_id)
    session.history, session.last_results = [], []
    kept = " Your booked viewings are kept, without your notes; cancel them if you want them gone." * bool(
        memory.list_bookings(user_id)
    )
    return {"intent": "chitchat", "listings": [], "prefix": "", "context": None,
            "fallback": f"Done. I've deleted your name, budget, preferences, and our conversations.{kept}"}


def _plan_chitchat(user_id):
    profile = memory.get_profile(user_id)
    greeting = f"Welcome back, {profile.name}! " if profile.name else ""
    fallback = (
        greeting
        + "I'm your Carma assistant. Tell me what you're after and I'll pull matching listings, "
        "or I can book you a viewing."
    ).strip()
    context = (
        "This is casual conversation. Nothing is being booked, changed, or passed to the sales team by this reply, "
        "so never say or promise that it is. To book, the user has to name a car, a day, and a time. "
        + _profile_context(profile)
    )
    return {"intent": "chitchat", "listings": [], "prefix": "", "context": context, "fallback": fallback}


def _price_note(session, budget):
    note = PRICE_NOTE.format(budget=f"{budget or 0:,}", currency=CURRENCY)
    said = any(turn["role"] == "assistant" and note in turn["content"] for turn in session.history)
    return note + "\n\n" if budget and not said else ""


def _cars_in_question(session, message):
    named = _named_cars(message)
    if named:
        return [lid for lid in session.last_results if lid in named] or sorted(named)
    pending = session.pending or {}
    if pending.get("listing_id"):
        return [pending["listing_id"]]
    picked = _resolve_reference(session, message)
    return [picked] if picked is not None else list(session.last_results)


def _plan_recalls(session, lids, message):
    listings = [get_listing(lid) for lid in lids[:MAX_RESULTS]]
    if not session.pending:
        session.last_results = [listing.listing_id for listing in listings]
    if len(listings) == 1:
        text = recalls.answer(message, listings[0], _car_name(listings[0]))
    else:
        text = recalls.overview([(listing, _car_name(listing)) for listing in listings])
    return {"intent": "inventory_query", "listings": listings, "prefix": "", "context": None, "fallback": text}


def _about(listing, prefix=""):
    context = "The user is asking about this specific car.\n" + _listing_facts(listing)
    return {"intent": "inventory_query", "listings": [listing], "prefix": prefix, "context": context, "fallback": _describe(listing)}


def _about_several(listings, prefix):
    facts = "\n".join(_listing_facts(listing) for listing in listings)
    context = (
        "The user is asking about these cars, which were just shown. If it matters which one they mean, answer for each.\n"
        f"{facts}\nOther cars are in stock too, so never say that any other make or model is unavailable."
    )
    return {"intent": "inventory_query", "listings": listings, "prefix": prefix, "context": context, "fallback": _list_reply(listings)}


def _asks_a_detail(message, longest=4):
    return len(message.split()) <= longest and not OTHER_CARS.search(message) and not _is_browse_request(message)


def _plan_inventory(session, user_id, message, classification):
    reference = classification.referenced_entity
    if len(session.last_results) == 1 and not _looks_like_new_search(message) and ONLY_CAR.search(message):
        reference = "it"
    if reference:
        lid = _resolve_reference(session, reference)
        if lid is not None:
            return _about(get_listing(lid))

    budget = _detect_budget(message)
    prefix = _price_note(session, budget)

    query = _extract_filter(session, message)
    results = search_results(query)

    browsing = not query.has_filter
    if browsing:
        shown = set(session.last_results)
        wants_more = any(w in message.lower() for w in ("other", "more", "else", "another", "different"))
        if len(shown) == 1 and _asks_a_detail(message):
            return _about(get_listing(session.last_results[0]), prefix)
        if shown and _asks_a_detail(message, 10 if THOSE_CARS.search(message) else 4):
            return _about_several([get_listing(lid) for lid in session.last_results], prefix)
        if wants_more and shown:
            pool = [l for l in all_listings() if l.listing_id not in shown]
            results = (pool or all_listings())[:MAX_RESULTS]
        elif not results:
            results = all_listings()[:MAX_RESULTS]

    session.last_results = [l.listing_id for l in results]
    for make in query.make:
        memory.add_preference(user_id, f"interested in {make}")

    if not results:
        return {"intent": "inventory_query", "listings": [], "prefix": prefix, "context": None,
                "fallback": "I couldn't find any listings matching that. Want to try a different make, model, or year?"}

    context = "Matching listings (use only these facts):\n" + "\n".join(_listing_facts(l) for l in results)
    if browsing:
        context += (
            f"\nThis is a small sample of {len(all_listings())} cars in the inventory; many more are available. "
            "Do not claim these are the only cars or all the cars available."
        )
    missing = [make.title() for make in query.make if make not in known_makes()]
    if missing:
        context += f"\nNot in stock: {', '.join(missing)}."
    context += "\nOther cars are in stock too, so never say that any other make or model is unavailable."
    if query.mileage_max is not None:
        context += "\nOnly listings with a stated mileage were considered; some listings do not list mileage."
    if budget:
        context += "\nThe user's budget has been recorded and pricing is addressed separately; do not mention price or budget."
    return {"intent": "inventory_query", "listings": results, "prefix": prefix,
            "context": context, "fallback": _list_reply(results)}


def _user_bookings(user_id):
    rows = []
    for item in memory.list_bookings(user_id):
        rows.append({"id": item["id"], "listing_id": item["listing_id"], "car": car_name(item["listing_id"]),
                     "when": booking.describe(item["starts_at"]),
                     "status": "confirmed" if item["decision"] else "waiting for the dealer"})
    return rows


def _car_name(listing):
    return car_name(listing.listing_id)


def _declines_offer(message, user_id):
    everything = re.search(r"\b(all|both|every|everything)\b", message, re.I)
    return bool(CANCEL.search(message)) and not everything and not _named_bookings(message, _user_bookings(user_id))


def _leave_it(session, user_id):
    session.pending = None
    kept = "; ".join(f"{b['car']} on {b['when']}" for b in _user_bookings(user_id))
    return {"intent": "booking_lead", "listings": [], "prefix": "", "context": None,
            "fallback": f"No problem, I won't book that. What you have booked already stays: {kept}."}


def _named_bookings(message, booked):
    words = set(re.findall(r"\w+", message.lower()))
    return [
        b for b in booked
        if words & {w for w in re.findall(r"\w+", f"{b['car']} {b['when'].split()[0]}".lower()) if len(w) > 2}
    ]


def _bookings_to_cancel(message, booked):
    text = message.lower()
    if KEEPS.search(text):
        return []
    if re.search(r"\b(all|every|everything)\b", text):
        return booked
    matches = _named_bookings(message, booked)
    return matches if len(matches) == 1 else _the_only_one(message, booked)


def _the_only_one(message, booked):
    text = message.lower()
    if len(booked) != 1 or KEEPS.search(text):
        return []
    its_own = set(re.findall(r"\w+", f"{booked[0]['car']} {booked[0]['when'].split()[0]}".lower()))
    return booked if set(re.findall(r"[\w']+", text)) <= CANCEL_WORDS | its_own else []


KEEPS = re.compile(r"\b(?:how|don'?t|do not|never|not|كيف)\b|\bلا\s+(?:ت?لغ|[أا]لغ|[أا]ريد)")
LEAVES = re.compile(
    r"\bhow\b|\b(?:don'?t|do not|never)\s+(?:\w+\s+)?(?:cancel|remove|delete|drop)|\bلا\s+ت?لغ", re.I
)
MAY_I = re.compile(r"\b(?:can|could|would|should|may|must|do|if) i\b|\bممكن\b.*؟", re.I)
CANCEL_WORDS = set(
    "cancel remove delete drop unbook scrap ditch wipe my the this that it one viewing booking appointment visit test drive "
    "please pls thanks can could you i i'd want to would like need now just actually sorry ok okay and for me no on all everything "
    "أريد اريد أبي ابي أبغى ابغى ممكن من فضلك لو سمحت إلغاء الغاء ألغي الغي ألغ الغ احذف هذا هذه الموعد موعد موعدي الحجز حجز حجزي المعاينة الزيارة الآن الان لا".split()
)
CANCEL_ARABIC = re.compile(r"\b(?:[أاإ]لغ(?:اء|ي|ى|وا)?|احذف)\b")
CANCEL = re.compile(
    r"\b(cancel|remove|delete|drop|unbook|scrap|ditch|wipe)\b|\b[أاإ]لغ(?:اء|ي|ى|وا)?\b|احذف", re.I
)
BOOKS = re.compile(r"\b(book|reserve|schedule|arrange)\b|\b(?:ا|أ|ن|ت)?حجز", re.I)
REJECTS = re.compile(
    r"\b(?:forget|not|instead of|rather than|cancel|skip|drop|no|don'?t (?:book|want|like)|بدل(?:ا)? (?:من|عن)|احذف|[أاإ]لغ)\s+"
    r"(?:about\s+)?(?:the\s+|that\s+|a\s+|حجز\s+)?([\w-]+(?:\s+[\w-]+)?)", re.I
)
SWAP = re.compile(r"\b(instead|rather|switch|swap|change)\b|بدل", re.I)
MOVE = re.compile(r"\b(instead|back to|switch|move|change|reschedule|push|shift|make it|try)\b|غير|نقل", re.I)
CANCEL_SYSTEM = (
    "The user wants to cancel one or more of their car-viewing bookings. You are given their current bookings, "
    "each with an id. Return the ids of only the bookings they want to cancel. If they ask to replace one "
    "booking with another, cancel only the one being removed, not the replacement. If they say cancel all, "
    "return every id. If it is unclear, return an empty list."
)


def _select_cancellations(session, message, booked):
    listed = "\n".join(f"id={b['id']}: {b['car']} on {b['when']}" for b in booked)
    try:
        selection = structured(CancelSelection, CANCEL_SYSTEM, f"Bookings:\n{listed}\n\nUser: {message}")
    except LLMError as error:
        _fall_back(session, "cancellation", error)
        return _bookings_to_cancel(message, booked)
    return [b for b in booked if b["id"] in selection.ids] or _the_only_one(message, booked)


def _plan_manage_bookings(session, user_id, message):
    plan = {"intent": "manage_bookings", "listings": [], "bookings": [], "prefix": "", "context": None}
    booked = _user_bookings(user_id)
    if not booked:
        return plan | {"fallback": "You don't have any viewings booked yet. Would you like to book one?"}
    if not CANCEL.search(message):
        return plan | {"bookings": booked, "fallback": "Here are your current viewings:"}

    if LEAVES.search(message):
        return plan | {"bookings": booked, "fallback": "Nothing has been cancelled. Here are your current viewings:"}
    targets = [] if MAY_I.search(message) else _select_cancellations(session, message, booked)
    if not targets:
        options = "; ".join(f"{b['car']} on {b['when']}" for b in booked)
        if len(booked) == 1:
            return plan | {"bookings": booked, "fallback": f"You have one viewing, {options}. Say \"cancel it\" and I'll remove it."}
        return plan | {"bookings": booked,
                       "fallback": f"Which booking would you like to cancel? You have: {options}"}
    done = [t for t in targets if memory.cancel_booking(user_id, t["id"])]
    cancelled = "; ".join(f"{t['car']} on {t['when']}" for t in done)
    return plan | {"bookings": _user_bookings(user_id), "fallback": f"Done, I've cancelled: {cancelled}."}


def _is_browse_request(message):
    return any(
        cue in message.lower()
        for cue in ("show me", "find me", "search", "looking for", "do you have",
                    "browse", "what do you have", "other options", "something else")
    )


def _asked_in_vain(session, message, listing_id):
    said = [turn["content"].split("\n")[-1] for turn in session.history if turn["role"] == "assistant"][-2:]
    answers = _is_affirmative(message) or _is_negative(message) or _provides_slot(message)
    return len(said) == 2 and said[0] == said[1] and not answers and not _names_another_car(message, listing_id)


def _looks_like_new_search(message):
    if detect_make(message, known_makes()) or detect_model(message, known_models()):
        return True
    return _is_browse_request(message)


def _provides_slot(message):
    return bool(booking.find_date(message, booking.now_local().date()) or booking.find_time(message))


def _references_car(session, message):
    if detect_make(message, known_makes()) or detect_model(message, known_models()):
        return True
    text = message.lower()
    if session.last_results:
        for word in list(ORDINALS) + ["it", "that", "this", "one"]:
            if re.search(rf"\b{re.escape(word)}\b", text):
                return True
    return False


def _is_negative(message):
    text = message.strip().lower()
    return bool(re.search(
        r"\b(no|nope|nah|cancel|don'?t|stop(?! (?:asking|wasting|repeating|guessing))|never ?mind|scratch (that|it|the)|hold off|call (it|that|this|the \w+) off|"
        r"changed my mind|forget (it|that|the|about)|skip(ping)? (it|that|this|booking|the (booking|viewing|appointment|visit|car)))\b|not (yet|now|really)", text
    )) or bool(
        ARABIC_NO & set(re.findall(r"\w+", text))
    )


def _is_affirmative(message):
    text = message.strip().lower()
    if _is_negative(text) or UNSURE.search(text):
        return False
    if ASKS.search(text) and not YES & set(re.findall(r"[a-z']+", text)):
        return False
    if any(phrase in text for phrase in ["book it", "book already", "👍", "confirm", "go ahead", "go for it", "please book",
                                         "do it", "lock it in", "make it happen", "let's do", "lets do",
                                         "sounds good", "that's right", "thats right", "correct",
                                         "this is the one", "that's the one", "thats the one"]):
        return True
    if re.search(r"\b(what|which|when|where|why|price|cost|tell me|more about|details|how much)\b", text):
        return False
    if ARABIC_YES & set(re.findall(r"\w+", text)) or re.match(r"\W*(?:please |yes |ok |okay )?proceed\b", text):
        return True
    words = re.findall(r"[a-z']+", text)
    if set(words) & YES:
        return True
    polite = {"sure", "ok", "okay", "perfect", "great", "absolutely", "definitely", "please"}
    return len(words) <= SHORT_REPLY and bool(polite & set(words))


def _plan_booking(session, user_id, message):
    details = _extract_booking(session, message)
    pending = session.pending or {}
    profile = memory.get_profile(user_id)
    budget = details.budget_aed or pending.get("budget_aed") or profile.budget_aed
    stage = pending.get("stage")

    others = _other_cars(message, pending["listing_id"]) if pending.get("listing_id") else set()
    if others:
        stage, lid = None, next(iter(others)) if len(others) == 1 else None
    else:
        lid = (
            pending.get("listing_id") or _resolve_reference(session, message)
            or _shown_listing(session, details.listing_id)
        )
    requirements = details.requirements or pending.get("requirements")
    date, time = _slot(message, details, pending)
    name = profile.name or details.name or (_clean_name(message) if stage == "name" else None)
    if name and not profile.name:
        memory.update_user(user_id, name=name)

    prefix = _price_note(session, details.budget_aed)

    def ask(text, stage=None, **extra):
        session.pending = {
            "listing_id": lid, "budget_aed": budget, "requirements": requirements, "stage": stage,
            "date": date.isoformat() if date else None, "time": time.isoformat() if time else None,
        }
        return {"intent": "booking_lead", "listings": [], "prefix": prefix, "context": None, "fallback": text} | extra

    if lid is None:
        options = [get_listing(other) for other in sorted(others or _named_cars(message))[:MAX_RESULTS]]
        query = FilterQuery() if options else _extract_filter(session, message)
        if not options and query.has_filter:
            options = search_results(query)
        if len(options) == 1:
            lid = options[0].listing_id
        elif not options and not query.has_filter and len(session.last_results) == 1:
            lid = session.last_results[0]
        elif options:
            session.last_results = [option.listing_id for option in options]
            context = (
                "The user wants to book a viewing but has not chosen a specific car yet. "
                "Ask which of these listings they want to view, and do not confirm any booking yet.\n"
                + "\n".join(_listing_facts(option) for option in options)
            )
            return ask("Which of these would you like to view? " + _list_reply(options),
                       listings=options, context=context)
        else:
            return ask("I'd be glad to book a viewing, but I need to know which specific car. "
                       "Which make and model would you like to see, or shall I show you our inventory?")

    if stage == "confirm" and _is_negative(message) and not _restates(message, get_listing(lid)):
        session.pending = None
        return {"intent": "booking_lead", "listings": [], "prefix": prefix, "context": None,
                "fallback": f"No problem, I won't book that. {_alternatives(get_listing(lid))}"}

    session.last_results = [lid]
    listing = get_listing(lid)
    booked = next((b for b in memory.list_bookings(user_id) if b["listing_id"] == lid), None)
    if booked:
        current = booked["starts_at"].astimezone(booking.ZONE)
        if date or time:
            date, time = date or current.date(), time or current.time()
        if not (date or time) or (date, time) == (current.date(), current.time()):
            session.pending = None
            return {"intent": "booking_lead", "listings": [], "prefix": prefix, "context": None,
                    "fallback": f"You're already booked for the {_car_name(listing)} on {booking.describe(current)}, and "
                                "there is nothing else you need to do. To move it, give me a new day or time."}
    try:
        start = booking.resolve(date, time)
    except booking.SlotError as issue:
        return ask(str(issue))
    if not name:
        return ask("Sure. And whose name should I book this viewing under?", stage="name")
    if stage not in ("qualify", "confirm") and budget is None and not requirements:
        return ask("Before I confirm, what's your budget range and any must-have requirements "
                   "for our sales team? (or just say 'skip')", stage="qualify")

    when = booking.describe(start)
    agreed = pending.get("date") == date.isoformat() and pending.get("time") == time.isoformat()
    said_yes = _is_affirmative(message) and _matches_offer(message, listing, start) or _restates(message, listing, start)
    if not (stage == "confirm" and agreed and said_yes):
        if booked:
            question = f"Shall I move your {_car_name(listing)} viewing from {booking.describe(current)} to {when}?"
        else:
            question = f"Shall I book the {_car_name(listing)} for {when} under {name}?"
        return ask(f"{question} Just say yes to confirm.", stage="confirm", listings=[listing])

    try:
        memory.create_booking(user_id, lid, start, budget, requirements, instead_of=booked and booked["id"])
    except memory.SlotTaken as clash:
        time = None
        return ask(f"{clash} Could you pick a different time?")
    session.pending = None
    memory.add_liked(user_id, lid)
    return {"intent": "booking_lead", "listings": [], "prefix": prefix, "context": None,
            "fallback": f"You're booked for the {_car_name(listing)} on {when} under {name}. Our team will confirm "
                        "shortly. Is there anything else you'd like to know?"}


def _alternatives(listing):
    same_make = [other for other in all_listings() if other.make == listing.make and other.listing_id != listing.listing_id]
    if not same_make:
        return f"The {_car_name(listing)} is the only {_car_name(listing).split()[1]} in stock. Would another make do?"
    names = ", ".join(_car_name(other) for other in same_make[:MAX_RESULTS])
    return f"Other cars of that make: {names}. Would you like to see one, or something else?"


def _named_cars(message):
    query = parse_query(message)
    if not query.make and not query.model:
        return set()
    return {listing.listing_id for listing in search_results(query, limit=len(all_listings()))}


def _without_rejected(message):
    return REJECTS.sub(lambda match: " " if _named_cars(match.group(1)) else match.group(0), message)


def _other_cars(message, listing_id):
    wanted = _without_rejected(message)
    named, current = _named_cars(wanted), get_listing(listing_id)
    if wanted != message and not named:
        return set()
    if listing_id not in named:
        return named or _other_years(message, listing_id)
    others = {lid for lid in named if get_listing(lid).make != current.make}
    return others if len(others) == 1 and (_is_negative(message) or SWAP.search(message)) else set()


def _names_another_car(message, listing_id):
    return bool(_other_cars(message, listing_id))


def _matches_offer(message, listing, start):
    years = {int(year) for year in re.findall(r"\b(?:19[89]\d|20[0-4]\d)\b", message)}
    makes = {get_listing(lid).make for lid in _named_cars(message)}
    return (
        set(booking.find_times(message)) <= {start.time()}
        and set(booking.find_weekdays(message)) <= {start.weekday()}
        and years <= {listing.year, start.year}
        and makes <= {listing.make}
    )


def _restates(message, listing, start=None):
    wanted = _without_rejected(message)
    times, days = set(booking.find_times(wanted)), set(booking.find_weekdays(wanted))
    return (
        bool(BOOKS.search(wanted)) and not _is_negative(wanted) and not UNSURE.search(wanted)
        and "?" not in message and "؟" not in message
        and {get_listing(lid).make for lid in _named_cars(wanted)} == {listing.make}
        and len(times) == 1 and len(days) == 1
        and (start is None or _matches_offer(wanted, listing, start))
    )


def _shown_listing(session, listing_id):
    return listing_id if listing_id in session.last_results else None


def _slot(message, details, pending):
    today = booking.now_local().date()
    earlier = datetime.date.fromisoformat(pending["date"]) if pending.get("date") else None
    date = booking.find_date(message, today, earlier) or booking.find_date(details.day or "", today) or earlier
    time = booking.find_time(message) or booking.find_time(details.time or "")
    if time is None and pending.get("time"):
        time = datetime.time.fromisoformat(pending["time"])
    return date, time


def _describe(listing):
    if listing is None:
        return "I don't have that car on hand anymore. Would you like to see other options?"
    bits = [f"The {_full_name(listing)}"]
    if listing.color:
        bits.append(f"is {listing.color}")
    if listing.mileage_km is not None:
        bits.append(f"has {listing.mileage_km:,} km")
    if listing.body_type:
        bits.append(f"is a {listing.body_type}")
    sentence = bits[0] + (" " + ", ".join(bits[1:]) if len(bits) > 1 else "") + "."
    if listing.mileage_km is None:
        sentence += " I don't have the mileage listed for this one."
    return sentence


def _list_reply(results):
    lines = ["Here's what I found:"]
    for l in results:
        extra = []
        if l.color:
            extra.append(l.color)
        if l.mileage_km is not None:
            extra.append(f"{l.mileage_km:,} km")
        tail = f" ({', '.join(extra)})" if extra else ""
        lines.append(f"- {_full_name(l)}{tail}")
    lines.append("\nWould you like more detail on any of these, or to book a viewing?")
    return "\n".join(lines)
