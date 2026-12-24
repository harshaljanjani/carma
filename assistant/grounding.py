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
    r"proceed to book|team will (?:contact|confirm|reach))",
    re.I,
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


def checked(chunks, facts):
    waiting = ""
    for chunk in chunks:
        waiting += chunk
        end = SENTENCE_END.search(waiting)
        while end:
            yield _verdict(waiting[: end.end()], facts)
            waiting = waiting[end.end() :]
            end = SENTENCE_END.search(waiting)
    if waiting.strip():
        yield _verdict(waiting, facts)


def _verdict(sentence, facts):
    if promises_booking(sentence):
        return sentence, "promises a booking"
    wrong = unsupported(sentence, facts)
    return sentence, f"not in the facts: {', '.join(wrong)}" if wrong else None
