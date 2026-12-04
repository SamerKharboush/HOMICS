"""One structured error envelope for the whole API (addendum §8.5, §1.3 J4).

Every error response — including 422 validation errors — uses the shape::

    {"error": {"code": "<string>", "message": "<string>",
               "details": <object>, "job_id": "<string>?"}}
"""
from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    """Base class for errors that map to the structured envelope."""

    status_code = 500
    code = "internal_error"

    def __init__(
        self,
        message: str,
        details: dict | None = None,
        job_id: str | None = None,
        code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}
        self.job_id = job_id
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code

    def body(self) -> dict:
        error: dict = {"code": self.code, "message": self.message, "details": self.details}
        if self.job_id is not None:
            error["job_id"] = self.job_id
        return {"error": error}


class NotFound(ApiError):
    status_code = 404
    code = "not_found"


class Forbidden(ApiError):
    status_code = 403
    code = "forbidden"


class Unauthorized(ApiError):
    status_code = 401
    code = "unauthorized"


class Conflict(ApiError):
    status_code = 409
    code = "conflict"


class EngineNotAvailable(ApiError):
    """Raised by endpoints/handlers whose engine is not implemented yet."""

    status_code = 501
    code = "engine_not_available"


def _envelope(code: str, message: str, details: dict, job_id: str | None = None) -> dict:
    error: dict = {"code": code, "message": message, "details": details}
    if job_id is not None:
        error["job_id"] = job_id
    return {"error": error}


async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.body())


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=_envelope(
            "validation_error", "Request validation failed", {"errors": exc.errors()}
        ),
    )


async def http_error_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {401: "unauthorized", 403: "forbidden", 404: "not_found"}.get(
        exc.status_code, "http_error"
    )
    detail = exc.detail if isinstance(exc.detail, str) else "HTTP error"
    return JSONResponse(
        status_code=exc.status_code,
        content=_envelope(code, detail, {"status_code": exc.status_code}),
    )


def install(app) -> None:
    """Register the single structured-error exception handlers on ``app``."""
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)