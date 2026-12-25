"""Consistent JSON error handling for RoomSplit API."""

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException


class APIError(Exception):
    """Structured application error serialized as {error: {code, message, fields}}."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        fields: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.fields = fields or {}


def error_response(
    code: str,
    message: str,
    status_code: int = 400,
    fields: dict[str, str] | None = None,
):
    return (
        jsonify(
            {
                "error": {
                    "code": code,
                    "message": message,
                    "fields": fields or {},
                }
            }
        ),
        status_code,
    )


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(APIError)
    def handle_api_error(err: APIError):
        return error_response(err.code, err.message, err.status_code, err.fields)

    @app.errorhandler(HTTPException)
    def handle_http_exception(err: HTTPException):
        code = (err.name or "http_error").lower().replace(" ", "_")
        return error_response(code, err.description or "Request failed.", err.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected_error(_err: Exception):
        app.logger.exception("Unhandled server error")
        return error_response("internal_error", "An unexpected error occurred.", 500)
