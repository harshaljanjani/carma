import re

from .data import all_listings
from .matching import detect_makes, detect_models
from .schemas import FilterQuery
from .text import tokens
from .vocab import find_bodies, find_colors

NOTHING_BUT = re.compile(r"\bnothing\s+(?:else\s+)?(?:but|except(?:\s+for)?|other\s+than|than)\b", re.I)
NEGATION = re.compile(
    r"\b(?:(?:anything|everything|any\s+\w+|all)\s+(?:but|except)|except(?:\s+for)?|excluding|other\s+than|"
    r"apart\s+from|besides|without|nothing|avoid|hate(?!\s+to\b)|dislike|neither|nor|don'?t\s+want|(?:is|are|was|were)n'?t|do\s+not\s+want|not|"
    r"no(?!\s+(?:more|less|later|earlier|older|newer)\b))\b",
    re.I,
)
CLAUSE_END = re.compile(r"[,;.!?]|\b(?:but|show|give|find|instead|only|just|under|over|after|before|with|from)\b", re.I)

YEAR = r"(19[5-9]\d|20[0-4]\d)"
KM = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand)?\s*(?:kms?|kilomet\w*)\b"
NOT_ENGLISH = re.compile(r"[\u0600-\u06ff]")
ARABIC_NOT = re.compile(r"\b(?:و?غير|ما|عدا|إلا|الا|ليس|ليست|بدون|مو|مب|مش|لا)\b")
BLANKS = {"", "any", "all", "none", "null", "unknown", "n/a", "other", "car", "cars"}
BRING_OR_SUV = re.compile(r"\bجيب\b")
DISTANCE = re.compile(r"\d\s*kms?\b|\bkms?\b|kilomet|mile|driven|clock|odometer|\bdone\b", re.I)
ZERO_KM = re.compile(r"\b(?:zero|0)\s*(?:kms?|kilomet\w*)\b", re.I)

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
    message = NOTHING_BUT.sub("only", message)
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
    if ZERO_KM.search(text):
        return 0
    match = MILEAGE_MAX.search(text)
    if not match:
        return None
    value = float(match.group(1).replace(",", ""))
    return int(value * 1000 if match.group(2) else value)


def _without_amounts(text):
    return re.sub(KM, " ", MONEY.sub(" ", text), flags=re.I)


def _merge(first, second):
    return list(dict.fromkeys([*first, *second]))


def _with_arabic_names(query, message):
    sure = "jeep" in query.make or len(message.split()) <= 2
    named = detect_makes(message if sure else BRING_OR_SUV.sub(" ", message), known_makes())
    if not named or ARABIC_NOT.search(message) or query.exclude_make:
        return query
    return query.model_copy(update={"make": named if len(named) >= len(query.make) else _merge(named, query.make)})


def _without_blanks(query):
    return query.model_copy(update={
        field: [value for value in getattr(query, field) if value.strip().lower() not in BLANKS]
        for field in ("make", "model", "color", "body_type", "keywords")
    })


def with_rules(query, message):
    query = _without_blanks(query)
    if NOT_ENGLISH.search(message):
        return _with_arabic_names(query, message)
    rules = parse_query(message)
    changes = {}
    phrase = rules.year_min != rules.year_max
    silent = query.year_min is None and query.year_max is None
    if phrase or (silent and rules.year_min is not None):
        changes.update(year_min=rules.year_min, year_max=rules.year_max)
    if rules.mileage_max is not None or not DISTANCE.search(message):
        changes["mileage_max"] = rules.mileage_max
    for field in ("make", "model", "color", "body_type"):
        wanted, unwanted = getattr(rules, field), getattr(rules, f"exclude_{field}")
        if not wanted and not unwanted:
            continue
        guessed = [value for value in getattr(query, field) if not any(name in value.lower() for name in unwanted)]
        avoided = [value for value in getattr(query, f"exclude_{field}") if value.lower() not in wanted]
        changes[field] = [value for value in _merge(wanted, guessed) if value not in avoided]
        changes[f"exclude_{field}"] = _merge(unwanted, avoided)
    if rules.model:
        changes.update(make=rules.make, model=rules.model)
    return query.model_copy(update=changes)


def parse_query(message):
    wanted, unwanted = split_negation(message)
    numeric = _without_amounts(wanted)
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
