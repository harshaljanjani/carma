import re
from functools import lru_cache

from .config import LISTING_WORDS

PHRASE_END = re.compile(r"[;\n]+|,\s+|\.\s+|\.$")
WORD = re.compile(r"[^\s,;:()|/&+]+")
CODE = re.compile(r"\d[\d,.]*[a-z°\"%]{0,4}|[a-z]{1,4}-?\d{1,4}[a-z]{0,3}|\d{1,2}x\d{1,2}|\d{1,2}matic|[a-z]{1,2}")
LARGE_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+|\d{4,}(?! ?cc)")
YEARS = range(1980, 2036)


@lru_cache(maxsize=1)
def listing_words():
    return set(LISTING_WORDS.read_text().split())


def _known(word, names):
    if word in names:
        return True
    return all(part in listing_words() or CODE.fullmatch(part) for part in word.split("-"))


def vetted(summary, names, numbers=()):
    kept, dropped = [], []
    allowed = {int(number) for number in numbers if number is not None} | set(YEARS)
    for phrase in PHRASE_END.split(summary or ""):
        phrase = phrase.strip(" .*-•")
        words = [word.strip(".'\"!") for word in WORD.findall(phrase.lower())]
        large = {int(number.replace(",", "")) for number in LARGE_NUMBER.findall(phrase.lower())}
        unknown = [word for word in words if word and not _known(word, names)]
        if unknown or not words or not large <= allowed:
            if phrase:
                dropped.append(phrase)
        else:
            kept.append(phrase)
    return ", ".join(kept) + "." if kept else "", dropped
