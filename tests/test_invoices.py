import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import NotFound

from app.extensions import db
from app.models import (
    Business,
    Customer,
    Invoice,
    InvoiceCharge,
    InvoiceItem,
    InvoiceSequence,
    Product,
    User,
)
from app.services import invoice_service
from app.services.gst_engine import (
    ChargeInput,
    InvoiceInput,
    LineInput,
    calculate_invoice,
)
from app.services.invoice_service import (
    ChargeData,
    IncompleteDetailsError,
    InvoiceData,
    InvoiceError,
    InvoiceLockedError,
    LineData,
    PlanLimitError,
    cancel_invoice,
    create_draft,
    default_due_date,
    delete_draft,
    issue_invoice,
    issued_this_month,
    preview_totals,
    update_draft,
)
from app.services.numbering_service import (
    financial_year_label,
    financial_year_start,
    today_in_india,
)
from app.services.tenant import get_scoped_or_404

VALID_GSTIN = "27AAPFU0939F1ZV"
INVOICE_DATE = today_in_india() - timedelta(days=1)


def expected_number(day, sequence, prefix="INV"):
    return f"{prefix}/{financial_year_label(financial_year_start(day))}/{sequence:04d}"


# ------------------------------------------------------------------ helpers


def make_business(name="Alpha Traders", gstin=VALID_GSTIN, state="27", plan="free", prefix="INV"):
    business = Business(
        name=name, gstin=gstin, state_code=state, plan=plan, invoice_prefix=prefix,
        address_line1="12 MG Road", city="Mumbai", pincode="400001",
    )
    db.session.add(business)
    db.session.commit()
    return business


def make_user(email="owner@example.com"):
    user = User(name="Owner", email=email)
    user.set_password("StrongPass123")
    db.session.add(user)
    db.session.commit()
    return user


def make_customer(business, name="Acme Industries", state="27", gstin=None, address="Plot 5, MIDC"):
    customer = Customer(
        business_id=business.id, name=name, state_code=state, gstin=gstin,
        address_line1=address, city="Pune", pincode="411001",
    )
    db.session.add(customer)
    db.session.commit()
    return customer


def make_product(business, name="Steel Rod", rate="1250.50"):
    product = Product(
        business_id=business.id, name=name, rate=D(rate), gst_rate=D("18"), unit="KGS", hsn_sac="7214"
    )
    db.session.add(product)
    db.session.commit()
    return product


def lines():
    return [
        LineData("Steel Rod", "KGS", "10", "1250.50", "18", hsn_sac="7214"),
        LineData("Machine", "NOS", "1", "40000", "5"),
    ]


def data_for(customer, **overrides):
    values = dict(
        customer_id=customer.id,
        invoice_date=INVOICE_DATE,
        lines=lines(),
        discount_percent="10",
    )
    values.update(overrides)
    return InvoiceData(**values)


def one_line_data(customer, rate="100", **overrides):
    return data_for(customer, lines=[LineData("Item", "NOS", "1", rate, "0")], discount_percent="0", **overrides)


def row_count(model):
    db.session.expire_all()
    return db.session.scalar(select(func.count()).select_from(model))


def reload(invoice):
    db.session.expire_all()
    return db.session.get(Invoice, invoice.id)


@pytest.fixture
def setup(app):
    business = make_business()
    user = make_user()
    customer = make_customer(business)
    return business, user, customer


# ------------------------------------------------------------- create draft


def test_create_draft_stores_inputs_and_exact_engine_totals(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, data_for(customer, charges=[ChargeData("Shipping", "500", "18")]))
    invoice = reload(invoice)

    assert invoice.status == "draft"
    assert invoice.number is None
    assert invoice.created_by_id == user.id
    assert (invoice.place_of_supply, invoice.supplier_state) == ("27", "27")
    assert invoice.supply_type == "intra"
    assert invoice.seller_snapshot is None and invoice.buyer_snapshot is None

    expected = calculate_invoice(
        InvoiceInput(
            lines=[LineInput(D("10"), D("1250.50"), D("18")), LineInput(D("1"), D("40000"), D("5"))],
            place_of_supply="27",
            supplier_state="27",
            discount_percent=D("10"),
            charges=[ChargeInput(D("500"), D("18"), "Shipping")],
        )
    )
    for name in (
        "gross_total", "line_discounts", "invoice_discount", "total_discount", "charges_total",
        "taxable_value", "cgst", "sgst", "igst", "total_tax", "total_before_round_off",
        "round_off", "grand_total",
    ):
        assert getattr(invoice, name) == getattr(expected, name), name

    assert len(invoice.items) == 2 and len(invoice.charges) == 1
    rod = invoice.items[0]
    assert (rod.position, rod.description, rod.hsn_sac, rod.unit) == (1, "Steel Rod", "7214", "KGS")
    assert (rod.quantity, rod.rate, rod.gst_rate) == (D("10.000"), D("1250.50"), D("18.00"))
    assert (rod.gross, rod.taxable_value, rod.cgst, rod.sgst) == (
        D("12505.00"), D("11254.50"), D("1012.91"), D("1012.91")
    )
    assert invoice.charges[0].label == "Shipping" and invoice.charges[0].cgst == D("45.00")


def test_worked_example_totals_and_decimal_types(setup):
    business, user, customer = setup
    invoice = reload(create_draft(business, user, data_for(customer)))
    assert invoice.grand_total == D("51080.00")
    assert invoice.round_off == D("-0.32")
    assert invoice.total_tax == D("3825.82")
    for name in ("grand_total", "cgst", "taxable_value"):
        assert isinstance(getattr(invoice, name), D)


def test_inter_state_customer_gets_igst(setup):
    business, user, _ = setup
    far = make_customer(business, "Far Away Ltd", state="09")
    invoice = reload(create_draft(business, user, data_for(far)))
    assert invoice.supply_type == "inter"
    assert (invoice.cgst, invoice.sgst, invoice.igst) == (D("0.00"), D("0.00"), D("3825.81"))
    assert invoice.grand_total == D("51080.00")


def test_business_without_gstin_charges_no_tax(app):
    business = make_business(gstin=None, state=None)
    customer = make_customer(business, state="09")
    invoice = reload(create_draft(business, None, data_for(customer)))
    assert invoice.charge_tax is False
    assert invoice.supply_type == "none"
    assert invoice.total_tax == D("0.00")
    assert invoice.items[0].applied_gst_rate == D("0.00")
    assert invoice.items[0].gst_rate == D("18.00")  # jo input mein tha wo bhi rehta hai


def test_registered_business_needs_its_state(app):
    business = make_business(state=None)
    customer = make_customer(business)
    with pytest.raises(IncompleteDetailsError, match="state"):
        create_draft(business, None, data_for(customer))
    assert row_count(Invoice) == 0


def test_product_link_is_kept_but_data_comes_from_the_line(setup):
    business, user, customer = setup
    product = make_product(business)
    data = data_for(
        customer,
        lines=[LineData("Steel Rod (special order)", "KGS", "2", "999.99", "18", product_id=product.id)],
    )
    item = reload(create_draft(business, user, data)).items[0]
    assert item.product_id == product.id
    assert item.description == "Steel Rod (special order)"
    assert item.rate == D("999.99")  # product ka rate nahi, line ka rate


def test_free_text_lines_are_allowed(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, one_line_data(customer))
    assert reload(invoice).items[0].product_id is None


# ----------------------------------------------------- isolation and validation


def test_other_business_customer_cannot_be_used(setup):
    business, user, _ = setup
    other = make_business("Beta Stores", gstin=None, state=None)
    foreign_customer = make_customer(other, "Foreign Customer")
    for bad_id in (foreign_customer.id, 999999, "1", None, True):
        with pytest.raises(InvoiceError, match="valid customer"):
            create_draft(business, user, data_for(foreign_customer, customer_id=bad_id))
    assert row_count(Invoice) == 0


def test_other_business_product_cannot_be_used(setup):
    business, user, customer = setup
    other = make_business("Beta Stores", gstin=None, state=None)
    foreign_product = make_product(other, "Foreign Product")
    data = data_for(customer, lines=[LineData("Item", "NOS", "1", "10", "18", product_id=foreign_product.id)])
    with pytest.raises(InvoiceError, match="product was not found"):
        create_draft(business, user, data)
    with pytest.raises(InvoiceError, match="product was not found"):
        create_draft(business, user, data_for(customer, lines=[LineData("Item", "NOS", "1", "10", "18", product_id=999999)]))
    assert row_count(Invoice) == 0


def test_archived_customer_cannot_get_a_new_draft(setup):
    business, user, customer = setup
    customer.archived_at = datetime.now(timezone.utc)
    db.session.commit()
    with pytest.raises(InvoiceError, match="archived"):
        create_draft(business, user, data_for(customer))


@pytest.mark.parametrize(
    "bad_line, message",
    [
        (LineData("", "NOS", "1", "10", "18"), "enter a description"),
        (LineData("x" * 501, "NOS", "1", "10", "18"), "too long"),
        (LineData("Item", "XYZ", "1", "10", "18"), "valid unit"),
        (LineData("Item", "NOS", "1", "10", "12"), "not an allowed GST rate"),
        (LineData("Item", "NOS", "0", "10", "18"), "quantity"),
        (LineData("Item", "NOS", "1", "10.999", "18"), "decimal places"),
        (LineData("Item", "NOS", "1", "NaN", "18"), "finite"),
        (LineData("Item", "NOS", "1", "10", "18", hsn_sac="72"), "HSN"),
        (LineData("Item", "NOS", "1", "10", "18", discount_percent="5", discount_amount="5"), "not both"),
    ],
)
def test_bad_lines_are_rejected_with_the_line_number(setup, bad_line, message):
    business, user, customer = setup
    good = LineData("Good", "NOS", "1", "10", "18")
    with pytest.raises(InvoiceError, match=message) as error:
        create_draft(business, user, data_for(customer, lines=[good, bad_line]))
    assert str(error.value).startswith("Line 2:")  # galat line ka number batata hai
    assert row_count(Invoice) == 0 and row_count(InvoiceItem) == 0


def test_invoice_needs_items_and_valid_dates_and_discount(setup):
    business, user, customer = setup
    with pytest.raises(InvoiceError, match="at least one item"):
        create_draft(business, user, data_for(customer, lines=[]))
    with pytest.raises(InvoiceError, match="future"):
        create_draft(business, user, data_for(customer, invoice_date=today_in_india() + timedelta(days=1)))
    with pytest.raises(InvoiceError, match="valid invoice date"):
        create_draft(business, user, data_for(customer, invoice_date="2026-06-15"))
    with pytest.raises(InvoiceError, match="Due date"):
        create_draft(business, user, data_for(customer, due_date=INVOICE_DATE - timedelta(days=1)))
    with pytest.raises(InvoiceError):
        create_draft(business, user, data_for(customer, discount_amount="1", discount_percent="1"))
    with pytest.raises(InvoiceError, match="more than the invoice amount"):
        create_draft(business, user, data_for(customer, discount_percent="0", discount_amount="999999"))
    assert row_count(Invoice) == 0


def test_due_date_default_is_fifteen_days(setup):
    assert default_due_date(date(2026, 12, 1)) == date(2026, 12, 16)


def test_preview_calculates_without_saving_anything(setup):
    business, user, customer = setup
    result = preview_totals(business, data_for(customer))
    assert result.grand_total == D("51080.00")
    assert row_count(Invoice) == 0 and row_count(InvoiceSequence) == 0
    with pytest.raises(InvoiceError):
        preview_totals(business, data_for(customer, customer_id=999999))


# -------------------------------------------------------------- update/delete


def test_update_draft_replaces_lines_and_recomputes(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, data_for(customer, charges=[ChargeData("Shipping", "500", "18")]))
    updated = update_draft(
        business, invoice,
        one_line_data(customer, rate="250.00", notes="  Thanks  "),
    )
    updated = reload(updated)

    assert updated.id == invoice.id
    assert len(updated.items) == 1 and len(updated.charges) == 0
    assert updated.items[0].position == 1 and updated.items[0].rate == D("250.00")
    assert updated.grand_total == D("250.00")
    assert updated.notes == "Thanks"
    assert row_count(InvoiceItem) == 1 and row_count(InvoiceCharge) == 0


def test_failed_update_changes_nothing(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, data_for(customer))
    with pytest.raises(InvoiceError):
        update_draft(business, invoice, data_for(customer, lines=[LineData("Item", "NOS", "1", "10", "12")]))
    invoice = reload(invoice)
    assert len(invoice.items) == 2 and invoice.grand_total == D("51080.00")


def test_delete_draft_removes_everything_and_uses_no_number(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, data_for(customer, charges=[ChargeData("Shipping", "500", "18")]))
    delete_draft(business, invoice)
    assert row_count(Invoice) == row_count(InvoiceItem) == row_count(InvoiceCharge) == 0
    assert row_count(InvoiceSequence) == 0


def test_other_business_cannot_touch_my_invoice(setup):
    business, user, customer = setup
    invoice = create_draft(business, user, data_for(customer))
    other = make_business("Beta Stores", gstin=None, state=None)
    other_customer = make_customer(other, "Beta Customer")

    with pytest.raises(InvoiceError, match="not found"):
        update_draft(other, invoice, data_for(other_customer))
    with pytest.raises(InvoiceError, match="not found"):
        delete_draft(other, invoice)
    with pytest.raises(InvoiceError, match="not found"):
        issue_invoice(other, user, invoice)
    with pytest.raises(NotFound):
        get_scoped_or_404(Invoice, invoice.id, other)
    assert reload(invoice).status == "draft"


# ---------------------------------------------------------------------- issue


def test_issue_assigns_number_locks_and_snapshots(setup):
    business, user, customer = setup
    draft = create_draft(business, user, data_for(customer))
    issued = reload(issue_invoice(business, user, draft))

    assert issued.status == "issued"
    assert issued.number == expected_number(INVOICE_DATE, 1)
    assert len(issued.number) <= 16
    assert issued.issued_at is not None and issued.issued_by_id == user.id
    assert issued.grand_total == D("51080.00")
    assert issued.seller_snapshot["name"] == "Alpha Traders"
    assert issued.seller_snapshot["gstin"] == VALID_GSTIN
    assert issued.buyer_snapshot["name"] == "Acme Industries"
    assert issued.buyer_snapshot["state_code"] == "27"

    second = reload(issue_invoice(business, user, create_draft(business, user, data_for(customer))))
    assert second.number == expected_number(INVOICE_DATE, 2)


def test_issued_invoice_is_locked(setup):
    business, user, customer = setup
    issued = issue_invoice(business, user, create_draft(business, user, data_for(customer)))

    with pytest.raises(InvoiceLockedError, match="draft"):
        update_draft(business, issued, data_for(customer))
    with pytest.raises(InvoiceLockedError, match="draft"):
        delete_draft(business, issued)
    with pytest.raises(InvoiceLockedError, match="already"):
        issue_invoice(business, user, issued)

    issued = reload(issued)
    assert issued.status == "issued" and len(issued.items) == 2 and issued.grand_total == D("51080.00")
    assert row_count(InvoiceSequence) == 1


def test_later_changes_to_customer_business_or_product_never_touch_an_issued_invoice(setup):
    business, user, customer = setup
    product = make_product(business)
    data = data_for(
        customer,
        lines=[LineData("Steel Rod", "KGS", "10", "1250.50", "18", product_id=product.id, hsn_sac="7214")],
    )
    issued = issue_invoice(business, user, create_draft(business, user, data))

    customer.name = "Renamed Customer"
    customer.address_line1 = "New Address"
    business.name = "Renamed Business"
    product.rate = D("1.00")
    product.name = "Renamed Product"
    db.session.commit()

    issued = reload(issued)
    assert issued.buyer_snapshot["name"] == "Acme Industries"
    assert issued.buyer_snapshot["address_line1"] == "Plot 5, MIDC"
    assert issued.seller_snapshot["name"] == "Alpha Traders"
    assert issued.items[0].description == "Steel Rod"
    assert issued.items[0].rate == D("1250.50")
    assert issued.grand_total == D("13280.00")  # product ka rate badalne se koi fark nahi


def test_issue_failure_after_numbering_gives_the_number_back(setup, monkeypatch):
    business, user, customer = setup
    draft = create_draft(business, user, data_for(customer))

    def explode(party):
        raise RuntimeError("something broke after the number was taken")

    monkeypatch.setattr(invoice_service, "_party_snapshot", explode)
    with pytest.raises(RuntimeError):
        issue_invoice(business, user, draft)
    monkeypatch.undo()

    draft = reload(draft)
    assert draft.status == "draft" and draft.number is None
    assert row_count(InvoiceSequence) == 0  # counter wapas

    issued = issue_invoice(business, user, draft)
    assert reload(issued).number == expected_number(INVOICE_DATE, 1)  # wahi pehla number


def test_issue_validations_leave_no_trace(setup):
    business, user, customer = setup
    draft = create_draft(business, user, data_for(customer))

    customer.archived_at = datetime.now(timezone.utc)
    db.session.commit()
    with pytest.raises(InvoiceError, match="archived"):
        issue_invoice(business, user, draft)

    assert reload(draft).status == "draft"
    assert row_count(InvoiceSequence) == 0


def test_issue_uses_the_financial_year_of_the_invoice_date(setup):
    business, user, customer = setup
    old_date = date(2024, 5, 10)
    issued = issue_invoice(business, user, create_draft(business, user, data_for(customer, invoice_date=old_date)))
    assert reload(issued).number == "INV/24-25/0001"


def test_stale_totals_are_recomputed_at_issue(setup):
    business, user, customer = setup
    draft = create_draft(business, user, data_for(customer))
    db.session.execute(update(Invoice).where(Invoice.id == draft.id).values(grand_total=D("1.00"), cgst=D("0.00")))
    db.session.commit()

    issued = reload(issue_invoice(business, user, draft))
    assert issued.grand_total == D("51080.00")
    assert issued.cgst == D("1912.91")


# ------------------------------------------------------------- Rule 46(e)


def test_unregistered_customer_over_fifty_thousand_needs_an_address(setup):
    business, user, _ = setup
    walk_in = make_customer(business, "Walk-in", gstin=None, address=None)

    at_limit = create_draft(business, user, one_line_data(walk_in, rate="50000"))
    with pytest.raises(IncompleteDetailsError, match="address"):
        issue_invoice(business, user, at_limit)
    assert reload(at_limit).status == "draft"

    just_below = create_draft(business, user, one_line_data(walk_in, rate="49999.99"))
    assert reload(issue_invoice(business, user, just_below)).status == "issued"

    walk_in.address_line1 = "Some Street"
    db.session.commit()
    assert reload(issue_invoice(business, user, at_limit)).status == "issued"


def test_registered_customer_needs_no_address_for_big_invoices(setup):
    business, user, _ = setup
    company = make_customer(business, "Big Company", gstin="29AABCT1332L1ZN", address=None, state="29")
    draft = create_draft(business, user, one_line_data(company, rate="500000"))
    assert reload(issue_invoice(business, user, draft)).status == "issued"


# --------------------------------------------------------------- plan limit


def issue_new(business, user, customer):
    return issue_invoice(business, user, create_draft(business, user, one_line_data(customer)))


def test_free_plan_allows_five_invoices_a_month_then_blocks_issue_only(setup):
    business, user, customer = setup
    for _ in range(5):
        issue_new(business, user, customer)
    assert issued_this_month(business) == 5

    draft = create_draft(business, user, one_line_data(customer))  # draft ki koi seema nahi
    with pytest.raises(PlanLimitError, match="5 invoices a month"):
        issue_invoice(business, user, draft)

    assert reload(draft).status == "draft"
    assert row_count(Invoice) == 6
    last = db.session.execute(select(InvoiceSequence)).scalar_one()
    assert last.last_number == 5  # rejected issue ne number kharch nahi kiya


def test_cancelled_invoices_still_count_against_the_limit(setup):
    business, user, customer = setup
    first = issue_new(business, user, customer)
    for _ in range(4):
        issue_new(business, user, customer)
    cancel_invoice(business, user, first, "Wrong customer")
    with pytest.raises(PlanLimitError):
        issue_new(business, user, customer)


def test_invoices_from_last_month_do_not_count(setup):
    business, user, customer = setup
    issued = [issue_new(business, user, customer) for _ in range(5)]
    long_ago = datetime.now(timezone.utc) - timedelta(days=40)
    for invoice in issued[:3]:
        db.session.execute(update(Invoice).where(Invoice.id == invoice.id).values(issued_at=long_ago))
    db.session.commit()

    assert issued_this_month(business) == 2
    for _ in range(3):
        issue_new(business, user, customer)
    with pytest.raises(PlanLimitError):
        issue_new(business, user, customer)


def test_premium_plan_has_no_monthly_limit(app):
    business = make_business(plan="premium")
    user = make_user()
    customer = make_customer(business)
    for _ in range(7):
        issue_new(business, user, customer)
    assert issued_this_month(business) == 7


def test_limit_is_per_business(setup):
    business, user, customer = setup
    for _ in range(5):
        issue_new(business, user, customer)
    other = make_business("Beta Stores")
    other_customer = make_customer(other, "Beta Customer")
    assert reload(issue_new(other, user, other_customer)).status == "issued"


# ------------------------------------------------------------------- cancel


def test_cancel_issued_invoice(setup):
    business, user, customer = setup
    issued = issue_new(business, user, customer)
    cancelled = reload(cancel_invoice(business, user, issued, "  Customer returned the goods  "))

    assert cancelled.status == "cancelled"
    assert cancelled.number == issued.number  # number bana rehta hai
    assert cancelled.cancel_reason == "Customer returned the goods"
    assert cancelled.cancelled_at is not None and cancelled.cancelled_by_id == user.id
    assert cancelled.grand_total == D("100.00")  # record jaisa tha waisa

    with pytest.raises(InvoiceLockedError, match="already cancelled"):
        cancel_invoice(business, user, cancelled, "Again")
    with pytest.raises(InvoiceLockedError):
        update_draft(business, cancelled, data_for(customer))
    with pytest.raises(InvoiceLockedError):
        issue_invoice(business, user, cancelled)
    with pytest.raises(InvoiceLockedError):
        delete_draft(business, cancelled)


def test_cancel_needs_an_issued_invoice_and_a_reason(setup):
    business, user, customer = setup
    draft = create_draft(business, user, one_line_data(customer))
    with pytest.raises(InvoiceLockedError, match="issued invoice"):
        cancel_invoice(business, user, draft, "Reason")

    issued = issue_new(business, user, customer)
    for bad in ("", "   ", None):
        with pytest.raises(InvoiceError, match="reason"):
            cancel_invoice(business, user, issued, bad)
    with pytest.raises(InvoiceError, match="too long"):
        cancel_invoice(business, user, issued, "x" * 301)
    assert reload(issued).status == "issued"


def test_cancelled_number_is_never_reused(setup):
    business, user, customer = setup
    first = issue_new(business, user, customer)
    cancel_invoice(business, user, first, "Mistake")
    second = reload(issue_new(business, user, customer))
    assert second.number == expected_number(INVOICE_DATE, 2)


# ------------------------------------------------------- stored data is sound


def test_stored_numbers_add_up_and_match_a_fresh_calculation(setup):
    business, user, customer = setup
    invoice = reload(
        issue_invoice(
            business, user,
            create_draft(business, user, data_for(customer, charges=[ChargeData("Packing", "250.50", "5")])),
        )
    )

    assert sum(i.taxable_value for i in invoice.items) + sum(c.taxable_value for c in invoice.charges) == invoice.taxable_value
    assert sum(i.cgst for i in invoice.items) + sum(c.cgst for c in invoice.charges) == invoice.cgst
    assert sum(i.sgst for i in invoice.items) + sum(c.sgst for c in invoice.charges) == invoice.sgst
    assert sum(i.invoice_discount_share for i in invoice.items) == invoice.invoice_discount
    assert invoice.taxable_value + invoice.total_tax == invoice.total_before_round_off
    assert invoice.total_before_round_off + invoice.round_off == invoice.grand_total

    again = preview_totals(
        business,
        InvoiceData(
            customer_id=invoice.customer_id,
            invoice_date=invoice.invoice_date,
            lines=[
                LineData(i.description, i.unit, i.quantity, i.rate, i.gst_rate,
                         discount_percent=i.discount_percent, discount_amount=i.discount_amount)
                for i in invoice.items
            ],
            charges=[ChargeData(c.label, c.amount, c.gst_rate) for c in invoice.charges],
            discount_percent=invoice.discount_percent,
            discount_amount=invoice.discount_amount,
        ),
    )
    assert again.grand_total == invoice.grand_total
    assert again.total_tax == invoice.total_tax


# --------------------------------------------------------- database guards


def test_database_blocks_bad_invoice_rows(setup):
    business, user, customer = setup

    def invoice(**overrides):
        values = dict(
            business_id=business.id, customer_id=customer.id, status="draft",
            invoice_date=INVOICE_DATE, place_of_supply="27",
        )
        values.update(overrides)
        return Invoice(**values)

    now = datetime.now(timezone.utc)
    bad_rows = [
        invoice(number="INV/26-27/0001"),  # draft par number
        invoice(status="issued", issued_at=now),  # issued par number nahi
        invoice(status="issued", number="X/1", issued_at=None),  # issued par issued_at nahi
        invoice(status="cancelled", number="X/2", issued_at=now),  # cancelled_at nahi
        invoice(status="bogus"),
        invoice(due_date=INVOICE_DATE - timedelta(days=1)),
        invoice(discount_percent=D("101")),
        invoice(grand_total=D("-1")),
    ]
    for bad in bad_rows:
        db.session.add(bad)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    good = invoice(status="issued", number="INV/26-27/9001", issued_at=now)
    db.session.add(good)
    db.session.commit()
    db.session.add(invoice(status="issued", number="INV/26-27/9001", issued_at=now))  # wahi number dobara
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_database_blocks_bad_item_rows(setup):
    business, user, customer = setup
    draft = create_draft(business, user, one_line_data(customer))

    def item(**overrides):
        values = dict(invoice_id=draft.id, position=2, description="x", unit="NOS",
                      quantity=D("1"), rate=D("1"), gst_rate=D("18"))
        values.update(overrides)
        return InvoiceItem(**values)

    for bad in (item(quantity=D("0")), item(rate=D("-1")), item(gst_rate=D("101")), item(position=1)):
        db.session.add(bad)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


# -------------------------------------------------------------- concurrency


def run_in_threads(app, workers, job):
    barrier = threading.Barrier(workers, timeout=60)

    def wrapped(index):
        with app.app_context():
            try:
                barrier.wait()
                return job(index)
            finally:
                db.session.remove()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(wrapped, range(workers)))


def test_many_simultaneous_issues_respect_the_free_plan_limit(setup, app):
    business, user, customer = setup
    draft_ids = [create_draft(business, user, one_line_data(customer)).id for _ in range(9)]
    business_id, user_id = business.id, user.id

    def attempt(index):
        biz = db.session.get(Business, business_id)
        invoice = db.session.get(Invoice, draft_ids[index])
        try:
            return ("ok", issue_invoice(biz, db.session.get(User, user_id), invoice).number)
        except PlanLimitError:
            return ("limit", None)

    results = run_in_threads(app, 9, attempt)

    issued = sorted(number for kind, number in results if kind == "ok")
    assert len(issued) == 5
    assert sum(1 for kind, _ in results if kind == "limit") == 4
    assert issued == [expected_number(INVOICE_DATE, n) for n in range(1, 6)]  # 1 se 5, bina gap ke
    db.session.expire_all()
    assert db.session.scalar(select(InvoiceSequence.last_number)) == 5


def test_only_one_of_many_simultaneous_issues_of_the_same_draft_succeeds(setup, app):
    business, user, customer = setup
    draft_id = create_draft(business, user, one_line_data(customer)).id
    business_id = business.id

    def attempt(_):
        biz = db.session.get(Business, business_id)
        invoice = db.session.get(Invoice, draft_id)
        try:
            return ("ok", issue_invoice(biz, None, invoice).number)
        except InvoiceLockedError:
            return ("locked", None)

    results = run_in_threads(app, 6, attempt)

    assert sorted(kind for kind, _ in results) == ["locked"] * 5 + ["ok"]
    db.session.expire_all()
    assert db.session.scalar(select(InvoiceSequence.last_number)) == 1  # sirf ek number kharch hua
    assert db.session.get(Invoice, draft_id).number == expected_number(INVOICE_DATE, 1)


def test_cancel_and_issue_race_leave_consistent_state(setup, app):
    business, user, customer = setup
    first = issue_new(business, user, customer)
    first_id, business_id = first.id, business.id

    def attempt(_):
        biz = db.session.get(Business, business_id)
        invoice = db.session.get(Invoice, first_id)
        try:
            cancel_invoice(biz, None, invoice, "Race")
            return "cancelled"
        except InvoiceLockedError:
            return "locked"

    results = run_in_threads(app, 5, attempt)
    assert sorted(results) == ["cancelled"] + ["locked"] * 4