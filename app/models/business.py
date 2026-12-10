from ..extensions import db
from .mixins import TimestampMixin


class Plan:
    """Business ka plan. Mahine ke invoice ki seema isi se tay hoti hai (invoice_service dekho)."""

    FREE = "free"
    PREMIUM = "premium"
    ALL = (FREE, PREMIUM)


class Business(TimestampMixin, db.Model):
    __tablename__ = "businesses"
    __table_args__ = (
        db.CheckConstraint("plan IN ('free', 'premium')", name="plan_valid"),
    )

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    gstin = db.Column(db.String(15))
    pan = db.Column(db.String(10))
    address_line1 = db.Column(db.String(200))
    address_line2 = db.Column(db.String(200))
    city = db.Column(db.String(100))
    state_code = db.Column(db.String(2))  # GST state code, jaise "09" = Uttar Pradesh
    pincode = db.Column(db.String(6))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(255))
    invoice_prefix = db.Column(db.String(10), nullable=False, default="INV")
    plan = db.Column(
        db.String(10), nullable=False, default=Plan.FREE, server_default=Plan.FREE
    )

    # Soft delete: row hatate nahi, bas deleted_at bhar dete hain (retention ke liye).
    deleted_at = db.Column(db.DateTime(timezone=True))

    members = db.relationship(
        "BusinessMember", back_populates="business", cascade="all, delete-orphan"
    )

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    @property
    def is_profile_complete(self):
        """Invoice banane ke liye jo basic details chahiye, wo bhari hain ya nahi."""
        required = (
            self.name,
            self.address_line1,
            self.city,
            self.state_code,
            self.pincode,
        )
        return all(required)

    def __repr__(self):
        return f"<Business {self.name}>"