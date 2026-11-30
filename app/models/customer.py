from sqlalchemy import text

from ..extensions import db
from .mixins import TimestampMixin


class Customer(TimestampMixin, db.Model):
    __tablename__ = "customers"
    __table_args__ = (
        # Ek business mein ek active GSTIN sirf ek customer ka.
        # Archived customers aur bina-GSTIN wale customers is rule se bahar hain.
        db.Index(
            "uq_customers_business_gstin_active",
            "business_id",
            "gstin",
            unique=True,
            postgresql_where=text("gstin IS NOT NULL AND archived_at IS NULL"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    # RESTRICT: business hard-delete ho to customers chupchap delete na hon
    business_id = db.Column(
        db.Integer,
        db.ForeignKey("businesses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    name = db.Column(db.String(150), nullable=False)
    gstin = db.Column(db.String(15))
    pan = db.Column(db.String(10))
    address_line1 = db.Column(db.String(200))
    address_line2 = db.Column(db.String(200))
    city = db.Column(db.String(100))
    state_code = db.Column(db.String(2), nullable=False)  # place of supply ke liye
    pincode = db.Column(db.String(6))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(255))

    # Archive: row hatate nahi, bas archived_at bhar dete hain
    archived_at = db.Column(db.DateTime(timezone=True))

    @property
    def is_archived(self):
        return self.archived_at is not None

    @property
    def registration_type(self):
        """GSTIN hai to registered, nahi to unregistered. Alag se save nahi hota."""
        return "registered" if self.gstin else "unregistered"

    def __repr__(self):
        return f"<Customer {self.name}>"