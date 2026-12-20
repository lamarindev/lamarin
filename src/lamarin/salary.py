"""Salary text into one comparable number: rupiah per month.

Boards write the same money five ways ("Rp 8-12 jt", "IDR 7,000,000 - 9,500,000",
"$2,000/month"). Everything lands here as an integer so filters and comparisons stop
guessing. Unknown stays 0, never a made up number.
"""

from __future__ import annotations

import re

RANGE = re.compile(
    r"(?:rp|idr|usd|sgd|myr|eur|\$)?\s*\.?\s*"
    r"(\d[\d.,]*)\s*(?:juta|jt|m)?\s*(?:-|–|s/d|sampai|to)\s*"
    r"(?:rp|idr|usd|sgd|myr|eur|\$)?\s*\.?\s*(\d[\d.,]*)\s*(juta|jt|m)?",
    re.I,
)
AMOUNT = re.compile(
    r"(rp|idr|usd|sgd|myr|eur|\$)?\s*\.?\s*(\d[\d.,]*)\s*(juta|jt|rb|ribu|k|m\b)?",
    re.I,
)
CURRENCY = (
    ("usd", 16_000.0),
    ("$", 16_000.0),
    ("sgd", 12_000.0),
    ("myr", 3_600.0),
    ("eur", 17_500.0),
)

PERIOD_MONTH = (
    ("tahun", 1 / 12),
    ("year", 1 / 12),
    ("annum", 1 / 12),
    ("bulan", 1.0),
    ("month", 1.0),
    ("bln", 1.0),
    ("minggu", 4.33),
    ("week", 4.33),
    ("hari", 22.0),
    ("day", 22.0),
    ("jam", 160.0),
    ("hour", 160.0),
)


def _number(raw: str) -> float:
    text = raw.strip().rstrip(".,")
    if not text:
        return 0.0
    if "," in text and "." in text:
        # 1,234,567.00 or 1.234.567,00: the last separator is the decimal mark
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif text.count(".") > 1:
        text = text.replace(".", "")
    elif text.count(",") > 1:
        text = text.replace(",", "")
    elif "." in text:
        head, _, tail = text.rpartition(".")
        # 150.000 is one hundred fifty thousand, 9.5 is nine and a half
        text = head + tail if len(tail) == 3 else text
    elif "," in text:
        head, _, tail = text.rpartition(",")
        text = head + tail if len(tail) == 3 else head + "." + tail
    try:
        return float(text)
    except ValueError:
        return 0.0


def _multiplier(unit: str) -> float:
    unit = (unit or "").strip().lower()
    if unit in ("juta", "jt"):
        return 1_000_000.0
    if unit in ("rb", "ribu", "k"):
        return 1_000.0
    if unit == "m":
        return 1_000_000.0
    return 1.0


def _period(text: str) -> float:
    low = text.lower()
    for word, factor in PERIOD_MONTH:
        if word in low:
            return factor
    return 1.0


def _currency(text: str) -> float:
    low = text.lower()
    for word, rate in CURRENCY:
        if word in low:
            return rate
    return 1.0


def parse_monthly(text: str | None) -> int:
    """Monthly rupiah, or 0 when the string does not carry a real figure."""
    if not text:
        return 0
    low = text.lower()
    if any(word in low for word in ("kompetitif", "competitive", "negotiable", "dinegosiasi")):
        return 0
    factor = _period(low)
    rate = _currency(low)
    match = RANGE.search(low)
    if match:
        low_value = _number(match.group(1)) * _multiplier(match.group(3) or "juta")
        # a range without a unit only makes sense in millions ("8-12 juta" already has it)
        if not match.group(3):
            low_value = _number(match.group(1))
            if low_value >= 1_000_000:
                pass
            elif low_value < 1_000:
                low_value *= 1_000_000
        value = low_value * rate * factor
        return int(round(value)) if value >= 1 else 0
    match = AMOUNT.search(low)
    if not match:
        return 0
    raw = _number(match.group(2))
    unit = match.group(3) or ""
    currency_token = (match.group(1) or "").lower()
    foreign = bool(currency_token and currency_token != "rp" and currency_token != "idr") or (
        "$" in low and rate != 1.0
    )
    value = raw * _multiplier(unit)
    if not unit:
        if foreign:
            value = raw
        elif raw >= 100_000:
            value = raw
        elif raw >= 1_000:
            value = raw * 1_000_000  # "9.000" in a rupiah field is 9 million
        else:
            return 0
    value *= rate * factor
    # a salary under 300k a month in Indonesia is a scam or a typo, not a salary
    if value < 300_000 or value > 2_000_000_000:
        return 0
    return int(round(value))


def format_monthly(value: int) -> str:
    if not value:
        return ""
    if value >= 1_000_000:
        millions = value / 1_000_000
        shown = f"{millions:.1f}".rstrip("0").rstrip(".")
        return f"Rp {shown} jt/month"
    return f"Rp {value:,}/month"
