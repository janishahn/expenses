import json
from contextvars import ContextVar
from functools import cache
from pathlib import Path

language = ContextVar("language", default="en")


def request_language(header: str) -> str:
    """Choose the highest-weight supported language in Accept-Language."""
    choices: list[tuple[float, str]] = []
    for entry in header.lower().split(","):
        tag, _, weight = entry.strip().partition(";")
        primary = tag.split("-")[0]
        if primary in {"en", "de"}:
            try:
                quality = float(weight.strip().removeprefix("q=")) if weight else 1.0
            except ValueError:
                continue
            if 0 < quality <= 1:
                choices.append((quality, primary))
    return max(choices, key=lambda item: item[0], default=(0.0, "en"))[1]


@cache
def _german() -> dict[str, str]:
    return json.loads(Path(__file__).with_name("de.json").read_text(encoding="utf-8"))


def translate(message: str, **values: object) -> str:
    text = _german().get(message, message) if language.get() == "de" else message
    return text.format_map(values) if values else text


def validation_message(error: dict) -> str:
    """Localize the message while preserving Pydantic's codes, inputs and paths."""
    message = error["msg"]
    if language.get() == "en":
        return message
    context = error.get("ctx") or {}
    if error["type"] == "value_error":
        return translate(
            "Value error, {error}",
            error=translate(message.removeprefix("Value error, ")),
        )
    template = _VALIDATION_TEMPLATES.get(error["type"])
    return translate(template, **context) if template else translate(message)


_VALIDATION_TEMPLATES = {
    "date_from_datetime_parsing": "Input should be a valid date",
    "date_parsing": "Input should be a valid date",
    "datetime_from_date_parsing": "Input should be a valid datetime",
    "datetime_parsing": "Input should be a valid datetime",
    "decimal_max_digits": "Decimal input should have no more than {max_digits} digits in total",
    "decimal_max_places": "Decimal input should have no more than {decimal_places} decimal places",
    "decimal_whole_digits": "Decimal input should have no more than {whole_digits} digits before the decimal point",
    "enum": "Input should be {expected}",
    "greater_than": "Input should be greater than {gt}",
    "greater_than_equal": "Input should be greater than or equal to {ge}",
    "less_than": "Input should be less than {lt}",
    "less_than_equal": "Input should be less than or equal to {le}",
    "literal_error": "Input should be {expected}",
    "string_pattern_mismatch": "String should match pattern '{pattern}'",
    "string_too_long": "String should have at most {max_length} characters",
    "string_too_short": "String should have at least {min_length} characters",
    "too_long": "{field_type} should have at most {max_length} items, found {actual_length}",
    "too_short": "{field_type} should have at least {min_length} items, found {actual_length}",
    "union_tag_invalid": "Input tag {tag} found using {discriminator} does not match any of the expected tags: {expected_tags}",
    "union_tag_not_found": "Unable to extract tag using discriminator {discriminator}",
    "json_invalid": "Invalid JSON",
}
