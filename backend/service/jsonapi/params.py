"""JSON:API 1.1 query parameter binding for the journals collection."""

from __future__ import annotations

from functools import lru_cache

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model

from common.config import SETTINGS
from service.admin.runtime import runtime_settings
from service.jsonapi.errors import journal_query_error

# Read from `SETTINGS` at import so a module reload with a new environment
# rebuilds `JournalParams` with the new bounds.
_THRESHOLD_DEFAULT = SETTINGS.threshold_default
_THRESHOLD_MIN = SETTINGS.threshold_min
_THRESHOLD_MAX = SETTINGS.threshold_max


def _build_params_model(
    threshold_default: float,
    threshold_min: float,
    threshold_max: float,
    n_results: int,
) -> type[BaseModel]:
    """Build the validation model for the current runtime bounds."""
    return create_model(
        "JournalParams",
        __config__=ConfigDict(populate_by_name=True, str_strip_whitespace=True),
        q=(
            str,
            Field(
                ..., alias="filter[q]", min_length=1, max_length=512,
                description="Free-text search query (Indonesian or English).",
            ),
        ),
        threshold=(
            float,
            Field(
                default=threshold_default,
                alias="filter[threshold]",
                ge=threshold_min,
                le=threshold_max,
                description="Minimum similarity (1 - cosine distance). Higher = stricter.",
            ),
        ),
        size=(
            int,
            Field(
                default=10, alias="page[size]", ge=1, le=n_results,
                description="Page size, 1..SEARCH_N_RESULTS.",
            ),
        ),
        number=(
            int,
            Field(default=1, alias="page[number]", ge=1),
        ),
    )


JournalParams = _build_params_model(
    _THRESHOLD_DEFAULT, _THRESHOLD_MIN, _THRESHOLD_MAX, SETTINGS.n_results
)


@lru_cache(maxsize=16)
def _params_model_for(
    threshold_default: float,
    threshold_min: float,
    threshold_max: float,
    n_results: int,
) -> type[BaseModel]:
    return _build_params_model(
        threshold_default, threshold_min, threshold_max, n_results
    )


def bind_journals_params(request: Request) -> BaseModel | JSONResponse:
    """Bind query params against the live runtime bounds, or return a 422.

    FastAPI binds a `BaseModel` dependency as a body model, which ignores the
    field aliases and looks for `q` instead of `filter[q]`. Reading
    `request.query_params` directly keeps the aliases (and their validation)
    working.

    This runs inside the route body rather than as a `Depends`: Starlette does
    not reliably route an exception raised in a dependency through the
    registered handlers, so the outer middleware re-raises it and the catch-all
    turns it into a 500. Returning the error response here keeps the 422 on the
    path that does reach the client.
    """
    s = runtime_settings()
    model = _params_model_for(
        s.threshold_default, s.threshold_min, s.threshold_max, s.n_results
    )
    values = request.query_params
    aliases = tuple(field.alias for field in model.model_fields.values())
    try:
        return model.model_validate(
            {alias: values[alias] for alias in aliases if alias in values}
        )
    except ValidationError as exc:
        error = exc.errors()[0]
        return journal_query_error(error["loc"], error["msg"])
