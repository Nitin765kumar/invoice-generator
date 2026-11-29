from sqlalchemy import func, select

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Business, BusinessMember, Role, User
from app.services import auth_service

VALID = {
    "name": "Nitin Kumar",
    "business_name": "Kumar Traders",
    "email": "nitin@example.com",
    "password": "StrongPass123",
    "confirm_password": "StrongPass123",
}


def register(client, **overrides):
    return client.post("/auth/register", data={**VALID, **overrides})


def login(client, email="nitin@example.com", password="StrongPass123", next_url=None):
    url = "/auth/login"
    if next_url:
        url += f"?next={next_url}"
    return client.post(url, data={"email": email, "password": password})


def count(model):
    return db.session.scalar(select(func.count()).select_from(model))


# ---------- Registration ----------

def test_register_page_loads(client):
    assert client.get("/auth/register").status_code == 200


def test_register_creates_user_business_and_owner_membership(client):
    response = register(client)

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")

    user = db.session.execute(select(User)).scalar_one()
    assert user.email == "nitin@example.com"
    assert user.password_hash != VALID["password"]

    membership = db.session.execute(select(BusinessMember)).scalar_one()
    assert membership.role == Role.OWNER
    assert membership.user_id == user.id
    assert membership.business.name == "Kumar Traders"


def test_register_rejects_duplicate_email_case_insensitive(client, app):
    register(client)

    other = app.test_client()
    response = register(other, email="NITIN@Example.com")

    assert response.status_code == 200
    assert b"already exists" in response.data
    assert count(User) == 1
    assert count(Business) == 1


def test_register_rejects_password_mismatch(client):
    response = register(client, confirm_password="Different123")
    assert response.status_code == 200
    assert b"Passwords do not match" in response.data
    assert count(User) == 0


def test_register_rejects_short_password(client):
    response = register(client, password="short", confirm_password="short")
    assert response.status_code == 200
    assert count(User) == 0


def test_register_rejects_invalid_email(client):
    response = register(client, email="not-an-email")
    assert response.status_code == 200
    assert count(User) == 0


def test_register_is_atomic_when_email_race_happens(client, app, monkeypatch):
    """Do log ek saath register karein: aadha data (business) save nahi hona chahiye."""
    register(client)

    # "Email pehle se hai?" wali check ko chakma do, taaki database ki
    # unique constraint hi akhri bachav ban kar kaam kare.
    monkeypatch.setattr(auth_service, "find_user_by_email", lambda email: None)

    other = app.test_client()
    response = register(other)

    assert response.status_code == 200
    assert b"already exists" in response.data
    assert count(User) == 1
    assert count(Business) == 1
    assert count(BusinessMember) == 1


# ---------- Login ----------

def test_login_success_redirects_to_dashboard(client):
    register(client)
    client.post("/auth/logout")

    response = login(client)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")


def test_login_wrong_password_and_unknown_email_give_same_message(client, app):
    register(client)
    other = app.test_client()

    wrong_password = login(other, password="WrongPassword1")
    unknown_email = login(other, email="nobody@example.com")

    assert wrong_password.status_code == 200
    assert unknown_email.status_code == 200
    assert b"Invalid email or password" in wrong_password.data
    assert b"Invalid email or password" in unknown_email.data


def test_inactive_user_cannot_log_in(client, app):
    register(client)
    user = db.session.execute(select(User)).scalar_one()
    user.is_active = False
    db.session.commit()

    other = app.test_client()
    response = login(other)

    assert response.status_code == 200
    assert b"Invalid email or password" in response.data


def test_login_ignores_external_next_url(client):
    register(client)
    client.post("/auth/logout")

    response = login(client, next_url="https://evil.example/steal")
    assert response.status_code == 302
    location = response.headers["Location"]
    assert "evil" not in location
    assert location.endswith("/dashboard")


def test_login_follows_safe_next_url(client):
    register(client)
    client.post("/auth/logout")

    response = login(client, next_url="/dashboard")
    assert response.headers["Location"].endswith("/dashboard")


# ---------- Access control ----------

def test_dashboard_requires_login(client):
    response = client.get("/dashboard")
    assert response.status_code == 302
    location = response.headers["Location"]
    assert "/auth/login" in location
    assert "next=" in location


def test_dashboard_shows_business_after_login(client):
    register(client)
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert b"Kumar Traders" in response.data


def test_logout_only_allows_post(client):
    register(client)
    assert client.get("/auth/logout").status_code == 405


def test_logout_ends_session(client):
    register(client)
    response = client.post("/auth/logout")
    assert response.status_code == 302

    assert client.get("/dashboard").status_code == 302  # phir login maangega


# ---------- CSRF ----------

def test_csrf_is_enforced_when_enabled():
    class CsrfConfig(TestConfig):
        WTF_CSRF_ENABLED = True

    app = create_app(CsrfConfig)
    response = app.test_client().post(
        "/auth/login", data={"email": "a@example.com", "password": "x"}
    )
    assert response.status_code == 400