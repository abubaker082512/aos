from __future__ import annotations

import re
from difflib import SequenceMatcher


REAL_ESTATE_WORDS = (
    "apartment", "apartments", "bedroom", "bedrooms", "bathroom", "bathrooms",
    "villa", "villas", "townhouse", "townhouses", "penthouse", "penthouses",
    "studio", "studios", "property", "properties", "listing", "listings",
    "rent", "rental", "renting", "buy", "buying", "purchase", "sale",
    "budget", "furnished", "unfurnished", "available", "search", "show",
    "location", "locations", "directions", "details", "detail", "information",
    "photos", "pictures", "videos", "images", "viewing", "viewings", "visit",
)


def normalize_real_estate_terms(customer_message: str) -> str:
    """Correct high-confidence real-estate keyword typos before matching/planning.

    Only domain keywords are eligible for fuzzy correction, preserving names,
    areas and other customer wording while normalizing common typing mistakes.
    """
    text = re.sub(r"\s+", " ", str(customer_message or "").strip())

    def correct(match: re.Match[str]) -> str:
        token = match.group(0)
        lowered = token.lower()
        if lowered in REAL_ESTATE_WORDS or len(token) < 5:
            return token
        candidates = []
        for word in REAL_ESTATE_WORDS:
            if abs(len(lowered) - len(word)) > 2:
                continue
            score = SequenceMatcher(None, lowered, word).ratio()
            if score >= 0.82:
                candidates.append((score, word))
        if not candidates:
            return token
        candidates.sort(reverse=True)
        if len(candidates) > 1 and candidates[0][0] - candidates[1][0] < 0.04:
            return token
        corrected = candidates[0][1]
        return corrected.capitalize() if token[:1].isupper() else corrected

    normalized = re.sub(r"[a-z]+", correct, text, flags=re.I)
    normalized = re.sub(r"\bbdrms?\b", "bedrooms", normalized, flags=re.I)
    normalized = re.sub(r"\bbed\s+rooms?\b", "bedroom", normalized, flags=re.I)
    # Correct "proper" only in a property-information phrase; elsewhere it is
    # a valid English word and should not be rewritten without context.
    normalized = re.sub(
        r"\b(about|on|regarding)\s+(?:the\s+)?proper(?=\W|$)",
        lambda match: f"{match.group(1)} property",
        normalized,
        flags=re.I,
    )
    return normalized


def explicit_bedrooms_from_text(customer_message: str) -> int | None:
    """Extract the latest clear bedroom count, including BR and BHK shorthand.

    The latest value matters for corrections such as "change 2BHK to 1BHK".
    """
    text = normalize_real_estate_terms(customer_message).lower()
    matches: list[tuple[int, int]] = []
    for match in re.finditer(
        r"(?<!\w)([0-9]{1,2})[\s-]*(?:bedrooms?|br|beds?|bhk)(?!\w)",
        text,
    ):
        value = int(match.group(1))
        if 0 <= value <= 20:
            matches.append((match.start(), value))

    words = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    }
    for match in re.finditer(
        r"\b(" + "|".join(words) + r")[- ]?(?:bedrooms?|beds?|bhk)\b",
        text,
    ):
        matches.append((match.start(), words[match.group(1)]))

    return max(matches, key=lambda item: item[0])[1] if matches else None
