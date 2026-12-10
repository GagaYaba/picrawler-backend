"""Error responses in ``application/problem+json`` (RFC 9457).

The domain does not know HTTP: this module translates its errors, and the framework
errors, into problem details. ``type`` has the form ``urn:peewee:problem:<slug>``.
"""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from picrawler_backend.domain import EmergencyStopActiveError, SafetyLimitError

PROBLEM_MEDIA_TYPE = "application/problem+json"
TYPE_PREFIX = "urn:peewee:problem:"

# Status -> (slug, title) for errors raised by the framework or by the routes.
KNOWN_PROBLEMS: dict[int, tuple[str, str]] = {
    400: ("malformed-request", "Requête mal formée"),
    401: ("unauthorized", "Non authentifié"),
    404: ("not-found", "Ressource introuvable"),
    405: ("method-not-allowed", "Méthode non autorisée"),
    406: ("not-acceptable", "Format demandé non disponible"),
    409: ("emergency-stop-active", "Arrêt d'urgence enclenché"),
    415: ("unsupported-media-type", "Format envoyé non pris en charge"),
}


class ApiProblem(Exception):  # noqa: N818 - named after the RFC term, not an "Error"
    """An error to send as a problem detail."""

    def __init__(
        self,
        status: int,
        *,
        detail: str | None = None,
        errors: list[dict[str, str]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or str(status))
        self.status = status
        self.detail = detail
        self.errors = errors
        self.headers = headers


def problem_response(
    status: int,
    slug: str | None,
    title: str,
    *,
    detail: str | None = None,
    errors: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a problem response. ``slug`` None gives ``about:blank`` (RFC 9457)."""
    body: dict[str, Any] = {
        "type": f"{TYPE_PREFIX}{slug}" if slug else "about:blank",
        "title": title,
        "status": status,
    }
    if detail:
        body["detail"] = detail
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, headers=headers, media_type=PROBLEM_MEDIA_TYPE)


def json_pointer(parts: list[str]) -> str:
    """JSON Pointer (RFC 6901) in URI fragment form, for example ``#/speed``."""
    return "#" + "".join("/" + part.replace("~", "~0").replace("/", "~1") for part in parts)


def _field_detail(error: dict[str, Any]) -> str:
    kind = error["type"]
    if kind == "missing":
        return "champ obligatoire"
    if kind == "greater_than_equal":
        return f"doit valoir au moins {error['ctx']['ge']}"
    if kind == "less_than_equal":
        return f"doit valoir au plus {error['ctx']['le']}"
    if kind in ("literal_error", "enum"):
        return "valeur non prise en charge"
    if kind == "extra_forbidden":
        return "champ inconnu"
    if kind.endswith("_type") or kind.endswith("_parsing"):
        return "type de valeur invalide"
    return "valeur invalide"


def _pointer_of(error: dict[str, Any]) -> str:
    kind = error["type"]
    if kind.startswith("union_tag"):
        return json_pointer(["type"])
    # loc is ("body", [union tag,] field, ...): the union tag is not part of the JSON document.
    parts = [str(part) for part in error["loc"][1:]]
    if len(parts) > 1 and parts[0] in ("walk", "turn"):
        parts = parts[1:]
    return json_pointer(parts)


def validation_problem(errors: list[dict[str, Any]]) -> JSONResponse:
    """400 for an unreadable body, 422 with ``errors[]`` for invalid values."""
    if any(
        e["type"] == "json_invalid" or (e["type"] == "missing" and e["loc"] == ("body",))
        for e in errors
    ):
        slug, title = KNOWN_PROBLEMS[400]
        return problem_response(400, slug, title)
    return problem_response(
        422,
        "validation-failed",
        "Valeurs invalides",
        errors=[{"pointer": _pointer_of(e), "detail": _field_detail(e)} for e in errors],
    )


def install_error_handlers(app: FastAPI) -> None:
    """Make every error of the app a problem detail."""

    @app.exception_handler(ApiProblem)
    async def api_problem_handler(_: Request, problem: ApiProblem) -> JSONResponse:
        slug, title = KNOWN_PROBLEMS[problem.status]
        return problem_response(
            problem.status,
            slug,
            title,
            detail=problem.detail,
            errors=problem.errors,
            headers=problem.headers,
        )

    @app.exception_handler(SafetyLimitError)
    async def safety_limit_handler(_: Request, error: SafetyLimitError) -> JSONResponse:
        # Only the speed rule raises this error today.
        return problem_response(
            422,
            "speed-out-of-range",
            "Vitesse hors plage",
            detail="la vitesse doit être comprise entre 20 et 70",
            errors=[
                {"pointer": json_pointer(["speed"]), "detail": "doit être comprise entre 20 et 70"}
            ],
        )

    @app.exception_handler(EmergencyStopActiveError)
    async def emergency_stop_handler(_: Request, __: EmergencyStopActiveError) -> JSONResponse:
        slug, title = KNOWN_PROBLEMS[409]
        return problem_response(409, slug, title, detail="l'arrêt d'urgence est enclenché")

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, error: RequestValidationError) -> JSONResponse:
        return validation_problem(list(error.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_: Request, error: StarletteHTTPException) -> JSONResponse:
        known = KNOWN_PROBLEMS.get(error.status_code)
        slug, title = known if known else (None, HTTPStatus(error.status_code).phrase)
        # Headers such as Allow (405) are kept; the framework detail text is not echoed.
        return problem_response(error.status_code, slug, title, headers=dict(error.headers or {}))

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_: Request, __: Exception) -> JSONResponse:
        # Sober body: the stack trace stays in the server log, never in the response.
        return problem_response(500, None, "Internal Server Error")
