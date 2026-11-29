from flask import jsonify, render_template
from flask_login import login_required
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ...extensions import db
from . import main_bp


@main_bp.route("/")
def index():
    return render_template("index.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html")


@main_bp.route("/health")
def health():
    """Ek simple query chala ke check karta hai ki database connected hai."""
    from flask import current_app

    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        # Asli error server log mein jata hai (debugging ke liye),
        # par user ko sirf generic message dikhta hai (security ke liye).
        current_app.logger.exception("Database health check failed")
        return jsonify(status="error", database="unreachable"), 503
    return jsonify(status="ok", database="connected")