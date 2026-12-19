import re

from .data import all_listings
from .matching import detect_makes, detect_models
from .schemas import FilterQuery
from .text import tokens
from .vocab import find_bodies, find_colors

NEGATION = re.compile(
    r"\b(?:(?:anything|everything|any\s+\w+|all)\s+(?:but|except)|except(?:\s+for)?|excluding|other\s+than|"
    r"apart\s+from|besides|without|don'?t\s+want|do\s+not\s+want|not|"
    r"no(?!\s+(?:more|less|later|earlier|older|newer)\b))\b",
    re.I,
)
CLAUSE_END = re.compile(r"[,;.!?]|\b(?:but|show|give|find|instead|only|just|under|over|after|before|with|from)\b", re.I)

YEAR = r"(19[5-9]\d|20[0-4]\d)"
KM = r"(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:kms?|kilomet\w*)\b"

BETWEEN = re.compile(rf"\b(?:between|from)?\s*{YEAR}\s*(?:and|to|-|–|until|till)\s*{YEAR}\b", re.I)
YEAR_RULES = [
    (re.compile(rf"\b(?:after|newer\s+than|later\s+than|younger\s+than|above|over)\s+{YEAR}\b", re.I), "min", 1),
    (re.compile(rf"\b(?:since|from|at\s+least|starting)\s+{YEAR}\b", re.I), "min", 0),
    (re.compile(rf"\b{YEAR}\s*(?:or|and)\s+(?:newer|later|above|up|onwards?)\b", re.I), "min", 0),
    (re.compile(rf"\b{YEAR}\s*(?:\+|onwards?\b)", re.I), "min", 0),
    (re.compile(rf"\b(?:before|older\s+than|earlier\s+than|prior\s+to|below|under)\s+{YEAR}\b", re.I), "max", -1),
    (re.compile(rf"\b(?:up\s+to|until|no\s+(?:later|newer)\s+than)\s+{YEAR}\b", re.I), "max", 0),
    (re.compile(rf"\b{YEAR}\s*(?:or|and)\s+(?:older|earlier|below)\b", re.I), "max", 0),
]
MILEAGE_MAX = re.compile(
    rf"\b(?:under|below|less\s+than|max(?:imum)?|up\s+to|within|no\s+more\s+than|at\s+most|fewer\s+than)\s+{KM}",
    re.I,
)
MONEY = re.compile(
    r"(?:\b(?:aed|dhs?|usd|budget(?:\s+(?:of|is|around))?)|\$)\s*\d[\d,.]*\s*k?\b|\b\d[\d,.]*\s*k?\s*(?:aed|dhs?|usd|dollars?)\b",
    re.I,
)


def known_makes():
    return {listing.make for listing in all_listings()}


def known_models():
    return {listing.model for listing in all_listings()}


def split_negation(message):
    wanted, unwanted, position = [], [], 0
    match = NEGATION.search(message)
    while match:
        wanted.append(message[position : match.start()])
        rest = match.end()
        end = CLAUSE_END.search(message, rest)
        stop = end.start() if end else len(message)
        unwanted.append(message[rest:stop])
        position = max(stop, rest)
        match = NEGATION.search(message, position)
    wanted.append(message[position:])
    return " ".join(wanted), " ".join(unwanted)


def parse_years(text):
    match = BETWEEN.search(text)
    if match:
        low, high = sorted((int(match.group(1)), int(match.group(2))))
        return low, high
    low = high = None
    for pattern, side, offset in YEAR_RULES:
        match = pattern.search(text)
        if match:
            year = int(match.group(1)) + offset
            if side == "min" and low is None:
                low = year
            elif side == "max" and high is None:
                high = year
    if low is None and high is None:
        years = [int(y) for y in re.findall(rf"\b{YEAR}\b", text)]
        if years:
            return min(years), max(years)
    return low, high


def parse_mileage(text):
    match = MILEAGE_MAX.search(text)
    if not match:
        return None
    value = float(match.group(1).replace(",", ""))
    return int(value * 1000 if match.group(2) else value)


def parse_query(message):
    wanted, unwanted = split_negation(message)
    numeric = re.sub(KM, " ", MONEY.sub(" ", wanted), flags=re.I)
    year_min, year_max = parse_years(numeric)
    makes, models = known_makes(), known_models()
    return FilterQuery(
        make=detect_makes(wanted, makes),
        model=[m for m in detect_models(wanted, models) if m not in makes],
        color=find_colors(wanted),
        body_type=find_bodies(wanted),
        exclude_make=detect_makes(unwanted, makes),
        exclude_model=[m for m in detect_models(unwanted, models) if m not in makes],
        exclude_color=find_colors(unwanted),
        exclude_body_type=find_bodies(unwanted),
        year_min=year_min,
        year_max=year_max,
        mileage_max=parse_mileage(wanted),
        keywords=[word for word in tokens(numeric) if not word.isdigit()],
    )
