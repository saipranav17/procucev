"""Transliteration and script utilities for code-mixed Hindi and English."""

from __future__ import annotations

import re
from typing import Literal

from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate

DEVANAGARI_SPAN_RE = re.compile(r"[\u0900-\u097F]+")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

_IAST_TO_HINGLISH = str.maketrans(
    {
        "ā": "a",
        "Ā": "A",
        "ī": "i",
        "Ī": "I",
        "ū": "u",
        "Ū": "U",
        "ṃ": "n",
        "ṁ": "n",
        "ṅ": "n",
        "ñ": "n",
        "ṇ": "n",
        "ṭ": "t",
        "Ṭ": "T",
        "ḍ": "d",
        "Ḍ": "D",
        "ḥ": "h",
        "ḻ": "l",
        "।": ".",
        "॥": ".",
    }
)

_IAST_DIGRAPHS = (
    ("ṛ", "ri"),
    ("ṝ", "ri"),
    ("ḷ", "l"),
    ("ś", "sh"),
    ("Ś", "Sh"),
    ("ṣ", "sh"),
    ("Ṣ", "Sh"),
)


def contains_devanagari(text: str) -> bool:
    """Return True if text contains any Devanagari Unicode characters."""
    return bool(DEVANAGARI_SPAN_RE.search(text))


def devanagari_to_hinglish(text: str) -> str:
    """Transliterate Devanagari spans to readable Romanized Hinglish while preserving English."""
    if not text:
        return text

    normalized = text.replace("॥", ".").replace("।", ".")
    if not contains_devanagari(normalized):
        return normalized

    def _convert_span(match: re.Match[str]) -> str:
        dev_span = match.group(0)
        iast = transliterate(dev_span, sanscript.DEVANAGARI, sanscript.IAST)
        hinglish = iast.translate(_IAST_TO_HINGLISH)
        for src, dst in _IAST_DIGRAPHS:
            hinglish = hinglish.replace(src, dst)
        return hinglish

    return DEVANAGARI_SPAN_RE.sub(_convert_span, normalized)


def apply_script_mode(
    text: str,
    script_mode: Literal["devanagari", "hinglish"] = "devanagari",
) -> str:
    """Format transcript text according to the requested Hindi output script."""
    cleaned = text.strip()
    if not cleaned:
        return ""
    if script_mode == "hinglish":
        return devanagari_to_hinglish(cleaned)
    return cleaned


def infer_languages(
    text: str,
    primary_language: str | None = None,
) -> list[str]:
    """Infer detected languages for code-mixed Hindi and English speech."""
    languages: list[str] = []
    if primary_language and primary_language.lower() not in ("", "unknown"):
        languages.append(primary_language.lower())

    if contains_devanagari(text) and "hi" not in languages:
        languages.append("hi")

    if LATIN_WORD_RE.search(text) and "en" not in languages:
        # Avoid tagging pure Romanized Hindi as English unless Latin words exist
        # and primary language isn't strictly non-English, or include 'en' for code-mix.
        if primary_language in (None, "", "unknown", "en", "hi"):
            languages.append("en")

    return languages or ["unknown"]
