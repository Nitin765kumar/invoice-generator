from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB

from ..extensions import db
from .mixins import TimestampMixin


class InvoiceStatus:
    DRAFT = "draft"
    ISSUED = "issued"
    CANCELLED = "cancelled"
    ALL = (DRAFT, ISSUED, CANCELLED)


def _money(**kwargs):
    """Paise ka column: Numeric(14, 2), kabhi float nahi."""
    return db.Column(
        db.Numeric(14, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default=text("0"),
        **kwargs,
    )


class Invoice(TimestampMixin, db.Model):
    """Invoice. Draft mein badal sakte ho. Issue hote hi number milta hai aur lock ho jata hai."""

    __tablename__ = "invoices"
    __table_args__ = (
        db.UniqueConstraint("business_id", "doc_type", "number", name="uq_invoices_business_number"),
        db.CheckConstraint("status IN ('draft', 'issued', 'cancelled')", name="status_valid"),
        db.CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')", name="doc_type_valid"
        ),
        # Draft ka number nahi hota, issued aur cancelled ka number hona hi chahiye
        db.CheckConstraint(
            "(status = 'draft' AND number IS NULL) OR (status <> 'draft' AND number IS NOT NULL)",
            name="number_matches_status",
        ),
        db.CheckConstraint("status = 'draft' OR issued_at IS NOT NULL", name="issued_has_timestamp"),
        db.CheckConstraint(
            "(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_matches_status"
        ),
        db.CheckConstraint(
            "due_date IS NULL OR due_date >= invoice_date", name="due_date_not_before_invoice_date"
        ),
        db.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100", name="discount_percent_range"
        ),
        db.CheckConstraint("discount_amount >= 0", name="discount_amount_non_negative"),
        db.CheckConstraint("grand_total >= 0", name="grand_total_non_negative"),
        db.Index("ix_invoices_business_status", "business_id", "status"),
        db.Index("ix_invoices_business_invoice_date", "business_id", "invoice_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # RESTRICT: business ya customer hard-delete ho to invoices chupchap na mitein
    business_id = db.Column(
        db.Integer, db.ForeignKey("businesses.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    customer_id = db.Column(
        db.Integer, db.ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    doc_type = db.Column(db.String(20), nullable=False, default="invoice", server_default="invoice")
    status = db.Column(db.String(10), nullable=False, default=InvoiceStatus.DRAFT)
    number = db.Column(db.String(16))  # issue hone par milta hai (Rule 46(b): 16 character tak)

    invoice_date = db.Column(db.Date, nullable=False)
    due_date = db.Column(db.Date)

    # Tax ka context (draft mein bhi nikalta hai, issue par pakka ho jata hai)
    place_of_supply = db.Column(db.String(2), nullable=False)
    supplier_state = db.Column(db.String(2))
    charge_tax = db.Column(db.Boolean, nullable=False, default=True)
    supply_type = db.Column(db.String(5), nullable=False, default="intra")  # intra / inter / none
    state_tax_name = db.Column(db.String(5), nullable=False, default="SGST")  # SGST ya UTGST

    # Poore invoice ka discount (input)
    discount_percent = db.Column(
        db.Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    discount_amount = db.Column(
        db.Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    notes = db.Column(db.String(1000))
    terms = db.Column(db.String(1000))

    # GST engine ke nikale hue totals. Screen, PDF aur reports sab yahi padhte hain.
    gross_total = _money()
    line_discounts = _money()
    invoice_discount = _money()
    total_discount = _money()
    charges_total = _money()
    taxable_value = _money()
    cgst = _money()
    sgst = _money()
    igst = _money()
    total_tax = _money()
    total_before_round_off = _money()
    round_off = _money()
    grand_total = _money()

    # Issue ke din ki tasveer: baad mein customer ya business badle to bhi invoice wahi rahe
    seller_snapshot = db.Column(JSONB)
    buyer_snapshot = db.Column(JSONB)

    issued_at = db.Column(db.DateTime(timezone=True))
    cancelled_at = db.Column(db.DateTime(timezone=True))
    cancel_reason = db.Column(db.String(300))

    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    issued_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    cancelled_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))

    customer = db.relationship("Customer")
    items = db.relationship(
        "InvoiceItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceItem.position",
    )
    charges = db.relationship(
        "InvoiceCharge",
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceCharge.position",
    )

    @property
    def is_draft(self):
        return self.status == InvoiceStatus.DRAFT

    @property
    def is_issued(self):
        return self.status == InvoiceStatus.ISSUED

    @property
    def is_cancelled(self):
        return self.status == InvoiceStatus.CANCELLED

    def __repr__(self):
        return f"<Invoice {self.number or 'draft'} {self.status}>"


class InvoiceItem(TimestampMixin, db.Model):
    """Invoice ki ek line. Naam, HSN, rate sab us din ki tasveer hain (product badle to bhi yahi rehta hai)."""

    __tablename__ = "invoice_items"
    __table_args__ = (
        db.UniqueConstraint("invoice_id", "position", name="uq_invoice_items_invoice_position"),
        db.CheckConstraint("quantity > 0", name="quantity_positive"),
        db.CheckConstraint("rate >= 0", name="rate_non_negative"),
        db.CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="gst_rate_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(
        db.Integer, db.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id", ondelete="SET NULL"))

    description = db.Column(db.String(500), nullable=False)
    hsn_sac = db.Column(db.String(8))
    unit = db.Column(db.String(5), nullable=False)

    # Input
    quantity = db.Column(db.Numeric(10, 3), nullable=False)
    rate = db.Column(db.Numeric(12, 2), nullable=False)
    discount_percent = db.Column(
        db.Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    discount_amount = db.Column(
        db.Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False)

    # GST engine ka nikala hua hisaab
    gross = _money()
    line_discount = _money()
    invoice_discount_share = _money()
    taxable_value = _money()
    applied_gst_rate = db.Column(
        db.Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    cgst = _money()
    sgst = _money()
    igst = _money()
    tax = _money()
    total = _money()

    invoice = db.relationship("Invoice", back_populates="items")


class InvoiceCharge(TimestampMixin, db.Model):
    """Extra charge (shipping, packing)."""

    __tablename__ = "invoice_charges"
    __table_args__ = (
        db.UniqueConstraint("invoice_id", "position", name="uq_invoice_charges_invoice_position"),
        db.CheckConstraint("amount >= 0", name="amount_non_negative"),
        db.CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="gst_rate_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(
        db.Integer, db.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position = db.Column(db.Integer, nullable=False)
    label = db.Column(db.String(100), nullable=False, default="", server_default="")

    amount = db.Column(db.Numeric(12, 2), nullable=False)
    gst_rate = db.Column(db.Numeric(5, 2), nullable=False)

    taxable_value = _money()
    applied_gst_rate = db.Column(
        db.Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    cgst = _money()
    sgst = _money()
    igst = _money()
    tax = _money()
    total = _money()

    invoice = db.relationship("Invoice", back_populates="charges")