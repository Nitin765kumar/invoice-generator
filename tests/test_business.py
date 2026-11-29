from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from werkzeug.exceptions import NotFound

from app.extensions import db
from app.models import Business, BusinessMember, Role, User
from app.services.gst_identifiers import is_valid_gstin, is_valid_pan
from app.services.tenant import get_active_membership, get_scoped_or_404, scoped_select

# Public sample GSTINs jinka checksum sahi hai (sirf testing ke liye)
VALID_GSTIN = "27AAPFU0939F1ZV"  # Maharashtra (27), PAN AAPFU0939F
OTHER_VALID_GSTIN = "10AAJCR2207E1Z2"  # Bihar (10)

PASSWORD = "StrongPass123"

PROFILE = {
    "name": "Kumar Traders Pvt Ltd",
    "invoice_prefix": "kt",
    "gstin": VALID_GSTIN,
    "pan": "",
    "address_line1": "12 MG Road",
    "address_line2": "",
    "city": "Mumbai",
    "state_code": "27",
    "pincode": "400001",
    "phone": "+91 98765 43210",
    "email": "accounts@example.com",
}


def register(client, email="alpha@example.com", business_name="Alpha Traders"):
    return client.post(
        "/auth/register",
        data={
            "name": "Test User",
            "business_name": business_name,
            "email": email,
            "password": PASSWORD,
            "confirm_password": PASSWORD,
        },
    )


def save_profile(client, **overrides):
    return client.post("/business/profile", data={**PROFILE, **overrides})


def business_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Business).filter_by(name=name)).scalar_one()


def add_staff(business_id, email="staff@example.com"):
    user = User(name="Staff Member", email=email)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.flush()
    db.session.add(BusinessMember(user_id=user.id, business_id=business_id, role=Role.STAFF))
    db.session.commit()


# ---------- GSTIN / PAN helpers ----------

def test_valid_gstins_are_accepted():
    assert is_valid_gstin(VALID_GSTIN)
    assert is_valid_gstin(OTHER_VALID_GSTIN)


def test_gstin_with_wrong_checksum_is_rejected():
    assert not is_valid_gstin("27AAPFU0939F1ZX")


def test_gstin_with_bad_shape_or_state_is_rejected():
    assert not is_valid_gstin("")
    assert not is_valid_gstin(None)
    assert not is_valid_gstin("27AAPFU0939F1Z")  # chhota
    assert not is_valid_gstin(VALID_GSTIN.lower())  # capital letters chahiye
    assert not is_valid_gstin("99AAPFU0939F1ZV")  # galat state code


def test_pan_validation():
    assert is_valid_pan("AAPFU0939F")
    assert not is_valid_pan("AAPFU09390")
    assert not is_valid_pan("")


# ---------- Business profile page ----------

def test_profile_requires_login(client):
    response = client.get("/business/profile")
    assert response.status_code == 302
    assert "/auth/login" in response.headers["Location"]


def test_owner_can_view_profile(client):
    register(client)
    response = client.get("/business/profile")
    assert response.status_code == 200
    assert b"Alpha Traders" in response.data
    assert b"Save changes" in response.data


def test_owner_can_update_profile(client):
    register(client)
    response = save_profile(client)

    assert response.status_code == 302
    business = business_by_name("Kumar Traders Pvt Ltd")
    assert business.gstin == VALID_GSTIN
    assert business.pan == "AAPFU0939F"  # GSTIN se nikala gaya
    assert business.state_code == "27"
    assert business.invoice_prefix == "KT"  # capital ban gaya
    assert business.address_line2 is None  # khaali = NULL
    assert business.is_profile_complete is True


def test_invalid_gstin_is_rejected_and_nothing_is_saved(client):
    register(client)
    response = save_profile(client, gstin="27AAPFU0939F1ZX")

    assert response.status_code == 200
    assert b"valid GSTIN" in response.data
    assert business_by_name("Alpha Traders").gstin is None


def test_gstin_state_must_match_selected_state(client):
    register(client)
    response = save_profile(client, state_code="09")

    assert response.status_code == 200
    assert b"State must match" in response.data
    assert business_by_name("Alpha Traders").gstin is None


def test_pan_must_match_gstin(client):
    register(client)
    response = save_profile(client, pan="ABCDE1234F")

    assert response.status_code == 200
    assert b"PAN must match" in response.data
    assert business_by_name("Alpha Traders").pan is None


def test_gst_registration_is_optional(client):
    register(client)
    response = save_profile(client, gstin="", pan="")
    assert response.status_code == 302
    assert business_by_name("Kumar Traders Pvt Ltd").gstin is None


@pytest.mark.parametrize("pincode", ["012345", "40001", "4000011", "abcdef"])
def test_invalid_pincode_is_rejected(client, pincode):
    register(client)
    response = save_profile(client, pincode=pincode)
    assert response.status_code == 200
    assert business_by_name("Alpha Traders").pincode is None


def test_invalid_invoice_prefix_is_rejected(client):
    register(client)
    response = save_profile(client, invoice_prefix="TOO/LONG PREFIX")
    assert response.status_code == 200
    assert business_by_name("Alpha Traders").invoice_prefix == "INV"


def test_dashboard_links_to_profile_and_shows_completion(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'href="/business/profile"' in html
    assert "Complete profile" in html

    save_profile(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert "Your business details are saved." in html


# ---------- Business isolation ----------

def test_users_only_ever_change_their_own_business(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")

    save_profile(other, name="Beta Updated")

    assert business_by_name("Beta Updated").city == "Mumbai"
    alpha = business_by_name("Alpha Traders")
    assert alpha.city is None
    assert alpha.gstin is None


def test_profile_page_never_shows_another_business(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")

    html = client.get("/business/profile").get_data(as_text=True)
    assert "Alpha Traders" in html
    assert "Beta Stores" not in html


def test_scoped_select_returns_only_own_business_rows(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    register(app.test_client(), "beta@example.com", "Beta Stores")
    alpha = business_by_name("Alpha Traders")

    rows = db.session.execute(scoped_select(BusinessMember, alpha)).scalars().all()
    assert len(rows) == 1
    assert rows[0].business_id == alpha.id


def test_get_scoped_or_404_blocks_other_business_records(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    register(app.test_client(), "beta@example.com", "Beta Stores")
    alpha = business_by_name("Alpha Traders")
    beta = business_by_name("Beta Stores")

    alpha_member = db.session.execute(
        select(BusinessMember).filter_by(business_id=alpha.id)
    ).scalar_one()
    beta_member = db.session.execute(
        select(BusinessMember).filter_by(business_id=beta.id)
    ).scalar_one()

    assert get_scoped_or_404(BusinessMember, alpha_member.id, alpha).id == alpha_member.id
    with pytest.raises(NotFound):
        get_scoped_or_404(BusinessMember, beta_member.id, alpha)


def test_scoped_select_rejects_tables_without_business_id(app):
    business = Business(name="Any")
    with pytest.raises(TypeError):
        scoped_select(User, business)


# ---------- Permissions ----------

def test_staff_can_view_but_not_edit_profile(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    alpha = business_by_name("Alpha Traders")
    add_staff(alpha.id)

    staff_client = app.test_client()
    staff_client.post(
        "/auth/login", data={"email": "staff@example.com", "password": PASSWORD}
    )

    view = staff_client.get("/business/profile")
    assert view.status_code == 200
    assert b"disabled" in view.data
    assert b"Only the business owner" in view.data
    assert b"Save changes" not in view.data

    edit = save_profile(staff_client)
    assert edit.status_code == 403
    assert business_by_name("Alpha Traders").gstin is None


def test_user_with_deleted_business_has_no_access(client):
    register(client)
    business = business_by_name("Alpha Traders")
    business.deleted_at = datetime.now(timezone.utc)
    db.session.commit()

    assert client.get("/business/profile").status_code == 403
    user = db.session.execute(select(User)).scalar_one()
    assert get_active_membership(user) is None