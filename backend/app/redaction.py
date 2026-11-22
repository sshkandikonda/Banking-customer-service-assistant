"""Masking (Step 9) and PII redaction (Step 10).

mask() runs on every customer message before it is stored or sent to any model.
It removes values the assistant never needs: full card numbers, long account or
document numbers, and secrets such as an OTP or CVV.

redact() runs before text reaches the third-party model. It also removes the
values the self-hosted model is allowed to see: names, amounts, emails, phone
numbers, and internal references.
"""

import re

_DIGIT_RUN = re.compile(r"(?<![\w])\d(?:[ -]?\d){8,18}(?![\w])")
_SECRET = re.compile(r"\b(otp|cvv|cvc|pin|password|passcode|mpin)\b(\s*(?:is|:|=|-)?\s*)(\S+)", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_AMOUNT = re.compile(
    r"(?:₹|\brs\.?|\binr)\s*-?\d[\d,]*(?:\.\d+)?|-?\b\d{1,3}(?:,\d{2,3})+(?:\.\d+)?\b|-?\b\d+\.\d{2}\b",
    re.IGNORECASE,
)
_REFERENCE = re.compile(r"\b(acc|card|cust|req)_[0-9a-z]+\b", re.IGNORECASE)
_ENDING = re.compile(r"\b(ending|ends with|last 4|last four)(\s*(?:in|is|:)?\s*)[0-9A-Za-z]{4}\b", re.IGNORECASE)


def _luhn(digits: str) -> bool:
    total = 0
    for index, character in enumerate(reversed(digits)):
        value = int(character)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _mask_digits(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    if 13 <= len(digits) <= 19 and _luhn(digits):
        return f"[card ending {digits[-4:]}]"
    return f"[number ending {digits[-4:]}]"


def mask(text: str) -> str:
    text = _SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[removed]", text)
    return _DIGIT_RUN.sub(_mask_digits, text)


def redact(text: str, names: tuple[str, ...] = ()) -> str:
    text = mask(text)
    text = _EMAIL.sub("[email]", text)
    text = _ENDING.sub(lambda m: f"{m.group(1)}{m.group(2)}[digits]", text)
    text = re.sub(r"\[(card|number) ending \d{4}\]", r"[\1]", text)
    text = _AMOUNT.sub("[amount]", text)
    text = _REFERENCE.sub(lambda m: f"[{m.group(1).lower()}]", text)
    text = re.sub(r"\b\d{6}\b", "[pin code]", text)
    for name in names:
        for part in {name, *name.split()}:
            if len(part) >= 3:
                text = re.sub(rf"\b{re.escape(part)}\b", "[name]", text, flags=re.IGNORECASE)
    return text


def mask_value(value):
    """Mask every string inside a tool result before it is kept anywhere."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [mask_value(item) for item in value]
    if isinstance(value, dict):
        return {key: mask_value(item) for key, item in value.items()}
    return value
