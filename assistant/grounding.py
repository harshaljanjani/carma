import re

from .vocab import find_colors

NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
THOUSANDS = re.compile(r"(\d+)\s?k\b", re.I)
SMALLEST_CHECKED = 100
SENTENCE_END = re.compile(r"(?<=[.!?؟])\s+|\n+")
PROMISE = re.compile(
    r"\b(?:you(?:'re| are) (?:all )?(?:booked|set)|i(?:'ve| have) (?:booked|scheduled|confirmed|arranged)|"
    r"i(?:'ll| will) (?:now |go ahead and |proceed to )?(?:book|schedule|arrange|confirm)|"
    r"(?:viewing|booking|appointment) (?:is|has been) (?:now )?(?:booked|confirmed|scheduled)|"
    r"(?:viewing|booking|appointment)\b[^.!?]{0,60}\b(?:remains|is still|stays) (?:booked|on|set|confirmed|scheduled)|"
    r"proceed to book|team will (?:contact|confirm|reach))"
    r"|س(?:أقوم|اقوم|نقوم)\s+ب(?:حجز|ترتيب|تأكيد|جدولة)|س(?:أحجز|احجز|نحجز|أرتب|نرتب|أؤكد)"
    r"|\b(?:سيتم|تم)\s+(?:حجز|تأكيد|ترتيب|جدولة)|(?:حجزت|رتبت|أكدت)\s+لك|(?:موعدك|حجزك|زيارتك)\s+(?:محجوز|مؤكد)",
    re.I,
)


CONTACT = re.compile(
    r"https?://|www\.|\b[a-z0-9-]+\.(?!\d)[a-z]{2,}(?:/\S*)?\b(?<!e\.g)(?<!i\.e)|\S+@\S+|\+?\d[\d ()-]{7,}\d", re.I
)


def _numbers(text):
    found = set()
    for match in NUMBER.findall(THOUSANDS.sub(r"\g<1>000", text)):
        plain = match.replace(",", "")
        if plain.replace(".", "", 1).isdigit() and float(plain) >= SMALLEST_CHECKED:
            found.add(float(plain))
    return found


def unsupported(reply, facts):
    numbers = [f"{number:,.0f}" for number in sorted(_numbers(reply) - _numbers(facts))]
    colors = [color for color in find_colors(reply) if color not in find_colors(facts)]
    return numbers + colors


def promises_booking(text):
    return bool(PROMISE.search(text))


def denies_stock(text, makes):
    named = "|".join(re.escape(make) for make in makes)
    return bool(named) and bool(re.search(
        rf"\b(?:(?:don't|do not|doesn't|does not) (?:currently |actually )?(?:have|stock|carry|list|include) "
        rf"(?:a |an |any )|(?:there (?:is|are)|have) no )(?:{named})s?\b"
        r"(?=\W*(?:$|listings?\b|listed|cars?\b|vehicles?\b|models?\b|available|in\b|right|at\b|,|\.|!))"
        r"(?!\W*(?:listings?|cars?|vehicles?|models?)?\W*(?:from|after|before|under|with|newer|older|below|that)\b)",
        text.replace("’", "'"), re.I,
    ))


def checked(chunks, facts, makes=()):
    waiting = ""
    for chunk in chunks:
        waiting += chunk
        end = SENTENCE_END.search(waiting)
        while end:
            yield _verdict(waiting[: end.end()], facts, makes)
            waiting = waiting[end.end() :]
            end = SENTENCE_END.search(waiting)
    if waiting.strip():
        yield _verdict(waiting, facts, makes)


def _verdict(sentence, facts, makes):
    if denies_stock(sentence, makes):
        return sentence, "says a stocked make is not in stock"
    if CONTACT.search(sentence):
        return sentence, "gives a link or a phone number"
    if promises_booking(sentence):
        return sentence, "promises a booking"
    wrong = unsupported(sentence, facts)
    return sentence, f"not in the facts: {', '.join(wrong)}" if wrong else None
