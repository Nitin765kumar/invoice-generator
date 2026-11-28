from flask import Flask

from .config import Config
from .extensions import csrf, db, login_manager, migrate


def create_app(config_class=Config):
    """Application factory: Flask app banata aur configure karke return karta hai."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Galti ho to shuru mein hi saaf message mile, baad mein confusing error nahi.
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is missing. Check your .env file.")
    if not app.config.get("SQLALCHEMY_DATABASE_URI"):
        raise RuntimeError("Database URL is missing. Check your .env file.")

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)

    from . import models  # noqa: F401  (models register hone ke liye zaroori)
    from .blueprints.main import main_bp

    app.register_blueprint(main_bp)

    return app