import re
from pathlib import Path

DOMAIN_STOPWORDS = {
    "car", "cars", "vehicle", "vehicles", "used", "sale", "sell", "selling", "buy",
    "want", "wanted", "looking", "show", "find", "get", "need", "please", "like",
    "dealer", "dealership", "showroom", "contact", "call", "whatsapp", "price",
    "offer", "deal", "gcc", "spec", "specs", "km", "kms", "aed", "condition",
    "available", "service", "warranty", "us", "our", "we", "al",
    "inventory", "see", "options", "option", "best", "selection", "browse",
    "stuff", "thing", "things", "something", "anything", "list",
}

STOPWORDS = DOMAIN_STOPWORDS | set(Path(__file__).with_name("stopwords.txt").read_text(encoding="utf-8").splitlines())


def tokens(text):
    return [
        t
        for t in re.findall(r"[^\W_]+", str(text).lower(), re.UNICODE)
        if t not in STOPWORDS and len(t) > 1
    ]
