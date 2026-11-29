from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db
from ..models import Business, BusinessMember, Role, User


class EmailAlreadyRegistered(Exception):
    """Is email se account pehle se maujood hai."""


# Unknown email par bhi hum ek hash check karte hain, taaki response time se
# andaza na lage ki email registered hai ya nahi.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def find_user_by_email(email):
    normalized = email.strip().lower()
    return db.session.execute(
        select(User).filter_by(email=normalized)
    ).scalar_one_or_none()


def register_user(name, email, password, business_name):
    """User, uska business aur owner membership ek hi transaction mein banata hai."""
    if find_user_by_email(email) is not None:
        raise EmailAlreadyRegistered(email)

    user = User(name=name, email=email)
    user.set_password(password)
    business = Business(name=business_name)
    membership = BusinessMember(user=user, business=business, role=Role.OWNER)

    try:
        db.session.add_all([user, business, membership])
        db.session.commit()  # teeno ek saath save ho rahe hain
    except IntegrityError:
        # Do log ek saath same email se register karein to database unique
        # constraint rok deta hai. Rollback se aadha data kabhi save nahi hota.
        db.session.rollback()
        raise EmailAlreadyRegistered(email) from None

    return user


def authenticate(email, password):
    """Sahi user return karta hai, warna None. Wajah kabhi bataata nahi."""
    user = find_user_by_email(email)

    if user is None:
        check_password_hash(_DUMMY_HASH, password)  # time barabar rakhne ke liye
        return None

    if not user.check_password(password) or not user.is_active:
        return None

    return user