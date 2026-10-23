"""Narrow reviewer formatting cleanup followed by strict local validation."""
import json
import re

from pydantic import ValidationError

from services.orchestrator.models import ReviewChoice


class ReviewOutputError(ValueError):
    """A fixed validation code, never the untrusted output or validation echo."""


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("Non-JSON constant")


def parse_review(text: str, allowed: set[str]) -> tuple[ReviewChoice, str]:
    if not isinstance(text, str) or len(text) > 30000:
        raise ReviewOutputError("invalid_output")
    payload = text.strip()
    cleanup = "none"
    fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n```", payload)
    if fence:
        payload = fence[1]
        cleanup = "markdown_fence"
    try:
        data = json.loads(payload, object_pairs_hook=_unique_keys, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        raise ReviewOutputError("invalid_json") from None
    try:
        choice = ReviewChoice.model_validate(data)
    except ValidationError:
        raise ReviewOutputError("invalid_choice") from None
    if choice.candidateId is not None and choice.candidateId not in allowed:
        raise ReviewOutputError("unavailable_candidate")
    return choice, cleanup
