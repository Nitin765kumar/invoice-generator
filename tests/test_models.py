import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Business, BusinessMember, Role, User


def make_user(email="owner@example.com"):
    user = User(name="Test Owner", email=email)
    user.set_password("CorrectHorse123")
    return user


def test_password_is_hashed_not_stored_plain(app):
    user = make_user()
    assert user.password_hash != "CorrectHorse123"
    assert user.check_password("CorrectHorse123") is True
    assert user.check_password("wrong-password") is False


def test_email_is_normalized_to_lowercase(app):
    user = make_user("  Owner@Example.COM ")
    assert user.email == "owner@example.com"


def test_email_must_be_unique(app):
    db.session.add(make_user("same@example.com"))
    db.session.commit()

    db.session.add(make_user("SAME@example.com"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_new_user_defaults(app):
    user = make_user()
    db.session.add(user)
    db.session.commit()

    assert user.is_active is True
    assert user.is_admin is False
    assert user.created_at is not None


def test_business_with_owner_membership(app):
    user = make_user()
    business = Business(name="Kumar Traders")
    membership = BusinessMember(user=user, business=business, role=Role.OWNER)
    db.session.add_all([user, business, membership])
    db.session.commit()

    assert business.invoice_prefix == "INV"
    assert business.is_deleted is False
    assert business.members[0].user.email == "owner@example.com"
    assert user.memberships[0].role == "owner"


def test_same_user_cannot_join_business_twice(app):
    user = make_user()
    business = Business(name="Kumar Traders")
    db.session.add_all([user, business])
    db.session.commit()

    db.session.add(
        BusinessMember(user_id=user.id, business_id=business.id, role=Role.OWNER)
    )
    db.session.commit()

    db.session.add(
        BusinessMember(user_id=user.id, business_id=business.id, role=Role.STAFF)
    )
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_invalid_role_is_rejected(app):
    with pytest.raises(ValueError):
        BusinessMember(user_id=1, business_id=1, role="superhero")