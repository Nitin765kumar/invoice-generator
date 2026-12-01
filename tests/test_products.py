from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Business, BusinessMember, ItemType, Product, Role, User
from app.services import product_service
from app.services.gst_catalog import ALLOWED_GST_RATES, is_valid_hsn_sac

PASSWORD = "StrongPass123"

GOODS = {
    "item_type": "goods",
    "name": "Steel Rod",
    "description": "",
    "hsn_sac": "7214",
    "unit": "KGS",
    "rate": "1250.50",
    "gst_rate": "18",
}

SERVICE = {
    "item_type": "service",
    "name": "Website Design",
    "description": "Per project",
    "hsn_sac": "998314",
    "unit": "OTH",
    "rate": "25000",
    "gst_rate": "18",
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


def add_product(client, base=GOODS, **overrides):
    return client.post("/products/new", data={**base, **overrides})


def product_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Product).filter_by(name=name)).scalar_one()


def business_by_name(name):
    db.session.expire_all()
    return db.session.execute(select(Business).filter_by(name=name)).scalar_one()


def product_count():
    db.session.expire_all()
    return db.session.scalar(select(func.count()).select_from(Product))


def add_staff(business_id, email="staff@example.com"):
    user = User(name="Staff Member", email=email)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.flush()
    db.session.add(BusinessMember(user_id=user.id, business_id=business_id, role=Role.STAFF))
    db.session.commit()


# ---------- Catalog rules ----------

def test_allowed_gst_rates_are_the_current_slabs():
    expected = {Decimal(r) for r in ("0", "5", "18", "40", "3", "1.5", "0.25")}
    assert ALLOWED_GST_RATES == expected
    assert Decimal("12") not in ALLOWED_GST_RATES
    assert Decimal("28") not in ALLOWED_GST_RATES


@pytest.mark.parametrize(
    "code, item_type, expected",
    [
        ("7214", "goods", True),
        ("721410", "goods", True),
        ("72141000", "goods", True),
        ("721", "goods", False),
        ("72141", "goods", False),
        ("7214100", "goods", False),
        ("72A4", "goods", False),
        ("998314", "service", True),
        ("123456", "service", False),
        ("99831", "service", False),
        ("9983140", "service", False),
        ("", "goods", False),
    ],
)
def test_hsn_sac_rules(code, item_type, expected):
    assert is_valid_hsn_sac(code, item_type) is expected


# ---------- Access ----------

def test_product_pages_require_login(client):
    assert client.get("/products/").status_code == 302
    assert client.get("/products/new").status_code == 302


def test_empty_list_shows_empty_state(client):
    register(client)
    response = client.get("/products/")
    assert response.status_code == 200
    assert b"No products or services yet" in response.data


# ---------- Create ----------

def test_create_goods_stores_exact_decimals(client):
    register(client)
    response = add_product(client)

    assert response.status_code == 302
    product = product_by_name("Steel Rod")
    assert isinstance(product.rate, Decimal)
    assert product.rate == Decimal("1250.50")
    assert product.gst_rate == Decimal("18.00")
    assert product.item_type == "goods"
    assert product.business_id == business_by_name("Alpha Traders").id


def test_create_service_with_sac(client):
    register(client)
    assert add_product(client, base=SERVICE).status_code == 302
    product = product_by_name("Website Design")
    assert product.is_service
    assert product.hsn_sac == "998314"


def test_zero_rate_and_zero_gst_are_allowed(client):
    register(client)
    response = add_product(client, name="Free Sample", rate="0", gst_rate="0")

    assert response.status_code == 302
    product = product_by_name("Free Sample")
    assert product.rate == Decimal("0.00")
    assert product.gst_rate == Decimal("0.00")


@pytest.mark.parametrize("gst_rate", ["3", "1.5", "0.25", "5", "40"])
def test_special_and_standard_gst_rates_are_saved(client, gst_rate):
    register(client)
    assert add_product(client, gst_rate=gst_rate).status_code == 302
    assert product_by_name("Steel Rod").gst_rate == Decimal(gst_rate)


@pytest.mark.parametrize("gst_rate", ["12", "28", "7", "-5", "100", "abc", ""])
def test_gst_rate_outside_allowed_list_is_rejected(client, gst_rate):
    register(client)
    response = add_product(client, gst_rate=gst_rate)
    assert response.status_code == 200
    assert product_count() == 0


@pytest.mark.parametrize(
    "rate",
    ["10.999", "NaN", "sNaN", "Infinity", "-1", "abc", "", "99999999999"],
)
def test_bad_rates_are_rejected_and_nothing_is_saved(client, rate):
    register(client)
    response = add_product(client, rate=rate)
    assert response.status_code == 200
    assert product_count() == 0


def test_more_than_two_decimals_gives_a_clear_message(client):
    register(client)
    response = add_product(client, rate="10.999")
    assert b"at most 2 decimal places" in response.data


@pytest.mark.parametrize(
    "overrides",
    [
        {"hsn_sac": "72"},
        {"hsn_sac": "7214100"},
        {"hsn_sac": "72A4"},
        {"item_type": "service", "hsn_sac": "123456"},
        {"item_type": "service", "hsn_sac": "99831"},
        {"item_type": "gadget"},
        {"unit": "XYZ"},
        {"name": ""},
    ],
)
def test_invalid_item_details_are_rejected(client, overrides):
    register(client)
    response = add_product(client, **overrides)
    assert response.status_code == 200
    assert product_count() == 0


def test_hsn_is_optional(client):
    register(client)
    assert add_product(client, hsn_sac="").status_code == 302
    assert product_by_name("Steel Rod").hsn_sac is None


def test_form_cannot_override_business_or_archive_fields(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    register(app.test_client(), "beta@example.com", "Beta Stores")
    beta_id = business_by_name("Beta Stores").id

    add_product(client, business_id=str(beta_id), archived_at="2020-01-01")

    product = product_by_name("Steel Rod")
    assert product.business_id == business_by_name("Alpha Traders").id
    assert product.archived_at is None


# ---------- Service layer and database guards ----------

def test_service_rejects_floats_and_bad_rates(client):
    register(client)
    business = business_by_name("Alpha Traders")
    good = {**GOODS, "rate": Decimal("10.50"), "gst_rate": "18"}

    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "rate": 10.1})  # float
    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "rate": Decimal("10.005")})
    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "rate": Decimal("-1")})
    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "rate": Decimal("NaN")})
    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "gst_rate": "12"})
    with pytest.raises(ValueError):
        product_service.create_product(business, {**good, "unit": "XYZ"})
    assert product_count() == 0

    product_service.create_product(business, good)
    assert product_count() == 1


def test_database_check_constraints_block_bad_rows(client):
    register(client)
    business = business_by_name("Alpha Traders")

    db.session.add(
        Product(
            business_id=business.id,
            name="Negative",
            rate=Decimal("-1"),
            gst_rate=Decimal("18"),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

    db.session.add(
        Product(
            business_id=business.id,
            name="Huge GST",
            rate=Decimal("1"),
            gst_rate=Decimal("101"),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_invalid_item_type_is_rejected_by_model():
    with pytest.raises(ValueError):
        Product(item_type="gadget")
    assert Product(item_type=ItemType.SERVICE).item_type == "service"


# ---------- Edit ----------

def test_edit_product_and_dropdown_shows_saved_rate(client):
    register(client)
    add_product(client, gst_rate="1.5")
    product = product_by_name("Steel Rod")

    page = client.get(f"/products/{product.id}/edit").get_data(as_text=True)
    assert "Steel Rod" in page
    assert 'selected value="1.5"' in page  # Decimal('1.50') sahi option se match hua

    response = client.post(
        f"/products/{product.id}/edit",
        data={**GOODS, "name": "Steel Rod 12mm", "rate": "1300", "gst_rate": "18"},
    )
    assert response.status_code == 302
    updated = product_by_name("Steel Rod 12mm")
    assert updated.id == product.id
    assert updated.rate == Decimal("1300.00")


# ---------- Isolation ----------

def test_items_are_never_shown_to_another_business(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_product(client)

    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")
    add_product(other, base=SERVICE)

    alpha_list = client.get("/products/").get_data(as_text=True)
    beta_list = other.get("/products/").get_data(as_text=True)

    assert "Steel Rod" in alpha_list
    assert "Website Design" not in alpha_list
    assert "Website Design" in beta_list
    assert "Steel Rod" not in beta_list


def test_cannot_open_edit_or_archive_another_business_item(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_product(client)
    alpha_item_id = product_by_name("Steel Rod").id

    other = app.test_client()
    register(other, "beta@example.com", "Beta Stores")

    assert other.get(f"/products/{alpha_item_id}/edit").status_code == 404
    edit = other.post(f"/products/{alpha_item_id}/edit", data={**GOODS, "name": "Hacked"})
    assert edit.status_code == 404
    assert other.post(f"/products/{alpha_item_id}/archive").status_code == 404
    assert other.post(f"/products/{alpha_item_id}/restore").status_code == 404

    product = product_by_name("Steel Rod")
    assert product.archived_at is None
    assert product.rate == Decimal("1250.50")


# ---------- Archive and restore ----------

def test_archive_and_restore_item(client):
    register(client)
    add_product(client)
    product = product_by_name("Steel Rod")

    assert client.post(f"/products/{product.id}/archive").status_code == 302
    assert product_by_name("Steel Rod").is_archived

    active = client.get("/products/").get_data(as_text=True)
    archived = client.get("/products/?status=archived").get_data(as_text=True)
    assert "Steel Rod" not in active
    assert "Steel Rod" in archived

    assert client.post(f"/products/{product.id}/restore").status_code == 302
    assert product_by_name("Steel Rod").is_archived is False


def test_archive_requires_post_and_archived_item_cannot_be_edited(client):
    register(client)
    add_product(client)
    product = product_by_name("Steel Rod")

    assert client.get(f"/products/{product.id}/archive").status_code == 405

    client.post(f"/products/{product.id}/archive")
    response = client.get(f"/products/{product.id}/edit")
    assert response.status_code == 302
    assert "status=archived" in response.headers["Location"]


# ---------- Permissions ----------

def test_staff_can_add_and_edit_but_not_archive(client, app):
    register(client, "alpha@example.com", "Alpha Traders")
    add_product(client)
    product = product_by_name("Steel Rod")
    add_staff(business_by_name("Alpha Traders").id)

    staff = app.test_client()
    staff.post("/auth/login", data={"email": "staff@example.com", "password": PASSWORD})

    assert staff.get("/products/").status_code == 200
    assert add_product(staff, base=SERVICE).status_code == 302
    edit = staff.post(
        f"/products/{product.id}/edit", data={**GOODS, "rate": "1400"}
    )
    assert edit.status_code == 302
    assert product_by_name("Steel Rod").rate == Decimal("1400.00")

    assert staff.post(f"/products/{product.id}/archive").status_code == 403
    assert product_by_name("Steel Rod").is_archived is False


def test_product_permissions_in_role_table():
    owner = BusinessMember(user_id=1, business_id=1, role=Role.OWNER)
    staff = BusinessMember(user_id=2, business_id=1, role=Role.STAFF)

    assert owner.can("archive_products")
    assert staff.can("manage_products")
    assert not staff.can("archive_products")


# ---------- Search, filters and pagination ----------

def test_search_by_name_hsn_and_case(client):
    register(client)
    add_product(client)
    add_product(client, base=SERVICE)

    by_name = client.get("/products/?q=steel").get_data(as_text=True)
    assert "Steel Rod" in by_name
    assert "Website Design" not in by_name

    by_sac = client.get("/products/?q=9983").get_data(as_text=True)
    assert "Website Design" in by_sac
    assert "Steel Rod" not in by_sac


def test_search_treats_percent_and_underscore_as_plain_characters(client):
    register(client)
    add_product(client)
    add_product(client, name="Gamma_Item")

    assert "No items match" in client.get("/products/?q=%25").get_data(as_text=True)

    underscore = client.get("/products/?q=_").get_data(as_text=True)
    assert "Gamma_Item" in underscore
    assert "Steel Rod" not in underscore


def test_type_filter(client):
    register(client)
    add_product(client)
    add_product(client, base=SERVICE)

    services = client.get("/products/?type=service").get_data(as_text=True)
    assert "Website Design" in services
    assert "Steel Rod" not in services

    goods = client.get("/products/?type=goods").get_data(as_text=True)
    assert "Steel Rod" in goods
    assert "Website Design" not in goods


def test_pagination_and_bad_parameters(client):
    register(client)
    business = business_by_name("Alpha Traders")
    db.session.add_all(
        [
            Product(
                business_id=business.id,
                name=f"Item {i:02d}",
                rate=Decimal("10.00"),
                gst_rate=Decimal("18.00"),
            )
            for i in range(25)
        ]
    )
    db.session.commit()

    page1 = client.get("/products/").get_data(as_text=True)
    assert "Item 00" in page1
    assert "Item 19" in page1
    assert "Item 24" not in page1

    page2 = client.get("/products/?page=2").get_data(as_text=True)
    assert "Item 24" in page2
    assert "Item 00" not in page2

    for query in ("page=abc", "page=0", "page=999", "status=hacked", "type=hacked"):
        assert client.get(f"/products/?{query}").status_code == 200, query


# ---------- Display ----------

def test_list_shows_indian_rupee_format_and_percent(client):
    register(client)
    add_product(client, rate="1234567.80", gst_rate="1.5")

    html = client.get("/products/").get_data(as_text=True)
    assert "\u20b912,34,567.80" in html
    assert "1.5%" in html


# ---------- Dashboard ----------

def test_dashboard_product_step_updates(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert 'href="/products/new"' in html

    add_product(client)
    html = client.get("/dashboard").get_data(as_text=True)
    assert "1 item saved" in html