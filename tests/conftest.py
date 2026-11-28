import pytest

from app import create_app
from app.config import TestConfig


@pytest.fixture
def app():
    app = create_app(TestConfig)

    # Safety check: tests galti se real database par na chalein.
    db_name = app.config["SQLALCHEMY_DATABASE_URI"].rsplit("/", 1)[-1]
    assert db_name.endswith("_test_db"), "Tests must use the test database!"

    return app


@pytest.fixture
def client(app):
    return app.test_client()