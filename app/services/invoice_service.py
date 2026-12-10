"""Invoice banana, badalna, issue aur cancel karna.

Zindagi: draft (badal sakte ho, delete kar sakte ho, number nahi) -> issued (number mila,
lock) -> cancelled (number rehta hai, kaaran likhna zaroori).

Issue ek hi transaction mein hota hai. Beech mein kuch bhi fail ho (limit, adhoori details,
koi error) to number bhi wapas ho jata hai, isliye gap nahi banta.

Hisaab sirf gst_engine karta hai. Yahan sirf data jodte aur store karte hain, koi paisa nahi ginte.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from ..extensions import db
from ..models import Business, Customer, Invoice, InvoiceCharge, InvoiceItem, Plan, Product
from ..models.invoice import InvoiceStatus
from .gst_catalog import UNIT_CODES, is_valid_hsn_sac
from .gst_engine import ChargeInput, GstEngineError, InvoiceInput, LineInput, calculate_invoice
from .numbering_service import INDIA, next_invoice_number, today_in_india
from .tenant import scoped_select

# Plan ke hisaab se mahine mein kitne invoice issue ho sakte hain (None = koi seema nahi)
PLAN_MONTHLY_LIMITS = {Plan.FREE: 5, Plan.PREMIUM: None}

# Rule 46(e): unregistered customer ko is raashi ya zyada ka invoice ho to uska pata chahiye
UNREGISTERED_ADDRESS_THRESHOLD = Decimal("50000")

DEFAULT_DUE_DAYS = 15

PARTY_FIELDS = (
    "name", "gstin", "pan", "address_line1", "address_line2",
    "city", "state_code", "pincode", "phone", "email",
)


class InvoiceError(ValueError):
    """Invoice ke data ya status mein galti. Message user ko seedha dikhaya ja sakta hai."""


class InvoiceLockedError(InvoiceError):
    """Is status mein ye kaam nahi ho sakta (jaise issue hue invoice ko badalna)."""


class IncompleteDetailsError(InvoiceError):
    """Business ya customer ki koi zaroori detail adhoori hai."""


class PlanLimitError(InvoiceError):
    """Plan ki mahine ki seema poori ho gayi."""


# ---------------------------------------------------------------------- input


@dataclass
class LineData:
    description: str
    unit: str
    quantity: object
    rate: object
    gst_rate: object
    product_id: int = None
    hsn_sac: str = None
    discount_percent: object = "0"
    discount_amount: object = "0"


@dataclass
class ChargeData:
    label: str
    amount: object
    gst_rate: object


@dataclass
class InvoiceData:
    customer_id: int
    invoice_date: date
    lines: list
    due_date: date = None
    charges: list = field(default_factory=list)
    discount_percent: object = "0"
    discount_amount: object = "0"
    notes: str = None
    terms: str = None


def default_due_date(invoice_date):
    return invoice_date + timedelta(days=DEFAULT_DUE_DAYS)


@dataclass
class _Prepared:
    customer: Customer
    invoice_date: date
    lines: list  # (LineData, description, hsn, LineInput)
    charges: list  # (ChargeData, label, ChargeInput)
    engine_input: InvoiceInput
    result: object


# --------------------------------------------------------------- validations


def _load_customer(business, customer_id, must_be_active=True):
    customer = None
    if isinstance(customer_id, int) and not isinstance(customer_id, bool):
        customer = db.session.execute(
            scoped_select(Customer, business).where(Customer.id == customer_id)
        ).scalar_one_or_none()
    if customer is None:
        # Dusre business ka ya na-maujood customer, dono ke liye ek hi message
        raise InvoiceError("Select a valid customer.")
    if must_be_active and customer.is_archived:
        raise InvoiceError("This customer is archived. Restore it before using it on an invoice.")
    return customer


def _check_products(business, lines):
    ids = {line.product_id for line in lines if line.product_id is not None}
    if not ids:
        return
    if not all(isinstance(pid, int) and not isinstance(pid, bool) for pid in ids):
        raise InvoiceError("A selected product was not found.")
    found = {
        product.id
        for product in db.session.scalars(scoped_select(Product, business).where(Product.id.in_(ids)))
    }
    if found != ids:
        # Dusre business ke product ki ID bhejne par bhi yahi message
        raise InvoiceError("A selected product was not found.")


def _check_dates(invoice_date, due_date):
    if isinstance(invoice_date, datetime):
        invoice_date = invoice_date.date()
    if not isinstance(invoice_date, date):
        raise InvoiceError("Enter a valid invoice date.")
    if invoice_date > today_in_india():
        raise InvoiceError("Invoice date cannot be in the future.")
    if due_date is not None:
        if isinstance(due_date, datetime):
            due_date = due_date.date()
        if not isinstance(due_date, date):
            raise InvoiceError("Enter a valid due date.")
        if due_date < invoice_date:
            raise InvoiceError("Due date cannot be before the invoice date.")
    return invoice_date, due_date


def _clean_lines(lines):
    if not lines:
        raise InvoiceError("Add at least one item.")
    cleaned = []
    for index, line in enumerate(lines, start=1):
        label = f"Line {index}"
        description = (line.description or "").strip()
        if not description:
            raise InvoiceError(f"{label}: enter a description.")
        if len(description) > 500:
            raise InvoiceError(f"{label}: the description is too long (500 characters at most).")
        if line.unit not in UNIT_CODES:
            raise InvoiceError(f"{label}: choose a valid unit.")
        hsn = (line.hsn_sac or "").strip() or None
        if hsn and not (is_valid_hsn_sac(hsn, "goods") or is_valid_hsn_sac(hsn, "service")):
            raise InvoiceError(
                f"{label}: HSN / SAC must be 4, 6 or 8 digits (a service SAC is 6 digits starting with 99)."
            )
        try:
            engine_line = LineInput(
                line.quantity, line.rate, line.gst_rate, line.discount_percent, line.discount_amount
            )
        except GstEngineError as error:
            raise InvoiceError(f"{label}: {error}") from error
        cleaned.append((line, description, hsn, engine_line))
    return cleaned


def _clean_charges(charges):
    cleaned = []
    for index, charge in enumerate(charges, start=1):
        label = f"Charge {index}"
        name = (charge.label or "").strip()
        if len(name) > 100:
            raise InvoiceError(f"{label}: the name is too long (100 characters at most).")
        try:
            engine_charge = ChargeInput(charge.amount, charge.gst_rate, name)
        except GstEngineError as error:
            raise InvoiceError(f"{label}: {error}") from error
        cleaned.append((charge, name, engine_charge))
    return cleaned


def _prepare(business, data, customer_must_be_active=True, check_products=True):
    """Saari jaanch aur GST engine ka hisaab. Database mein kuch likhta nahi."""
    customer = _load_customer(business, data.customer_id, must_be_active=customer_must_be_active)
    invoice_date, due_date = _check_dates(data.invoice_date, data.due_date)
    if check_products:
        _check_products(business, data.lines)
    cleaned_lines = _clean_lines(data.lines)
    cleaned_charges = _clean_charges(data.charges)

    # Tax status (rule 7): GSTIN hai to Regular, nahi to Bill of Supply (tax nahi)
    charge_tax = bool(business.gstin)
    if charge_tax and not business.state_code:
        raise IncompleteDetailsError("Add your state to the business profile before creating invoices.")

    try:
        engine_input = InvoiceInput(
            lines=[item[3] for item in cleaned_lines],
            place_of_supply=customer.state_code,
            supplier_state=business.state_code,
            charge_tax=charge_tax,
            discount_percent=data.discount_percent,
            discount_amount=data.discount_amount,
            charges=[item[2] for item in cleaned_charges],
        )
        result = calculate_invoice(engine_input)
    except GstEngineError as error:
        raise InvoiceError(str(error)) from error

    return _Prepared(
        customer=customer,
        invoice_date=invoice_date,
        lines=cleaned_lines,
        charges=cleaned_charges,
        engine_input=engine_input,
        result=result,
    )


# ------------------------------------------------------- store karna (likhna)


def _fill_totals(invoice, result):
    invoice.supply_type = result.supply_type
    invoice.state_tax_name = result.state_tax_name
    for name in (
        "gross_total", "line_discounts", "invoice_discount", "total_discount", "charges_total",
        "taxable_value", "cgst", "sgst", "igst", "total_tax", "total_before_round_off",
        "round_off", "grand_total",
    ):
        setattr(invoice, name, getattr(result, name))


def _fill_item_result(item, line_result):
    item.gross = line_result.gross
    item.line_discount = line_result.line_discount
    item.invoice_discount_share = line_result.invoice_discount
    item.taxable_value = line_result.taxable_value
    item.applied_gst_rate = line_result.gst_rate
    item.cgst = line_result.cgst
    item.sgst = line_result.sgst
    item.igst = line_result.igst
    item.tax = line_result.tax
    item.total = line_result.total


def _fill_charge_result(charge, charge_result):
    charge.taxable_value = charge_result.taxable_value
    charge.applied_gst_rate = charge_result.gst_rate
    charge.cgst = charge_result.cgst
    charge.sgst = charge_result.sgst
    charge.igst = charge_result.igst
    charge.tax = charge_result.tax
    charge.total = charge_result.total


def _populate(invoice, business, data, prepared):
    """Header, lines, charges aur totals likhta hai (naye items ke saath)."""
    engine_input, result = prepared.engine_input, prepared.result

    invoice.customer_id = prepared.customer.id
    invoice.invoice_date = prepared.invoice_date
    invoice.due_date = _check_dates(prepared.invoice_date, data.due_date)[1]
    invoice.place_of_supply = prepared.customer.state_code
    invoice.supplier_state = business.state_code
    invoice.charge_tax = engine_input.charge_tax
    invoice.discount_percent = engine_input.discount_percent
    invoice.discount_amount = engine_input.discount_amount
    invoice.notes = (data.notes or "").strip()[:1000] or None
    invoice.terms = (data.terms or "").strip()[:1000] or None
    _fill_totals(invoice, result)

    items = []
    for position, (cleaned, engine_line, line_result) in enumerate(
        zip(prepared.lines, engine_input.lines, result.lines), start=1
    ):
        line, description, hsn, _ = cleaned
        item = InvoiceItem(
            position=position,
            product_id=line.product_id,
            description=description,
            hsn_sac=hsn,
            unit=line.unit,
            quantity=engine_line.quantity,
            rate=engine_line.rate,
            discount_percent=engine_line.discount_percent,
            discount_amount=engine_line.discount_amount,
            gst_rate=engine_line.gst_rate,
        )
        _fill_item_result(item, line_result)
        items.append(item)

    charges = []
    for position, (cleaned, engine_charge, charge_result) in enumerate(
        zip(prepared.charges, engine_input.charges, result.charges), start=1
    ):
        charge = InvoiceCharge(
            position=position,
            label=cleaned[1],
            amount=engine_charge.amount,
            gst_rate=engine_charge.gst_rate,
        )
        _fill_charge_result(charge, charge_result)
        charges.append(charge)

    invoice.items = items
    invoice.charges = charges


def _commit():
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def _lock_invoice(business, invoice):
    """Invoice ki row lock karke taaza halat laata hai. Do log ek saath badlein to ek ko rukna padta hai."""
    fresh = db.session.execute(
        select(Invoice)
        .where(Invoice.id == invoice.id, Invoice.business_id == business.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if fresh is None:
        raise InvoiceError("Invoice not found.")
    db.session.expire(fresh, ["items", "charges"])
    return fresh


def _require_status(invoice, expected, message):
    if invoice.status != expected:
        raise InvoiceLockedError(message)


# ----------------------------------------------------------------- preview


def preview_totals(business, data):
    """Sirf hisaab dikhane ke liye. Kuch save ya allocate nahi hota."""
    return _prepare(business, data).result


# ------------------------------------------------------------------- draft


def create_draft(business, user, data):
    prepared = _prepare(business, data)
    invoice = Invoice(
        business_id=business.id,
        status=InvoiceStatus.DRAFT,
        created_by_id=getattr(user, "id", None),
    )
    _populate(invoice, business, data, prepared)
    db.session.add(invoice)
    _commit()
    return invoice


def update_draft(business, invoice, data):
    try:
        invoice = _lock_invoice(business, invoice)
        _require_status(invoice, InvoiceStatus.DRAFT, "Only a draft invoice can be edited.")
        prepared = _prepare(business, data)

        # Pehle purani lines hatao (flush), phir nayi daalo: (invoice, position) unique hai
        invoice.items.clear()
        invoice.charges.clear()
        db.session.flush()
        _populate(invoice, business, data, prepared)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return invoice


def delete_draft(business, invoice):
    try:
        invoice = _lock_invoice(business, invoice)
        _require_status(invoice, InvoiceStatus.DRAFT, "Only a draft invoice can be deleted.")
        db.session.delete(invoice)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


# ------------------------------------------------------------------- issue


def _data_from_invoice(invoice):
    return InvoiceData(
        customer_id=invoice.customer_id,
        invoice_date=invoice.invoice_date,
        due_date=invoice.due_date,
        lines=[
            LineData(
                description=item.description,
                unit=item.unit,
                quantity=item.quantity,
                rate=item.rate,
                gst_rate=item.gst_rate,
                product_id=item.product_id,
                hsn_sac=item.hsn_sac,
                discount_percent=item.discount_percent,
                discount_amount=item.discount_amount,
            )
            for item in invoice.items
        ],
        charges=[
            ChargeData(label=charge.label, amount=charge.amount, gst_rate=charge.gst_rate)
            for charge in invoice.charges
        ],
        discount_percent=invoice.discount_percent,
        discount_amount=invoice.discount_amount,
        notes=invoice.notes,
        terms=invoice.terms,
    )


def _party_snapshot(party):
    return {name: getattr(party, name) for name in PARTY_FIELDS}


def _month_bounds_ist(now):
    start = datetime(now.year, now.month, 1, tzinfo=INDIA)
    end = datetime(now.year + (now.month == 12), now.month % 12 + 1, 1, tzinfo=INDIA)
    return start, end


def issued_this_month(business):
    """Is mahine (IST) issue hue invoices. Cancelled bhi ginte hain, unka number kharch ho chuka."""
    start, end = _month_bounds_ist(datetime.now(INDIA))
    in_month = scoped_select(Invoice, business).where(
        Invoice.issued_at >= start, Invoice.issued_at < end
    )
    return db.session.scalar(select(func.count()).select_from(in_month.subquery()))


def _check_plan_limit(business):
    limit = PLAN_MONTHLY_LIMITS.get(business.plan, PLAN_MONTHLY_LIMITS[Plan.FREE])
    if limit is not None and issued_this_month(business) >= limit:
        raise PlanLimitError(
            f"Your plan allows {limit} invoices a month and you have reached it. "
            "Your drafts and existing invoices stay available."
        )


def _check_customer_details(customer, result):
    """Rule 46(e): unregistered customer ko 50,000 ya zyada ka invoice ho to uska pata zaroori."""
    if customer.gstin:
        return
    if result.taxable_value >= UNREGISTERED_ADDRESS_THRESHOLD and not (customer.address_line1 or "").strip():
        raise IncompleteDetailsError(
            "Add the customer's address before issuing an invoice of Rs 50,000 or more "
            "to an unregistered customer (GST Rule 46)."
        )


def issue_invoice(business, user, invoice):
    """Draft ko issue karta hai: number, hisaab, snapshot aur lock, sab ek transaction mein."""
    try:
        # Is business ke issue ek-ek karke chalte hain (plan ki seema sahi ginne ke liye)
        db.session.execute(select(Business.id).where(Business.id == business.id).with_for_update())

        invoice = _lock_invoice(business, invoice)
        _require_status(invoice, InvoiceStatus.DRAFT, "This invoice has already been issued.")

        prepared = _prepare(
            business, _data_from_invoice(invoice), customer_must_be_active=True, check_products=False
        )
        _check_customer_details(prepared.customer, prepared.result)
        _check_plan_limit(business)

        # Taaza hisaab store (guard: koi purana ya galat total issue na ho)
        _fill_totals(invoice, prepared.result)
        for item, line_result in zip(invoice.items, prepared.result.lines):
            _fill_item_result(item, line_result)
        for charge, charge_result in zip(invoice.charges, prepared.result.charges):
            _fill_charge_result(charge, charge_result)
        invoice.place_of_supply = prepared.customer.state_code
        invoice.supplier_state = business.state_code
        invoice.charge_tax = prepared.engine_input.charge_tax

        issued = next_invoice_number(business, invoice.invoice_date)

        invoice.seller_snapshot = _party_snapshot(business)
        invoice.buyer_snapshot = _party_snapshot(prepared.customer)
        invoice.number = issued.number
        invoice.status = InvoiceStatus.ISSUED
        invoice.issued_at = datetime.now(timezone.utc)
        invoice.issued_by_id = getattr(user, "id", None)
        db.session.commit()
    except Exception:
        db.session.rollback()  # number bhi wapas, koi gap nahi
        raise
    return invoice


# ------------------------------------------------------------------ cancel


def cancel_invoice(business, user, invoice, reason):
    reason = (reason or "").strip()
    if not reason:
        raise InvoiceError("Enter a reason for cancelling this invoice.")
    if len(reason) > 300:
        raise InvoiceError("The reason is too long (300 characters at most).")

    try:
        invoice = _lock_invoice(business, invoice)
        if invoice.status == InvoiceStatus.CANCELLED:
            raise InvoiceLockedError("This invoice is already cancelled.")
        _require_status(invoice, InvoiceStatus.ISSUED, "Only an issued invoice can be cancelled.")

        invoice.status = InvoiceStatus.CANCELLED
        invoice.cancelled_at = datetime.now(timezone.utc)
        invoice.cancel_reason = reason
        invoice.cancelled_by_id = getattr(user, "id", None)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return invoice