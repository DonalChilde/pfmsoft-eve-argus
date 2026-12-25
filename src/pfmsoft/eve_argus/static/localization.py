"""Prepare resolved translations and complete fallback diagnostics at import."""

from collections.abc import Mapping

from pfmsoft.eve_argus.models.types import Language
from pfmsoft.eve_argus.static.models import LANGUAGES, TranslationFallback


def prepare_translations(
    source: Mapping[str, object],
    *,
    dataset: str,
    record_key: str,
    field: str,
) -> tuple[dict[Language, str], tuple[TranslationFallback, ...]]:
    """Resolve all languages using requested text, English, then Undefined.

    Missing translations are recoverable; non-string supplied values are not.
    An absent optional field is handled by the caller, not by this function.
    """
    for language, value in source.items():
        if language not in LANGUAGES or not isinstance(value, str):
            raise ValueError(
                f"Invalid translation in {dataset} record {record_key}, "
                f"field {field}, language {language!r}."
            )
    values: dict[Language, str] = {}
    fallbacks: list[TranslationFallback] = []
    english = source.get("en")
    for language in LANGUAGES:
        requested = source.get(language)
        if isinstance(requested, str):
            values[language] = requested
        else:
            values[language] = english if isinstance(english, str) else "Undefined"
            fallbacks.append(
                TranslationFallback(
                    dataset=dataset,
                    record_key=record_key,
                    field_path=field,
                    requested_language=language,
                    outcome="english" if isinstance(english, str) else "undefined",
                )
            )
    return values, tuple(fallbacks)
