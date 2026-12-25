"""Exact conversion of mL, cL, dL and L volume notations to integer millilitres."""

import re
import unicodedata
from decimal import Decimal, InvalidOperation

UNIT_ALIASES = {
    "ml": "ml",
    "milliliter": "ml",
    "milliliters": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "밀리리터": "ml",
    "cl": "cl",
    "centiliter": "cl",
    "centiliters": "cl",
    "centilitre": "cl",
    "centilitres": "cl",
    "센티리터": "cl",
    "dl": "dl",
    "deciliter": "dl",
    "deciliters": "dl",
    "decilitre": "dl",
    "decilitres": "dl",
    "데시리터": "dl",
    "l": "l",
    "ltr": "l",
    "ltrs": "l",
    "liter": "l",
    "liters": "l",
    "litre": "l",
    "litres": "l",
    "리터": "l",
}
FACTORS = {"ml": 1, "cl": 10, "dl": 100, "l": 1000}
_UNIT_PATTERN = "|".join(sorted((re.escape(k) for k in UNIT_ALIASES), key=len, reverse=True))
_NUM = r"[0-9]{1,6}(?:[.,][0-9]{1,4})?"
TOKEN_RE = re.compile(
    rf"(?<![A-Za-z0-9_.,/#])({_NUM})\s*({_UNIT_PATTERN})(?![A-Za-z가-힣])",
    re.IGNORECASE,
)
TRAILING_RE = re.compile(
    rf"(?<![A-Za-z0-9_.,/#])({_NUM})\s*({_UNIT_PATTERN})$",
    re.IGNORECASE,
)
LEADING_RE = re.compile(
    rf"^\s*({_NUM})\s*({_UNIT_PATTERN})(?=\s|$|[^A-Za-z0-9가-힣])",
    re.IGNORECASE,
)
_MULTIPACK_RE = re.compile(
    r"(?:\b\d+\s*[x×*]\s*\d|\d\s*(?:ml|cl|dl|l|ltrs?|liters?|litres?|리터|센티리터|밀리리터)\s*[x×*]\s*\d|\b\d+\s*(?:pack|병|캔|입|개입)\b|\+)",
    re.IGNORECASE,
)
_REMAINDER_RE = re.compile(
    r"^(?:\s|[()\[\]/·-]|(?<![A-Za-z가-힣])[e℮](?![A-Za-z가-힣]))*$",
    re.IGNORECASE,
)


def _norm(text):
    return unicodedata.normalize("NFKC", text)


def to_ml(raw_digits, raw_unit):
    """Convert (digits, unit) to an exact integer in 1..100000 mL, or None if fractional/invalid."""
    unit = UNIT_ALIASES.get(_norm(str(raw_unit)).strip().lower())
    if not unit:
        return None
    text = _norm(str(raw_digits)).strip()
    if unit == "ml":
        if "," in text or "." in text:
            if re.fullmatch(r"[1-9][0-9]{0,2}[.,][0-9]{3}", text):
                value = Decimal(re.sub(r"[.,]", "", text))
            elif re.fullmatch(r"[1-9][0-9]{0,5}[.,]0{1,2}", text):
                value = Decimal(re.split(r"[.,]", text)[0])
            else:
                return None
        elif re.fullmatch(r"[0-9]{1,6}", text):
            value = Decimal(text)
        else:
            return None
    else:
        normalized = text.replace(",", ".")
        if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,4})?", normalized):
            return None
        try:
            value = Decimal(normalized) * FACTORS[unit]
        except InvalidOperation:
            return None
    if not value.is_finite() or value != int(value):
        return None
    ml = int(value)
    return ml if 1 <= ml <= 100_000 else None


def parse_trailing_volume(text):
    """Match a volume suffix at the end of a NFKC-normalized product name."""
    normed = _norm(text).strip()
    found = TRAILING_RE.search(normed)
    if not found:
        return None
    return to_ml(found[1], found[2]), found.start(), normed


def parse_single_volume(text):
    """Parse one bottle's volume string. Reject prose, multipacks or conflicting dual volumes."""
    if not isinstance(text, str):
        return None
    normed = _norm(text).strip()
    if not normed or _MULTIPACK_RE.search(normed):
        return None
    matches = list(TOKEN_RE.finditer(normed))
    if not matches or not _REMAINDER_RE.fullmatch(TOKEN_RE.sub(" ", normed)):
        return None
    values = set()
    for match in matches:
        ml = to_ml(match[1], match[2])
        if ml is None:
            return None
        values.add(ml)
    return values.pop() if len(values) == 1 else None


def has_volume_line(lines, expected_ml):
    found = [ml for line in lines if (ml := parse_single_volume(line)) is not None]
    return bool(found) and all(v == expected_ml for v in found)


def extract_row_ml(row):
    """Extract exact integer mL from ml, volume, cl, dl or l, requiring agreement when combined."""
    if not isinstance(row, dict):
        raise TypeError("객체")
    found = {}
    if "ml" in row and row["ml"] is not None:
        v = row["ml"]
        if type(v) is not int or not 1 <= v <= 100_000:
            raise ValueError("ml")
        found["ml"] = v
    if "volume" in row and row["volume"] not in (None, ""):
        raw = row["volume"]
        if not isinstance(raw, str) or len(raw) > 60:
            raise ValueError("volume")
        parsed = parse_single_volume(raw)
        if parsed is None:
            raise ValueError("volume")
        found["volume"] = parsed
    for unit_field in ("cl", "dl", "l"):
        if unit_field in row and row[unit_field] not in (None, ""):
            raw = row[unit_field]
            if isinstance(raw, bool) or not isinstance(raw, (int, float, str, Decimal)) or len(str(raw)) > 20:
                raise ValueError(unit_field)
            parsed = to_ml(str(raw), unit_field)
            if parsed is None:
                raise ValueError(unit_field)
            found[unit_field] = parsed
    if not found:
        raise ValueError("ml")
    distinct = set(found.values())
    if len(distinct) != 1:
        bad = next(k for k in ("volume", "cl", "dl", "l", "ml") if k in found)
        raise ValueError(bad)
    return distinct.pop()


def leading_volume_ml(text):
    normed = _norm(text)
    found = LEADING_RE.search(normed)
    return to_ml(found[1], found[2]) if found else None


def has_labeled_volume(text, label, expected_ml):
    normed = _norm(text)
    pattern = re.compile(
        rf"{re.escape(_norm(label))}\s*:?\s*({_NUM})\s*({_UNIT_PATTERN})(?![A-Za-z가-힣])",
        re.IGNORECASE,
    )
    found = [to_ml(m[1], m[2]) for m in pattern.finditer(normed)]
    return bool(found) and all(v == expected_ml for v in found)


def matches_slash_spec(line, expected_ml, strength_text):
    left, sep, right = _norm(line).partition("/")
    return bool(sep) and right.strip() == strength_text and parse_single_volume(left) == expected_ml


def format_dutch_ltr(ml):
    litres = Decimal(ml) / Decimal(1000)
    if ml % 10 == 0:
        return f"{litres:.2f}".replace(".", ",") + " ltr"
    return format(litres.normalize(), "f").replace(".", ",") + " ltr"
