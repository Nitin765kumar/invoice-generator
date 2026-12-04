"""Invoice numbering: PREFIX/26-27/0001. Race-safe aur gap-free.

Rule 46(b) (CGST Rules): serial number consecutive ho, 16 characters se zyada nahi, aur
financial year mein unique ho. Isliye:

* Format `PREFIX/YY-YY/NNNN`, prefix adhiktam 5 character. 5 + 1 + 5 + 1 + 4 = 16.
* Financial year 1 April se 31 March, **invoice ki date** se tay hota hai (aaj ki date se nahi).
* Har (business, document type, prefix, financial year) ki apni series, har saal 0001 se.

Race-safe: counter ek hi SQL statement (`INSERT ... ON CONFLICT DO UPDATE`) se badhta hai.
Do log ek saath maangein to PostgreSQL unhe line mein lagata hai, aur dono ko alag number milta hai.

Gap-free: counter invoice ki **apni transaction** mein badhta hai. Invoice save na ho (error ya
rollback), to counter bhi wapas ho jata hai, aur number kisi ko nahi milta, gap nahi banta.
Isliye next_invoice_number() ke baad invoice banao aur **ek hi baar commit** karo.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..extensions import db
from ..models.invoice_sequence import DocType, InvoiceSequence

PREFIX_PATTERN = re.compile(r"^[A-Z0-9-]{1,5}$")
MAX_NUMBER_LENGTH = 16  # Rule 46(b)
MAX_SEQUENCE = 9999  # 4 digit. Isse upar number 16 character se zyada ho jata hai
FIRST_FY_START = 2017  # GST 2017 se shuru hua
INDIA = ZoneInfo("Asia/Kolkata")


class NumberingError(ValueError):
    """Number banane mein koi dikkat (galat prefix, series bhar gayi, galat date)."""


@dataclass(frozen=True)
class InvoiceNumber:
    number: str  # "INV/26-27/0001"
    prefix: str
    fy_start: int  # 2026 matlab 2026-27
    sequence: int


def today_in_india():
    """Aaj ki date India (IST) mein. Server UTC par ho tab bhi raat ke 12 ke aas-paas sahi."""
    return datetime.now(INDIA).date()


def financial_year_start(day):
    """1 April se 31 March. 2026-04-01 se 2027-03-31 tak ka saal 2026 hai."""
    return day.year if day.month >= 4 else day.year - 1


def financial_year_label(fy_start):
    """2026 se '26-27'"""
    return f"{fy_start % 100:02d}-{(fy_start + 1) % 100:02d}"


def _check_prefix(prefix):
    if not isinstance(prefix, str) or not PREFIX_PATTERN.match(prefix):
        raise NumberingError(
            "Invoice prefix must be 1 to 5 capital letters, numbers or hyphens "
            "(the invoice number can be at most 16 characters)."
        )


def _check_date(invoice_date):
    if isinstance(invoice_date, datetime):
        invoice_date = invoice_date.date()
    if not isinstance(invoice_date, date):
        raise NumberingError("invoice_date must be a date")
    fy_start = financial_year_start(invoice_date)
    if fy_start < FIRST_FY_START:
        raise NumberingError("invoice_date is before GST started (April 2017)")
    return fy_start


def format_invoice_number(prefix, fy_start, sequence):
    _check_prefix(prefix)
    if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
        raise NumberingError("sequence must be 1 or more")
    if sequence > MAX_SEQUENCE:
        # Sab prefixes ke liye ek hi seema (4 digit), taaki number hamesha 16 ke andar rahe
        raise NumberingError(
            f"This series is full ({MAX_SEQUENCE} invoices). "
            "Change the invoice prefix to start a new series."
        )
    number = f"{prefix}/{financial_year_label(fy_start)}/{sequence:04d}"
    if len(number) > MAX_NUMBER_LENGTH:  # surakshit jaanch, upar ki shartein hone par nahi toot-ti
        raise NumberingError("Invoice number is longer than 16 characters")
    return number


def _allocate(business_id, doc_type, prefix, fy_start):
    """Counter ko atomically 1 se badhata hai. Series bhar gayi to None."""
    statement = (
        pg_insert(InvoiceSequence)
        .values(
            business_id=business_id,
            doc_type=doc_type,
            prefix=prefix,
            fy_start=fy_start,
            last_number=1,
        )
        .on_conflict_do_update(
            constraint="uq_invoice_sequences_series",
            set_={
                "last_number": InvoiceSequence.last_number + 1,
                "updated_at": func.now(),
            },
            # Series bhar chuki ho to counter badhta hi nahi (aur koi row wapas nahi aati)
            where=InvoiceSequence.last_number < MAX_SEQUENCE,
        )
        .returning(InvoiceSequence.last_number)
    )
    return db.session.execute(statement).scalar_one_or_none()


def next_invoice_number(business, invoice_date, doc_type=DocType.INVOICE):
    """Agla number deta hai. Commit **nahi** karta: invoice ke saath ek hi transaction mein commit karo."""
    if doc_type != DocType.INVOICE:
        raise NumberingError("Only invoice numbering is available right now")

    prefix = business.invoice_prefix
    _check_prefix(prefix)
    fy_start = _check_date(invoice_date)

    sequence = _allocate(business.id, doc_type, prefix, fy_start)
    if sequence is None:
        raise NumberingError(
            f"This series is full ({MAX_SEQUENCE} invoices). "
            "Change the invoice prefix to start a new series."
        )

    return InvoiceNumber(
        number=format_invoice_number(prefix, fy_start, sequence),
        prefix=prefix,
        fy_start=fy_start,
        sequence=sequence,
    )


def preview_next_number(business, invoice_date=None):
    """Sirf dikhane ke liye agla number. Kuch allocate ya lock nahi karta. Galti par None."""
    try:
        prefix = business.invoice_prefix
        _check_prefix(prefix)
        fy_start = _check_date(invoice_date or today_in_india())
        last_number = db.session.scalar(
            select(InvoiceSequence.last_number).where(
                InvoiceSequence.business_id == business.id,
                InvoiceSequence.doc_type == DocType.INVOICE,
                InvoiceSequence.prefix == prefix,
                InvoiceSequence.fy_start == fy_start,
            )
        )
        return format_invoice_number(prefix, fy_start, (last_number or 0) + 1)
    except NumberingError:
        return None