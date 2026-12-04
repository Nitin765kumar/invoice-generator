import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Business, DocType, InvoiceSequence
from app.services.numbering_service import (
    MAX_NUMBER_LENGTH,
    NumberingError,
    financial_year_label,
    financial_year_start,
    format_invoice_number,
    next_invoice_number,
    preview_next_number,
    today_in_india,
)

JUNE_2026 = date(2026, 6, 15)


def make_business(name="Alpha Traders", prefix="INV"):
    business = Business(name=name, invoice_prefix=prefix)
    db.session.add(business)
    db.session.commit()
    return business


def last_number(business, prefix="INV", fy_start=2026):
    db.session.expire_all()
    return db.session.scalar(
        select(InvoiceSequence.last_number).where(
            InvoiceSequence.business_id == business.id,
            InvoiceSequence.prefix == prefix,
            InvoiceSequence.fy_start == fy_start,
        )
    )


# ---------------------------------------------------------- financial year


@pytest.mark.parametrize(
    "day, expected",
    [
        (date(2026, 4, 1), 2026),
        (date(2026, 12, 31), 2026),
        (date(2027, 1, 1), 2026),
        (date(2027, 3, 31), 2026),
        (date(2027, 4, 1), 2027),
        (date(2026, 3, 31), 2025),
    ],
)
def test_financial_year_runs_from_april_to_march(day, expected):
    assert financial_year_start(day) == expected


@pytest.mark.parametrize(
    "fy_start, label",
    [(2025, "25-26"), (2026, "26-27"), (2027, "27-28"), (2099, "99-00"), (2009, "09-10")],
)
def test_financial_year_label(fy_start, label):
    assert financial_year_label(fy_start) == label


def test_today_in_india_is_a_date():
    assert isinstance(today_in_india(), date)


# ----------------------------------------------------------------- format


def test_number_format():
    assert format_invoice_number("INV", 2026, 1) == "INV/26-27/0001"
    assert format_invoice_number("INV", 2026, 42) == "INV/26-27/0042"
    assert format_invoice_number("A-1", 2027, 9999) == "A-1/27-28/9999"


def test_longest_allowed_number_is_exactly_sixteen_characters():
    number = format_invoice_number("ABCDE", 2026, 9999)
    assert len(number) == MAX_NUMBER_LENGTH == 16


def test_number_never_exceeds_sixteen_characters():
    for prefix in ("A", "AB", "ABC", "ABCD", "ABCDE", "A-B-C"):
        for sequence in (1, 9, 10, 99, 100, 999, 1000, 9999):
            assert len(format_invoice_number(prefix, 2026, sequence)) <= 16


@pytest.mark.parametrize("prefix", ["ABCDE", "INV", "A"])
def test_fifth_digit_is_refused_for_every_prefix(prefix):
    # Chhote prefix ke saath 10000 bhi 16 ke andar aata, par seema sabke liye ek hi hai
    with pytest.raises(NumberingError):
        format_invoice_number(prefix, 2026, 10000)


@pytest.mark.parametrize("prefix", ["", "inv", "TOOLONG", "ABCDEF", "AB/C", "AB C", "INV!", None, 5])
def test_bad_prefixes_are_refused(prefix):
    with pytest.raises(NumberingError):
        format_invoice_number(prefix, 2026, 1)


@pytest.mark.parametrize("sequence", [0, -1, True, "1", 1.0])
def test_bad_sequences_are_refused(sequence):
    with pytest.raises(NumberingError):
        format_invoice_number("INV", 2026, sequence)


# -------------------------------------------------------------- allocation


def test_numbers_are_consecutive(app):
    business = make_business()
    numbers = []
    for _ in range(3):
        numbers.append(next_invoice_number(business, JUNE_2026).number)
        db.session.commit()
    assert numbers == ["INV/26-27/0001", "INV/26-27/0002", "INV/26-27/0003"]
    assert last_number(business) == 3


def test_result_details(app):
    business = make_business(prefix="KT")
    result = next_invoice_number(business, JUNE_2026)
    db.session.commit()
    assert (result.number, result.prefix, result.fy_start, result.sequence) == (
        "KT/26-27/0001", "KT", 2026, 1
    )


def test_financial_year_comes_from_the_invoice_date_not_today(app):
    business = make_business()
    assert next_invoice_number(business, date(2024, 5, 10)).number == "INV/24-25/0001"
    assert next_invoice_number(business, datetime(2024, 5, 11, 23, 59)).number == "INV/24-25/0002"
    db.session.commit()


def test_series_restarts_every_april(app):
    business = make_business()
    assert next_invoice_number(business, date(2027, 3, 31)).number == "INV/26-27/0001"
    assert next_invoice_number(business, date(2027, 4, 1)).number == "INV/27-28/0001"
    assert next_invoice_number(business, date(2027, 4, 2)).number == "INV/27-28/0002"
    # Pichhle saal ki series apni jagah par chalti rahti hai
    assert next_invoice_number(business, date(2027, 3, 30)).number == "INV/26-27/0002"
    db.session.commit()


def test_each_business_has_its_own_numbers(app):
    alpha = make_business("Alpha Traders")
    beta = make_business("Beta Stores")
    assert next_invoice_number(alpha, JUNE_2026).number == "INV/26-27/0001"
    assert next_invoice_number(alpha, JUNE_2026).number == "INV/26-27/0002"
    assert next_invoice_number(beta, JUNE_2026).number == "INV/26-27/0001"
    db.session.commit()


def test_changing_prefix_starts_a_new_series_and_old_one_continues(app):
    business = make_business(prefix="INV")
    next_invoice_number(business, JUNE_2026)
    next_invoice_number(business, JUNE_2026)
    db.session.commit()

    business.invoice_prefix = "NEW"
    db.session.commit()
    assert next_invoice_number(business, JUNE_2026).number == "NEW/26-27/0001"
    db.session.commit()

    business.invoice_prefix = "INV"
    db.session.commit()
    assert next_invoice_number(business, JUNE_2026).number == "INV/26-27/0003"
    db.session.commit()


def test_rollback_leaves_no_gap(app):
    business = make_business()

    first = next_invoice_number(business, JUNE_2026)
    db.session.rollback()  # invoice save nahi hui
    assert first.sequence == 1
    assert last_number(business) is None

    assert next_invoice_number(business, JUNE_2026).sequence == 1  # wahi number dobara
    db.session.commit()

    assert next_invoice_number(business, JUNE_2026).sequence == 2
    db.session.rollback()
    assert last_number(business) == 1
    assert next_invoice_number(business, JUNE_2026).sequence == 2
    db.session.commit()


def test_bad_business_prefix_or_date_creates_nothing(app):
    business = make_business(prefix="TOOLONG")
    with pytest.raises(NumberingError):
        next_invoice_number(business, JUNE_2026)

    good = make_business("Good", prefix="INV")
    with pytest.raises(NumberingError):
        next_invoice_number(good, "2026-06-15")
    with pytest.raises(NumberingError):
        next_invoice_number(good, date(2017, 3, 31))  # GST se pehle
    assert next_invoice_number(good, date(2017, 4, 1)).number == "INV/17-18/0001"

    assert db.session.scalar(
        select(InvoiceSequence).limit(1).where(InvoiceSequence.business_id == business.id)
    ) is None


def test_only_invoice_series_is_available_for_now(app):
    business = make_business()
    for doc_type in (DocType.CREDIT_NOTE, DocType.DEBIT_NOTE, "bogus"):
        with pytest.raises(NumberingError):
            next_invoice_number(business, JUNE_2026, doc_type=doc_type)


def test_a_full_series_refuses_and_does_not_move_the_counter(app):
    business = make_business()
    db.session.add(
        InvoiceSequence(
            business_id=business.id, doc_type="invoice", prefix="INV", fy_start=2026, last_number=9999
        )
    )
    db.session.commit()

    with pytest.raises(NumberingError, match="full"):
        next_invoice_number(business, JUNE_2026)
    db.session.rollback()
    assert last_number(business) == 9999

    # Naya prefix naya series hai
    business.invoice_prefix = "INV2"
    assert next_invoice_number(business, JUNE_2026).number == "INV2/26-27/0001"
    db.session.commit()


# ----------------------------------------------------------------- preview


def test_preview_does_not_allocate_anything(app):
    business = make_business()
    assert preview_next_number(business, JUNE_2026) == "INV/26-27/0001"
    assert preview_next_number(business, JUNE_2026) == "INV/26-27/0001"
    assert last_number(business) is None

    next_invoice_number(business, JUNE_2026)
    db.session.commit()
    assert preview_next_number(business, JUNE_2026) == "INV/26-27/0002"
    assert last_number(business) == 1


def test_preview_returns_none_when_it_cannot_make_a_number(app):
    assert preview_next_number(make_business(prefix="TOOLONG"), JUNE_2026) is None
    full = make_business("Full")
    db.session.add(
        InvoiceSequence(business_id=full.id, doc_type="invoice", prefix="INV", fy_start=2026, last_number=9999)
    )
    db.session.commit()
    assert preview_next_number(full, JUNE_2026) is None


# ------------------------------------------------------ database constraints


def test_database_blocks_duplicate_series_and_bad_rows(app):
    business = make_business()

    def row(**overrides):
        values = dict(business_id=business.id, doc_type="invoice", prefix="INV", fy_start=2026, last_number=1)
        return InvoiceSequence(**{**values, **overrides})

    db.session.add(row())
    db.session.commit()

    for bad in (
        row(),  # wahi series dobara
        row(prefix="OTH", doc_type="bogus"),
        row(prefix="OTH", last_number=-1),
        row(prefix="OTH", fy_start=2016),
    ):
        db.session.add(bad)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


# -------------------------------------------------------------- concurrency


def run_in_threads(app, workers, job):
    """Saare threads ek saath shuru hon, isliye barrier lagaya hai."""
    barrier = threading.Barrier(workers, timeout=30)

    def wrapped(index):
        with app.app_context():
            try:
                barrier.wait()
                return job(index)
            finally:
                db.session.remove()  # connection band

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(wrapped, range(workers)))


def test_twenty_simultaneous_requests_never_get_the_same_number(app):
    business_id = make_business().id

    def allocate(_):
        business = db.session.get(Business, business_id)
        result = next_invoice_number(business, JUNE_2026)
        db.session.commit()
        return result.sequence

    numbers = run_in_threads(app, 20, allocate)

    assert sorted(numbers) == list(range(1, 21))
    business = db.session.get(Business, business_id)
    assert last_number(business) == 20


def test_simultaneous_requests_for_different_businesses_do_not_mix(app):
    ids = [make_business(f"Business {i}").id for i in range(3)]

    def allocate(index):
        business = db.session.get(Business, ids[index % 3])
        result = next_invoice_number(business, JUNE_2026)
        db.session.commit()
        return (ids[index % 3], result.sequence)

    results = run_in_threads(app, 18, allocate)

    for business_id in ids:
        sequences = sorted(seq for owner, seq in results if owner == business_id)
        assert sequences == list(range(1, 7))


def test_failed_invoices_under_load_leave_no_gaps(app):
    """Aadhe threads ka invoice fail ho jata hai (rollback). Jo save hue unke numbers 1, 2, 3... bina gap ke."""
    business_id = make_business().id

    def allocate(index):
        business = db.session.get(Business, business_id)
        result = next_invoice_number(business, JUNE_2026)
        if index % 2 == 0:
            db.session.rollback()
            return (result.sequence, False)
        db.session.commit()
        return (result.sequence, True)

    results = run_in_threads(app, 20, allocate)

    saved = sorted(sequence for sequence, committed in results if committed)
    assert saved == list(range(1, 11))
    business = db.session.get(Business, business_id)
    assert last_number(business) == 10