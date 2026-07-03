#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phone-number normalization for Iranian mobile numbers.

Handles Persian/Arabic-Indic digits and the several ways a user may type a
mobile number, folding them all to a single canonical E.164 form (+989xxxxxxxxx)
so that "۰۹۱۲۳۴۵۶۷۸۹", "0912 345 6789" and "+98 912 345 6789" are one identity.
"""
import re

# Persian (۰-۹) and Arabic-Indic (٠-٩) digits -> ASCII
_FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
_AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"
_DIGIT_MAP = {ord(f): str(i) for i, f in enumerate(_FA_DIGITS)}
_DIGIT_MAP.update({ord(a): str(i) for i, a in enumerate(_AR_DIGITS)})


def to_ascii_digits(s: str) -> str:
    """Convert any Persian/Arabic-Indic digits in ``s`` to ASCII 0-9."""
    return (s or "").translate(_DIGIT_MAP)


def normalize_phone(raw: str) -> str:
    """Normalize an Iranian mobile number to canonical ``+989xxxxxxxxx``.

    Accepts, in any digit script, with arbitrary spaces/dashes/parentheses:
        09123456789 · 9123456789 · 989123456789 · +989123456789 · 00989123456789
    Raises ``ValueError`` if it is not a valid Iranian mobile number.
    """
    if not raw:
        raise ValueError("phone is required")
    s = to_ascii_digits(str(raw)).strip()
    # keep a leading + then strip every non-digit separator
    plus = s.startswith("+") or s.startswith("00")
    digits = re.sub(r"\D", "", s)
    if s.startswith("00"):
        digits = digits[2:]  # drop international 00 prefix

    # strip country code to the bare 10-digit national number (9xxxxxxxxx)
    if digits.startswith("98"):
        national = digits[2:]
    elif digits.startswith("0"):
        national = digits[1:]
    elif plus:
        # a leading + without 98 is not an Iranian number we accept
        national = digits
    else:
        national = digits

    if not re.fullmatch(r"9\d{9}", national):
        raise ValueError("invalid Iranian mobile number")
    return "+98" + national
