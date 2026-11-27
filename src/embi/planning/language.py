"""Language tag normalization and hierarchical matching helpers."""

from collections.abc import Iterable


def normalize_lang_code(code: str) -> str:
    """Normalize a BCP-47-like language tag for case- and separator-insensitive comparison."""
    return code.strip().replace("_", "-").lower()


def base_lang_code(code: str) -> str:
    """Extract the primary language subtag (e.g. 'fr-FR' -> 'fr')."""
    return normalize_lang_code(code).split("-", 1)[0]


def resolve_matching_languages(requested: str, available: Iterable[str]) -> list[str]:
    """Return matching available language codes ordered by specificity.

    Priority order:
    1. Exact normalized match (e.g. 'fr-FR' matches 'fr-fr')
    2. Exact base-language match (e.g. 'fr' when 'fr-FR' was requested)
    3. Regional/script variants sharing the same base language (e.g. 'fr-FR', 'fr-CA')
    """
    req_norm = normalize_lang_code(requested)
    req_base = base_lang_code(requested)
    if not req_base:
        return []

    exact: list[str] = []
    base_exact: list[str] = []
    variants: list[str] = []

    for candidate in available:
        cand_norm = normalize_lang_code(candidate)
        if not cand_norm:
            continue
        if cand_norm == req_norm:
            exact.append(candidate)
        elif cand_norm == req_base:
            base_exact.append(candidate)
        elif base_lang_code(candidate) == req_base:
            variants.append(candidate)

    return [*exact, *base_exact, *variants]
