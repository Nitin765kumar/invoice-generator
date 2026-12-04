import re

from sqlalchemy import func, select

from app.extensions import db
from app.models import Business, InvoiceSequence
from app.services.numbering_service import (
    financial_year_label,
    financial_year_start,
    today_in_india,
)

PASSWORD = "StrongPass123"

PROFILE = {
    "name": "Kumar Traders Pvt Ltd",
    "invoice_prefix": "kt",
    "gstin": "27AAPFU0939F1ZV",
    "pan": "",
    "address_line1": "12 MG Road",
    "address_line2": "",
    "city": "Mumbai",
    "state_code": "27",
    "pincode": "400001",
    "phone": "+91 98765 43210",
    "email": "accounts@example.com",
}


def register(client):
    return client.post(
        "/auth/register",
        data={
            "name": "Test User",
            "business_name": "Alpha Traders",
            "email": "alpha@example.com",
            "password": PASSWORD,
            "confirm_password": PASSWORD,
        },
    )


def save_profile(client, **overrides):
    return client.post("/business/profile", data={**PROFILE, **overrides})


def business_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Business).filter_by(name=name)).scalar_one()


def current_label():
    return financial_year_label(financial_year_start(today_in_india()))


def test_profile_shows_next_invoice_number_with_default_prefix(client):
    register(client)
    html = client.get("/business/profile").get_data(as_text=True)
    assert f"INV/{current_label()}/0001" in html


def test_next_number_follows_the_saved_prefix(client):
    register(client)
    save_profile(client, invoice_prefix="kt")
    html = client.get("/business/profile").get_data(as_text=True)
    assert f"KT/{current_label()}/0001" in html


def test_viewing_the_profile_never_uses_up_numbers(client):
    register(client)
    for _ in range(3):
        client.get("/business/profile")

    db.session.expire_all()
    assert db.session.scalar(select(func.count()).select_from(InvoiceSequence)) == 0


def test_prefix_longer_than_five_is_rejected(client):
    register(client)
    response = save_profile(client, invoice_prefix="ABCDEF")

    assert response.status_code == 200
    assert b"1 to 5" in response.data
    assert business_by_name("Alpha Traders").invoice_prefix == "INV"


def test_five_character_prefix_is_accepted_and_uppercased(client):
    register(client)
    assert save_profile(client, invoice_prefix="abcde").status_code == 302
    assert business_by_name("Kumar Traders Pvt Ltd").invoice_prefix == "ABCDE"


def test_prefix_input_has_a_five_character_limit(client):
    register(client)
    html = client.get("/business/profile").get_data(as_text=True)
    assert re.search(r'id="invoice_prefix"[^>]*maxlength="5"', html)


def test_old_long_prefix_gets_a_helpful_message_instead_of_a_number(client):
    register(client)
    business = business_by_name("Alpha Traders")
    business.invoice_prefix = "OLDLONGPFX"
    db.session.commit()

    response = client.get("/business/profile")
    assert response.status_code == 200
    assert b"to see your next invoice number" in response.data