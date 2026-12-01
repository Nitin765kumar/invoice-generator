from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, or_, select

from ..extensions import db
from ..models import ItemType, Product
from .gst_catalog import ALLOWED_GST_RATES, UNIT_CODES
from .money import TWO_PLACES
from .tenant import scoped_select

MAX_AMOUNT = Decimal("9999999999.99")


def _escape_like(text):
    """Search mein % aur _ ko normal characters bana deta hai."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_money(value):
    """Decimal ya string chahiye. float nahi (float mein 0.1 exact nahi hota)."""
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0 or amount > MAX_AMOUNT:
        raise ValueError("rate must be a finite amount between 0 and 9999999999.99")
    if amount != amount.quantize(TWO_PLACES):
        raise ValueError("rate must have at most 2 decimal places")
    return amount.quantize(TWO_PLACES)


def _to_gst_rate(value):
    rate = Decimal(value).quantize(TWO_PLACES)
    if rate not in ALLOWED_GST_RATES:
        raise ValueError(f"gst_rate {value!r} is not an allowed GST rate")
    return rate


def _apply(product, data):
    """Form ka data model mein. Sirf whitelist wale fields, saari values dobara check hoti hain."""
    item_type = data["item_type"]
    if item_type not in ItemType.ALL:
        raise ValueError(f"invalid item_type {item_type!r}")
    unit = data["unit"]
    if unit not in UNIT_CODES:
        raise ValueError(f"invalid unit {unit!r}")

    product.item_type = item_type
    product.name = data["name"].strip()
    product.description = (data.get("description") or "").strip() or None
    product.hsn_sac = (data.get("hsn_sac") or "").strip() or None
    product.unit = unit
    product.rate = _to_money(data["rate"])
    product.gst_rate = _to_gst_rate(data["gst_rate"])


def create_product(business, data):
    product = Product(business_id=business.id)
    _apply(product, data)
    db.session.add(product)
    db.session.commit()
    return product


def update_product(product, data):
    _apply(product, data)
    db.session.commit()
    return product


def archive_product(product):
    product.archived_at = datetime.now(timezone.utc)
    db.session.commit()


def restore_product(product):
    product.archived_at = None
    db.session.commit()


def search_products(business, q=None, status="active", item_type=None, page=1, per_page=20):
    """Business ke products: search, active/archived, type filter aur pagination."""
    stmt = scoped_select(Product, business)

    if status == "archived":
        stmt = stmt.where(Product.archived_at.is_not(None))
    else:
        stmt = stmt.where(Product.archived_at.is_(None))

    if item_type in ItemType.ALL:
        stmt = stmt.where(Product.item_type == item_type)

    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(
            or_(
                Product.name.ilike(pattern, escape="\\"),
                Product.hsn_sac.ilike(pattern, escape="\\"),
                Product.description.ilike(pattern, escape="\\"),
            )
        )

    stmt = stmt.order_by(func.lower(Product.name), Product.id)
    return db.paginate(stmt, page=page, per_page=per_page, error_out=False)


def count_active_products(business):
    active = scoped_select(Product, business).where(Product.archived_at.is_(None))
    return db.session.scalar(select(func.count()).select_from(active.subquery()))