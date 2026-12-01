import os

from dotenv import load_dotenv
from sqlalchemy.pool import NullPool

load_dotenv()  # .env file ki values environment variables mein load karta hai


class Config:
    """Normal (development) settings."""

    APP_NAME = "Invoice Generator"

    SECRET_KEY = os.environ.get("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Session aur cookie security
    SESSION_COOKIE_HTTPONLY = True  # JavaScript cookie nahi padh sakta
    SESSION_COOKIE_SAMESITE = "Lax"  # dusri site se cookie nahi jati
    # HTTPS wale production server par .env mein SESSION_COOKIE_SECURE=1 rakhna.
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # CSRF token 8 ghante tak valid (form khula rahe to bhi error na aaye)
    WTF_CSRF_TIME_LIMIT = 8 * 60 * 60


class TestConfig(Config):
    """Tests ke liye settings: alag test database use hota hai."""

    TESTING = True
    SECRET_KEY = "test-secret-key"
    WTF_CSRF_ENABLED = False
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL")

    # Tests mein connection pool nahi: connection kaam khatam hote hi band ho jata hai,
    # isliye har test ke engine ke connections PostgreSQL ke slots nahi rokte.
    SQLALCHEMY_ENGINE_OPTIONS = {"poolclass": NullPool}