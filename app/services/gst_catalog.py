"""GST rates, units aur HSN/SAC ke rules. Rate badle to sirf yahan badlo."""

import re
from decimal import Decimal

# (value, label, group). Rates 22 Sept 2025 ke GST changes ke baad ki hain.
# Special rates sirf khaas items par lagte hain (jaise gold, diamond).
GST_RATE_OPTIONS = (
    ("0", "0% (nil-rated / exempt)", "Standard rates"),
    ("5", "5%", "Standard rates"),
    ("18", "18%", "Standard rates"),
    ("40", "40%", "Standard rates"),
    ("3", "3% (special rate)", "Special rates"),
    ("1.5", "1.5% (special rate)", "Special rates"),
    ("0.25", "0.25% (special rate)", "Special rates"),
)

ALLOWED_GST_RATES = frozenset(Decimal(value) for value, _, _ in GST_RATE_OPTIONS)

# GST ke UQC (Unit Quantity Code) ka chhota hissa. Zarurat par aur jodenge.
UNIT_OPTIONS = (
    ("NOS", "Numbers (NOS)"),
    ("PCS", "Pieces (PCS)"),
    ("KGS", "Kilograms (KGS)"),
    ("GMS", "Grams (GMS)"),
    ("TON", "Tonnes (TON)"),
    ("LTR", "Litres (LTR)"),
    ("MLT", "Millilitres (MLT)"),
    ("MTR", "Metres (MTR)"),
    ("SQM", "Square metres (SQM)"),
    ("SQF", "Square feet (SQF)"),
    ("BOX", "Box (BOX)"),
    ("BAG", "Bag (BAG)"),
    ("BTL", "Bottle (BTL)"),
    ("DOZ", "Dozen (DOZ)"),
    ("PAC", "Pack (PAC)"),
    ("PRS", "Pairs (PRS)"),
    ("SET", "Set (SET)"),
    ("OTH", "Others / services (OTH)"),
)

UNIT_CODES = frozenset(code for code, _ in UNIT_OPTIONS)

_DIGITS = re.compile(r"^[0-9]+$")


def is_valid_hsn_sac(code, item_type):
    """Goods ka HSN: 4, 6 ya 8 digit. Service ka SAC: 6 digit, 99 se shuru."""
    if not code or not _DIGITS.match(code):
        return False
    if item_type == "service":
        return len(code) == 6 and code.startswith("99")
    return len(code) in (4, 6, 8)