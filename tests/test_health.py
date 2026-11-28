import pytest

from app import create_app
from app.config import TestConfig


def test_index_page(client):
    response = client.get("/")
    assert response.status_code == 200


def test_database_connection(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "database": "connected"}


def test_app_refuses_to_start_without_secret_key():
    class BadConfig(TestConfig):
        SECRET_KEY = None

    with pytest.raises(RuntimeError):
        create_app(BadConfig)