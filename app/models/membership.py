from sqlalchemy.orm import validates

from ..extensions import db
from .mixins import TimestampMixin


class Role:
    """Business ke andar user ka role. Baad mein naye roles yahan jodenge."""

    OWNER = "owner"
    STAFF = "staff"
    ALL = (OWNER, STAFF)

    # Kaun se roles business profile edit kar sakte hain
    CAN_EDIT_BUSINESS = (OWNER,)


class BusinessMember(TimestampMixin, db.Model):
    """Batata hai: kaun sa user, kaun se business ka, kis role mein."""

    __tablename__ = "business_members"
    __table_args__ = (
        db.UniqueConstraint(
            "business_id", "user_id", name="uq_business_members_business_user"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(
        db.Integer,
        db.ForeignKey("businesses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = db.Column(db.String(20), nullable=False)  # jaan-boojhkar koi default nahi

    business = db.relationship("Business", back_populates="members")
    user = db.relationship("User", back_populates="memberships")

    @validates("role")
    def _validate_role(self, key, value):
        if value not in Role.ALL:
            raise ValueError(f"Invalid role: {value!r}. Allowed: {Role.ALL}")
        return value

    @property
    def can_edit_business(self):
        return self.role in Role.CAN_EDIT_BUSINESS

    def __repr__(self):
        return f"<BusinessMember user={self.user_id} business={self.business_id} role={self.role}>"