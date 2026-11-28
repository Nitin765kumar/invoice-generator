from sqlalchemy import func

from ..extensions import db


class TimestampMixin:
    """Har table mein created_at aur updated_at columns jodta hai.

    Time database khud set karta hai (func.now()), isliye app server ki
    clock par depend nahi karta.
    """

    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )