from flask import jsonify
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ...extensions import db
from . import main_bp


@main_bp.route("/")
def index():
    return "<h1>Invoice Generator</h1><p>Setup successful.</p>"


@main_bp.route("/health")
def health():
    """Ek simple query chala ke check karta hai ki database connected hai."""
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return jsonify(status="error", database="unreachable"), 503
    return jsonify(status="ok", database="connected")