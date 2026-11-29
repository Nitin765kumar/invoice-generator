import pytest
from flask import g

from app import create_app
from app.config import TestConfig
from app.extensions import db


@pytest.fixture
def app():
    app = create_app(TestConfig)

    # Safety check: tests galti se real database par na chalein.
    db_name = app.config["SQLALCHEMY_DATABASE_URI"].rsplit("/", 1)[-1]
    assert db_name.endswith("_test_db"), "Tests must use the test database!"

    @app.before_request
    def reset_login_cache():
        # Test ek hi app context mein chalta hai, isliye Flask-Login ka cached
        # user (g._login_user) ek request se dusri mein leak ho jata hai.
        # Real server par har request ka apna context hota hai, yahan wahi
        # behaviour banate hain: har request session cookie se user dobara dhoondhe.
        g.pop("_login_user", None)

    with app.app_context():
        db.create_all()  # har test ke liye taazi tables
        yield app
        db.session.remove()
        db.drop_all()  # test khatam, tables saaf


@pytest.fixture
def client(app):
    return app.test_client()