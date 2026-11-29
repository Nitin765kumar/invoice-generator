"""GSTIN, PAN aur state code ki validation. Sirf format aur checksum check karta hai."""

import re

# GST state / UT codes (GSTIN ke pehle 2 digits).
# 25 (purana Daman & Diu) aur 28 (purana Andhra Pradesh) ab use nahi hote.
STATE_CODES = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
}

# Dropdown ke liye: naam ke hisaab se sorted, jaise ("09", "Uttar Pradesh (09)")
STATE_CHOICES = [
    (code, f"{name} ({code})")
    for code, name in sorted(STATE_CODES.items(), key=lambda item: item[1])
]

GSTIN_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"
PAN_PATTERN = r"^[A-Z]{5}[0-9]{4}[A-Z]$"

_GSTIN_RE = re.compile(GSTIN_PATTERN)
_PAN_RE = re.compile(PAN_PATTERN)
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum_char(first_14):
    """GSTIN ke pehle 14 characters se aakhri (15th) checksum character nikalta hai."""
    total = 0
    for index, char in enumerate(first_14):
        factor = 1 if index % 2 == 0 else 2
        product = _CHARS.index(char) * factor
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def is_valid_gstin(gstin):
    """Capital letters wala GSTIN expected hai. Shape, state code aur checksum teeno check hote hain."""
    if not gstin or not _GSTIN_RE.match(gstin):
        return False
    if gstin[:2] not in STATE_CODES:
        return False
    return gstin_checksum_char(gstin[:14]) == gstin[14]


def is_valid_pan(pan):
    return bool(pan) and bool(_PAN_RE.match(pan))