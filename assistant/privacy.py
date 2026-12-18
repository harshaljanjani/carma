import re

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
CANDIDATE = re.compile(r"(?<![\w.,])(?:\+|00)?\(?\d[\d\s\-().]{6,17}\d(?!\w)")
MASK = "[phone removed]"


def _is_phone(text):
    digits = re.sub(r"\D", "", text)
    if text.lstrip().startswith("+") or digits.startswith(("00", "971")):
        return 9 <= len(digits) <= 15
    if digits.startswith("0"):
        return 9 <= len(digits) <= 10
    return bool(re.fullmatch(r"5[024568]\d{7}|[68]00\d{4,6}", digits))


def mask_phones(text):
    if not text:
        return text
    return CANDIDATE.sub(lambda m: MASK if _is_phone(m.group(0)) else m.group(0), text.translate(ARABIC_DIGITS))
