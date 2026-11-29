from flask_login import UserMixin
from sqlalchemy import text
from sqlalchemy.orm import validates
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db, login_manager
from .mixins import TimestampMixin


class User(UserMixin, TimestampMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(
        db.Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_admin = db.Column(
        db.Boolean, nullable=False, default=False, server_default=text("false")
    )

    memberships = db.relationship(
        "BusinessMember", back_populates="user", cascade="all, delete-orphan"
    )

    @validates("email")
    def _normalize_email(self, key, value):
        # Hamesha lowercase aur bina extra spaces ke save hoga.
        return value.strip().lower()

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email}>"


@login_manager.user_loader
def load_user(user_id):
    """Flask-Login har request par session ke user id se user wapas laata hai."""
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None