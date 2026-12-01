from flask import Flask
from flask_login import current_user

from .config import Config
from .errors import register_error_handlers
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

    # Login zaroori page par bina login aaye to yahan bhejo
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to continue."
    login_manager.login_message_category = "warning"

    from . import models  # noqa: F401  (models register hone ke liye zaroori)
    from .blueprints.auth import auth_bp
    from .blueprints.business import business_bp
    from .blueprints.customers import customers_bp
    from .blueprints.main import main_bp
    from .blueprints.products import products_bp
    from .services.gst_identifiers import STATE_CODES
    from .services.money import format_inr, format_percent

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(business_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(products_bp)

    register_error_handlers(app)

    # Templates mein: {{ code | state_name }}, {{ amount | inr }}, {{ rate | gst_percent }}
    app.add_template_filter(
        lambda code: STATE_CODES.get(code, code or ""), "state_name"
    )
    app.add_template_filter(format_inr, "inr")
    app.add_template_filter(format_percent, "gst_percent")

    @app.context_processor
    def inject_globals():
        """Har template mein app_name, current_business aur current_membership milte hain."""
        from .services.tenant import get_active_membership

        context = {
            "app_name": app.config["APP_NAME"],
            "current_membership": None,
            "current_business": None,
        }
        if current_user.is_authenticated:
            membership = get_active_membership(current_user)
            if membership is not None:
                context["current_membership"] = membership
                context["current_business"] = membership.business
        return context

    return app