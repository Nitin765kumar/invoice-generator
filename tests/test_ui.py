VALID = {
    "name": "Nitin Kumar",
    "business_name": "Kumar Traders",
    "email": "nitin@example.com",
    "password": "StrongPass123",
    "confirm_password": "StrongPass123",
}


def register(client):
    return client.post("/auth/register", data=VALID)


def test_static_assets_are_served_locally(client):
    paths = [
        "css/app.css",
        "js/app.js",
        "js/customer_form.js",
        "vendor/bootstrap/bootstrap.min.css",
        "vendor/bootstrap/bootstrap.bundle.min.js",
        "vendor/bootstrap-icons/bootstrap-icons.min.css",
        "vendor/bootstrap-icons/fonts/bootstrap-icons.woff2",
    ]
    for path in paths:
        assert client.get(f"/static/{path}").status_code == 200, path


def test_pages_do_not_depend_on_external_cdn(client):
    for url in ("/", "/auth/login", "/auth/register"):
        html = client.get(url).get_data(as_text=True)
        assert "cdn.jsdelivr.net" not in html, url
        assert "googleapis" not in html, url


def test_pages_are_mobile_ready(client):
    html = client.get("/auth/login").get_data(as_text=True)
    assert 'name="viewport"' in html


def test_dashboard_shows_user_business_and_logout_form(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)

    assert "Kumar Traders" in html
    assert "nitin@example.com" in html
    assert 'action="/auth/logout"' in html
    assert 'name="csrf_token"' in html


def test_unbuilt_modules_are_labelled_and_not_clickable(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)

    assert "Soon" in html
    assert 'href="/invoices' not in html
    assert 'href="/payments' not in html
    assert 'href="/reports' not in html


def test_built_modules_are_real_links(client):
    register(client)
    html = client.get("/dashboard").get_data(as_text=True)

    assert 'href="/customers/"' in html
    assert 'href="/products/"' in html
    assert 'href="/business/profile"' in html


def test_error_pages_are_branded(client):
    response = client.get("/no-such-page")
    assert response.status_code == 404
    assert b"404" in response.data
    assert b"Not Found" in response.data