import re

from rapidfuzz import fuzz, process

MAKE_ALIASES = {
    "vw": "volkswagen", "volks": "volkswagen", "volkswagon": "volkswagen",
    "chevy": "chevrolet", "chev": "chevrolet",
    "merc": "mercedes-benz", "mercedes": "mercedes-benz", "benz": "mercedes-benz",
    "mercedes benz": "mercedes-benz",
    "beemer": "bmw", "bimmer": "bmw",
    "range rover": "land rover", "rangerover": "land rover", "landrover": "land rover",
    "land-rover": "land rover", "rover": "land rover",
    "rolls": "rolls-royce", "roller": "rolls-royce", "rolls royce": "rolls-royce",
    "aston": "aston martin", "lambo": "lamborghini", "mitsu": "mitsubishi",
    "mini cooper": "mini", "vette": "chevrolet", "landy": "land rover",
    "أستون مارتن": "aston martin", "أودي": "audi", "اودي": "audi", "بنتلي": "bentley", "بي ام دبليو": "bmw",
    "شيفروليه": "chevrolet", "شفروليه": "chevrolet", "دودج": "dodge", "فيراري": "ferrari", "فورد": "ford",
    "جينيسيس": "genesis", "همر": "hummer", "هيونداي": "hyundai", "إنفينيتي": "infiniti", "انفينيتي": "infiniti",
    "جاكوار": "jaguar", "جاغوار": "jaguar", "جيب": "jeep", "كيا": "kia", "لامبورغيني": "lamborghini",
    "لاند روفر": "land rover", "رنج روفر": "land rover", "لكزس": "lexus", "لينكولن": "lincoln",
    "مازيراتي": "maserati", "لوكسوس": "lexus", "ليكزس": "lexus", "ليكسز": "lexus", "لكسز": "lexus",
    "ليكسوس": "lexus", "هامر": "hummer", "مكلارين": "mclaren", "اوبل": "opel", "فولكس": "volkswagen", "مازدا": "mazda", "ماكلارين": "mclaren", "مرسيدس": "mercedes-benz", "ميني": "mini",
    "ميتسوبيشي": "mitsubishi", "نيسان": "nissan", "أوبل": "opel", "بيجو": "peugeot", "بورش": "porsche",
    "رينو": "renault", "رولز رويس": "rolls-royce", "تويوتا": "toyota", "فولكس واجن": "volkswagen", "فولفو": "volvo",
}

MAKE_THRESHOLD = 82
MODEL_THRESHOLD = 85


def _norm(value):
    return re.sub(r"\s+", " ", str(value).strip().lower())


def canonical_make(query, known_makes):
    if not query:
        return None
    q = _norm(query)
    if q in known_makes:
        return q
    alias = MAKE_ALIASES.get(q)
    if alias and alias in known_makes:
        return alias
    match = process.extractOne(q, list(known_makes), scorer=fuzz.WRatio)
    if match and match[1] >= MAKE_THRESHOLD:
        return match[0]
    return None


def canonical_model(query, known_models):
    if not query:
        return None
    q = _norm(query)
    if q in known_models:
        return q
    match = process.extractOne(q, list(known_models), scorer=fuzz.WRatio)
    if match and match[1] >= MODEL_THRESHOLD:
        return match[0]
    return None


def _find_all(text, phrases):
    found = []
    for phrase in sorted(phrases, key=len, reverse=True):
        pattern = rf"(?<!\w){re.escape(phrase)}s?(?!\w)"
        match = re.search(pattern, text)
        if match:
            found.append((match.start(), phrases[phrase]))
            text = re.sub(pattern, lambda m: " " * len(m.group(0)), text)
    return list(dict.fromkeys(value for _, value in sorted(found)))


ARABIC_THE = re.compile(r"\b(?:وال|بال|لل|ال)(?=\w{3})")


def detect_makes(text, known_makes):
    text = ARABIC_THE.sub("", text)
    phrases = {make: make for make in known_makes}
    for alias, canonical in MAKE_ALIASES.items():
        if canonical in known_makes:
            phrases.setdefault(alias, canonical)
    return _find_all(_norm(text), phrases)


def detect_models(text, known_models):
    phrases = {}
    for model in known_models:
        if len(model) < 2 or model == "other":
            continue
        for variant in (model, model.replace("-", " "), model.replace(" ", "-")):
            phrases.setdefault(variant, model)
    return _find_all(_norm(text), phrases)


def detect_make(text, known_makes):
    return next(iter(detect_makes(text, known_makes)), None)


def detect_model(text, known_models):
    return next(iter(detect_models(text, known_models)), None)
