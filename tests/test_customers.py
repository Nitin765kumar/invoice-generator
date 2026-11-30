import pytest
from sqlalchemy import func, select

from app.extensions import db
from app.models import Business, BusinessMember, Customer, Role, User
from app.services.tenant import permission_required

# Public sample GSTINs jinka checksum sahi hai (sirf testing ke liye)
VALID_GSTIN = "27AAPFU0939F1ZV"  # Maharashtra (27), PAN AAPFU0939F
OTHER_VALID_GSTIN = "10AAJCR2207E1Z2"  # Bihar (10)

PASSWORD = "StrongPass123"

REGISTERED = {
    "registration_type": "registered",
    "name": "Acme Industries",
    "gstin": VALID_GSTIN,
    "pan": "",
    "address_line1": "Plot 5, MIDC",
    "address_line2": "",
    "city": "Pune",
    "state_code": "27",
    "pincode": "411001",
    "phone": "+91 98765 43210",
    "email": "billing@acme.example",
}

UNREGISTERED = {
    "registration_type": "unregistered",
    "name": "Walk-in Customer",
    "gstin": "",
    "pan": "",
    "address_line1": "",
    "address_line2": "",
    "city": "Lucknow",
    "state_code": "09",
    "pincode": "",
    "phone": "",
    "email": "",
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


def add_customer(client, base=REGISTERED, **overrides):
    return client.post("/customers/new", data={**base, **overrides})


def customer_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Customer).filter_by(name=name)).scalar_one()


def business_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Business).filter_by(name=name)).scalar_one()


def customer_count():
    db.session.expire_all()
    return db.session.scalar(select(func.count()).select_from(Customer))


def add_staff(business_id, email="staff@example.com"):
    user = User(name="Staff Member", email=email)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.flush()
    db.session.add(BusinessMember(user_id=user.id, business_id=business_id, role=Role.STAFF))
    db.session.commit()


# ---------- Access ----------

def test_customer_pages_require_login(client):
    assert client.get("/customers/").status_code == 302
    assert client.get("/customers/new").status_code == 302


def test_empty_list_shows_empty_state(client):
    register(client)
    response = client.get("/customers/")
    assert response.status_code == 200
    assert b"No customers yet" in response.data


# ---------- Create ----------

def test_create_registered_customer(client):
    register(client)
    response = add_customer(client)

    assert response.status_code == 302
    customer = customer_by_name("Acme Industries")
    assert customer.gstin == VALID_GSTIN
    assert customer.pan == "AAPFU0939F"  # GSTIN se nikala gaya
    assert customer.registration_type == "registered"
    assert customer.business_id == business_by_name("Alpha Traders").id


def test_create_unregistered_customer(client):
    register(client)
    response = add_customer(client, base=UNREGISTERED)

    assert response.status_code == 302
    customer = customer_by_name("Walk-in Customer")
    assert customer.gstin is None
    assert customer.registration_type == "unregistered"
    assert customer.address_line1 is None  # khaali = NULL


def test_registered_customer_needs_gstin(client):
    register(client)
    response = add_customer(client, gstin="")

    assert response.status_code == 200
    assert b"GSTIN is required" in response.data
    assert customer_count() == 0


def test_unregistered_customer_cannot_have_gstin(client):
    register(client)
    response = add_customer(client, base=UNREGISTERED, gstin=VALID_GSTIN)

    assert response.status_code == 200
    assert b"Remove the GSTIN" in response.data
    assert customer_count() == 0


def test_invalid_gstin_is_rejected(client):
    register(client)
    response = add_customer(client, gstin="27AAPFU0939F1ZX")

    assert response.status_code == 200
    assert b"valid GSTIN" in response.data
    assert customer_count() == 0


def test_gstin_state_must_match_customer_state(client):
    register(client)
    response = add_customer(client, state_code="09")

    assert response.status_code == 200
    assert b"State must match" in response.data
    assert customer_count() == 0


def test_state_is_required(client):
    register(client)
    response = add_customer(client, base=UNREGISTERED, state_code="")

    assert response.status_code == 200
    assert customer_count() == 0


def test_duplicate_gstin_in_same_business_is_rejected(client):
    register(client)
    add_customer(client)
    response = add_customer(client, name="Acme Duplicate")

    assert response.status_code == 200
    assert b"already exists" in response.data
    assert customer_count() == 1


def test_same_gstin_is_allowed_in_a_different_business(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_customer(client)

    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")
    response = add_customer(other)

    assert response.status_code == 302
    assert customer_count() == 2


def test_form_cannot_override_business_or_archive_fields(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    register(app.test_client(), "beta@example.com", "Beta Stores")
    beta_id = business_by_name("Beta Stores").id

    add_customer(client, business_id=str(beta_id), archived_at="2020-01-01")

    customer = customer_by_name("Acme Industries")
    assert customer.business_id == business_by_name("Alpha Traders").id
    assert customer.archived_at is None


# ---------- Edit ----------

def test_edit_customer(client):
    register(client)
    add_customer(client)
    customer = customer_by_name("Acme Industries")

    page = client.get(f"/customers/{customer.id}/edit")
    assert page.status_code == 200
    assert b"Acme Industries" in page.data

    response = client.post(
        f"/customers/{customer.id}/edit",
        data={**REGISTERED, "name": "Acme Industries Ltd", "city": "Mumbai"},
    )
    assert response.status_code == 302
    updated = customer_by_name("Acme Industries Ltd")
    assert updated.city == "Mumbai"
    assert updated.id == customer.id


# ---------- Isolation ----------

def test_customers_are_never_shown_to_another_business(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_customer(client)

    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")
    add_customer(other, base=UNREGISTERED)

    alpha_list = client.get("/customers/").get_data(as_text=True)
    beta_list = other.get("/customers/").get_data(as_text=True)

    assert "Acme Industries" in alpha_list
    assert "Walk-in Customer" not in alpha_list
    assert "Walk-in Customer" in beta_list
    assert "Acme Industries" not in beta_list


def test_cannot_open_edit_or_archive_another_business_customer(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_customer(client)
    alpha_customer_id = customer_by_name("Acme Industries").id

    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")

    assert other.get(f"/customers/{alpha_customer_id}/edit").status_code == 404
    edit = other.post(
        f"/customers/{alpha_customer_id}/edit", data={**REGISTERED, "name": "Hacked"}
    )
    assert edit.status_code == 404
    assert other.post(f"/customers/{alpha_customer_id}/archive").status_code == 404
    assert other.post(f"/customers/{alpha_customer_id}/restore").status_code == 404

    customer = customer_by_name("Acme Industries")
    assert customer.archived_at is None


# ---------- Archive and restore ----------

def test_archive_and_restore_customer(client):
    register(client)
    add_customer(client)
    customer = customer_by_name("Acme Industries")

    assert client.post(f"/customers/{customer.id}/archive").status_code == 302
    assert customer_by_name("Acme Industries").is_archived

    active = client.get("/customers/").get_data(as_text=True)
    archived = client.get("/customers/?status=archived").get_data(as_text=True)
    assert "Acme Industries" not in active
    assert "Acme Industries" in archived

    assert client.post(f"/customers/{customer.id}/restore").status_code == 302
    assert customer_by_name("Acme Industries").is_archived is False


def test_archive_requires_post(client):
    register(client)
    add_customer(client)
    customer = customer_by_name("Acme Industries")
    assert client.get(f"/customers/{customer.id}/archive").status_code == 405


def test_archived_customer_cannot_be_edited(client):
    register(client)
    add_customer(client)
    customer = customer_by_name("Acme Industries")
    client.post(f"/customers/{customer.id}/archive")

    response = client.get(f"/customers/{customer.id}/edit")
    assert response.status_code == 302
    assert "status=archived" in response.headers["Location"]


def test_archived_gstin_can_be_reused_but_restore_is_then_blocked(client):
    register(client)
    add_customer(client)
    first = customer_by_name("Acme Industries")
    client.post(f"/customers/{first.id}/archive")

    # Archive hone ke baad wahi GSTIN naye customer ko mil sakta hai
    assert add_customer(client, name="Acme New").status_code == 302

    # Par purane ko restore karne par duplicate ban jata, isliye roka jata hai
    response = client.post(f"/customers/{first.id}/restore", follow_redirects=True)
    assert b"already uses this GSTIN" in response.data
    assert customer_by_name("Acme Industries").is_archived


# ---------- Permissions ----------

def test_staff_can_add_and_edit_but_not_archive(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_customer(client)
    customer = customer_by_name("Acme Industries")
    add_staff(business_by_name("Alpha Traders").id)

    staff = app.test_client()
    staff.post("/auth/login", data={"email": "staff@example.com", "password": PASSWORD})

    assert staff.get("/customers/").status_code == 200
    assert staff.get("/customers/new").status_code == 200
    assert add_customer(staff, base=UNREGISTERED).status_code == 302
    edit = staff.post(
        f"/customers/{customer.id}/edit", data={**REGISTERED, "city": "Nashik"}
    )
    assert edit.status_code == 302

    assert staff.post(f"/customers/{customer.id}/archive").status_code == 403
    assert customer_by_name("Acme Industries").is_archived is False


def test_role_permission_table():
    owner = BusinessMember(user_id=1, business_id=1, role=Role.OWNER)
    staff = BusinessMember(user_id=2, business_id=1, role=Role.STAFF)

    assert owner.can("archive_customers")
    assert owner.can("manage_customers")
    assert staff.can("manage_customers")
    assert not staff.can("archive_customers")
    assert not staff.can("edit_business")
    with pytest.raises(KeyError):
        staff.can("does_not_exist")


def test_permission_required_rejects_unknown_permission():
    with pytest.raises(ValueError):
        permission_required("typo_permission")


# ---------- Search and pagination ----------

def test_search_by_name_gstin_and_case(client):
    register(client)
    add_customer(client)
    add_customer(client, base=UNREGISTERED)

    by_name = client.get("/customers/?q=acme").get_data(as_text=True)
    assert "Acme Industries" in by_name
    assert "Walk-in Customer" not in by_name

    by_gstin = client.get("/customers/?q=aapfu0939").get_data(as_text=True)
    assert "Acme Industries" in by_gstin

    by_city = client.get("/customers/?q=lucknow").get_data(as_text=True)
    assert "Walk-in Customer" in by_city
    assert "Acme Industries" not in by_city


def test_search_treats_percent_and_underscore_as_plain_characters(client):
    register(client)
    add_customer(client)
    add_customer(client, base=UNREGISTERED, name="Gamma_Co")

    percent = client.get("/customers/?q=%25").get_data(as_text=True)
    assert "No customers match" in percent

    underscore = client.get("/customers/?q=_").get_data(as_text=True)
    assert "Gamma_Co" in underscore
    assert "Acme Industries" not in underscore


def test_pagination_splits_pages_and_handles_bad_page_numbers(client):
    register(client)
    business = business_by_name("Alpha Traders")
    db.session.add_all(
        [
            Customer(business_id=business.id, name=f"Customer {i:02d}", state_code="27")
            for i in range(25)
        ]
    )
    db.session.commit()

    page1 = client.get("/customers/").get_data(as_text=True)
    assert "Customer 00" in page1
    assert "Customer 19" in page1
    assert "Customer 24" not in page1

    page2 = client.get("/customers/?page=2").get_data(as_text=True)
    assert "Customer 24" in page2
    assert "Customer 00" not in page2

    assert client.get("/customers/?page=abc").status_code == 200
    assert client.get("/customers/?page=0").status_code == 200
    assert client.get("/customers/?page=999").status_code == 200
    assert client.get("/customers/?status=hacked").status_code == 200


# ---------- Dashboard ----------

def test_dashboard_customer_step_updates(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'href="/customers/new"' in html

    add_customer(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert "1 customer saved" in html