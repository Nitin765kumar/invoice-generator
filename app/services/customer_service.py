from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import Customer
from .tenant import scoped_select

# Sirf ye fields form se model mein ja sakte hain (whitelist).
# business_id aur archived_at kabhi form se nahi aate.
CUSTOMER_FIELDS = (
    "name",
    "gstin",
    "pan",
    "address_line1",
    "address_line2",
    "city",
    "state_code",
    "pincode",
    "phone",
    "email",
)


class DuplicateGstin(Exception):
    """Is business mein ek active customer ke paas ye GSTIN pehle se hai."""


def _escape_like(text):
    """Search mein % aur _ ko normal characters bana deta hai."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _apply(customer, data):
    for field in CUSTOMER_FIELDS:
        value = data.get(field)
        if isinstance(value, str):
            value = value.strip()
        setattr(customer, field, value or None)

    # PAN khaali ho to GSTIN ke andar se nikal lo (GSTIN ke 3 se 12 characters)
    if customer.gstin and not customer.pan:
        customer.pan = customer.gstin[2:12]


def _gstin_in_use(business, gstin, exclude_id=None):
    stmt = scoped_select(Customer, business).where(
        Customer.gstin == gstin, Customer.archived_at.is_(None)
    )
    if exclude_id is not None:
        stmt = stmt.where(Customer.id != exclude_id)
    return db.session.execute(stmt.limit(1)).first() is not None


def _commit_or_duplicate(gstin):
    try:
        db.session.commit()
    except IntegrityError:
        # Do log ek saath same GSTIN save karein to database ka unique index rok deta hai
        db.session.rollback()
        raise DuplicateGstin(gstin) from None


def create_customer(business, data):
    gstin = (data.get("gstin") or "").strip()
    if gstin and _gstin_in_use(business, gstin):
        raise DuplicateGstin(gstin)

    customer = Customer(business_id=business.id)
    _apply(customer, data)
    db.session.add(customer)
    _commit_or_duplicate(gstin)
    return customer


def update_customer(business, customer, data):
    gstin = (data.get("gstin") or "").strip()
    if gstin and _gstin_in_use(business, gstin, exclude_id=customer.id):
        raise DuplicateGstin(gstin)

    _apply(customer, data)
    _commit_or_duplicate(gstin)
    return customer


def archive_customer(customer):
    customer.archived_at = datetime.now(timezone.utc)
    db.session.commit()


def restore_customer(business, customer):
    if customer.gstin and _gstin_in_use(business, customer.gstin, exclude_id=customer.id):
        raise DuplicateGstin(customer.gstin)

    customer.archived_at = None
    _commit_or_duplicate(customer.gstin)


def search_customers(business, q=None, status="active", page=1, per_page=20):
    """Business ke customers: search, active/archived filter aur pagination."""
    stmt = scoped_select(Customer, business)

    if status == "archived":
        stmt = stmt.where(Customer.archived_at.is_not(None))
    else:
        stmt = stmt.where(Customer.archived_at.is_(None))

    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Customer.name.ilike(pattern, escape="\\"),
                Customer.gstin.ilike(pattern, escape="\\"),
                Customer.city.ilike(pattern, escape="\\"),
                Customer.phone.ilike(pattern, escape="\\"),
                Customer.email.ilike(pattern, escape="\\"),
            )
        )

    stmt = stmt.order_by(func.lower(Customer.name), Customer.id)
    return db.paginate(stmt, page=page, per_page=per_page, error_out=False)


def count_active_customers(business):
    active = scoped_select(Customer, business).where(Customer.archived_at.is_(None))
    return db.session.scalar(select(func.count()).select_from(active.subquery()))