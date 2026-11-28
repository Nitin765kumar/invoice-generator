import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db


@pytest.fixture
def app():
    app = create_app(TestConfig)

    # Safety check: tests galti se real database par na chalein.
    db_name = app.config["SQLALCHEMY_DATABASE_URI"].rsplit("/", 1)[-1]
    assert db_name.endswith("_test_db"), "Tests must use the test database!"

    with app.app_context():
        db.create_all()  # har test ke liye taazi tables
        yield app
        db.session.remove()
        db.drop_all()  # test khatam, tables saaf


@pytest.fixture
def client(app):
    return app.test_client()