"""Paise aur percent ko dikhane ke helpers (sirf display ke liye, hisaab yahan nahi hota)."""

from decimal import ROUND_HALF_UP, Decimal

TWO_PLACES = Decimal("0.01")


def format_inr(value):
    """Decimal ko Indian grouping ke saath dikhata hai: 1234567.8 se ₹12,34,567.80"""
    if value is None:
        return ""
    amount = Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
    sign = "-" if amount < 0 else ""
    whole, fraction = f"{abs(amount):.2f}".split(".")

    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])

    return f"{sign}\u20b9{whole}.{fraction}"


def format_percent(value):
    """Decimal('18.00') se '18%', Decimal('1.50') se '1.5%'"""
    if value is None:
        return ""
    return format(Decimal(value).normalize(), "f") + "%"