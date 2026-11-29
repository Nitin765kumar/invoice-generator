from flask import render_template
from werkzeug.exceptions import HTTPException


def register_error_handlers(app):
    """Saare HTTP errors (404, 403, 405, 500 ...) ek branded page par dikhao."""

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        return (
            render_template(
                "errors/error.html",
                code=error.code,
                name=error.name,
                description=error.description,
            ),
            error.code,
        )