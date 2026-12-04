from ..extensions import db
from .mixins import TimestampMixin


class DocType:
    """Kaun sa document. Har type ki apni alag numbering series hoti hai."""

    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    DEBIT_NOTE = "debit_note"
    ALL = (INVOICE, CREDIT_NOTE, DEBIT_NOTE)


class InvoiceSequence(TimestampMixin, db.Model):
    """Ek numbering series ka counter: (business, document type, prefix, financial year).

    Har series ka apna counter hota hai. Prefix badalne par nayi series 0001 se shuru hoti hai
    (Rule 46(b) mein "one or multiple series" ki ijazat hai).
    """

    __tablename__ = "invoice_sequences"
    __table_args__ = (
        db.UniqueConstraint(
            "business_id",
            "doc_type",
            "prefix",
            "fy_start",
            name="uq_invoice_sequences_series",
        ),
        db.CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')", name="doc_type_valid"
        ),
        db.CheckConstraint("last_number >= 0", name="last_number_non_negative"),
        db.CheckConstraint("fy_start >= 2017 AND fy_start <= 2200", name="fy_start_range"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # RESTRICT: business hard-delete ho to numbering history chupchap na mite
    business_id = db.Column(
        db.Integer,
        db.ForeignKey("businesses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    doc_type = db.Column(db.String(20), nullable=False, default=DocType.INVOICE)
    prefix = db.Column(db.String(10), nullable=False)
    fy_start = db.Column(db.Integer, nullable=False)  # financial year ka shuru ka saal: 2026 = 2026-27
    last_number = db.Column(db.Integer, nullable=False, default=0)

    def __repr__(self):
        return f"<InvoiceSequence {self.prefix} {self.fy_start} #{self.last_number}>"