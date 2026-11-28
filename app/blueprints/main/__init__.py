from flask import Blueprint

main_bp = Blueprint("main", __name__)

from . import routes  # noqa: E402,F401  (main_bp ban jaane ke baad import hota hai)