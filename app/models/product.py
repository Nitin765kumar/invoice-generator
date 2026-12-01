from sqlalchemy.orm import validates

from ..extensions import db
from .mixins import TimestampMixin


class ItemType:
    GOODS = "goods"
    SERVICE = "service"
    ALL = (GOODS, SERVICE)


class Product(TimestampMixin, db.Model):
    """Business ka product ya service. Invoice ki line items yahin se aati hain."""

    __tablename__ = "products"
    __table_args__ = (
        # Database level par bhi galat data rokte hain (form par akele bharosa nahi)
        db.CheckConstraint("item_type IN ('goods', 'service')", name="item_type_valid"),
        db.CheckConstraint("rate >= 0", name="rate_non_negative"),
        db.CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="gst_rate_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # RESTRICT: business hard-delete ho to products chupchap delete na hon
    business_id = db.Column(
        db.Integer,
        db.ForeignKey("businesses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    item_type = db.Column(db.String(10), nullable=False, default=ItemType.GOODS)
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.String(500))
    hsn_sac = db.Column(db.String(8))
    unit = db.Column(db.String(5), nullable=False, default="NOS")  # GST UQC code

    # Paise Numeric (Decimal) mein, kabhi float nahi. Rate GST ke bina hai.
    rate = db.Column(db.Numeric(12, 2), nullable=False)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False)

    # Archive: row hatate nahi, bas archived_at bhar dete hain
    archived_at = db.Column(db.DateTime(timezone=True))

    @validates("item_type")
    def _validate_item_type(self, key, value):
        if value not in ItemType.ALL:
            raise ValueError(f"Invalid item type: {value!r}. Allowed: {ItemType.ALL}")
        return value

    @property
    def is_archived(self):
        return self.archived_at is not None

    @property
    def is_service(self):
        return self.item_type == ItemType.SERVICE

    @property
    def gst_rate_choice(self):
        """Dropdown ki value se match karne ke liye: Decimal('5.00') se '5', Decimal('1.50') se '1.5'"""
        return format(self.gst_rate.normalize(), "f")

    def __repr__(self):
        return f"<Product {self.name}>"