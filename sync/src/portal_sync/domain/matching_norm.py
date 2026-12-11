"""Normalisation and similarity helpers for matching (step A3). Pure functions.

The normalised form is used for comparison only; stored values are never changed.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Academic titles dropped from person names (compared after case folding, dots removed).
_TITLES = frozenset({
    "prof", "dr", "pd", "apl", "priv", "doz", "dipl", "ing", "habil", "rer", "nat", "med",
    "phd", "mult", "hc", "univ", "em", "mr", "ms", "mrs",
})
_UMLAUTS = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    for src, dst in _UMLAUTS.items():
        text = text.replace(src, dst)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _name_tokens(part: str) -> list[str]:
    part = part.replace(".", "")
    tokens = re.split(r"[^\w-]+", part)
    return [t for t in tokens if t and t not in _TITLES]


def normalise_pi(value: str | None) -> str | None:
    """Comparison key of a person name, or None if nothing is left.

    Trim, NFKC, case-fold, umlaut/accent folding (``ü`` = ``ue``), titles removed, whitespace
    collapsed; ``Last, First`` and ``First Last`` give the same key (tokens are sorted).
    """
    if not value or not value.strip():
        return None
    text = _fold(value)
    tokens: list[str] = []
    for part in text.split(","):
        tokens.extend(_name_tokens(part))
    if not tokens:
        return None
    return " ".join(sorted(tokens))


def normalise_text(value: str | None) -> str:
    if not value:
        return ""
    text = _fold(value)
    return " ".join(re.findall(r"\w+", text))


def token_set_ratio(a: str | None, b: str | None) -> float:
    """0..1 similarity of two texts, insensitive to word order and repeated words."""
    ta, tb = set(normalise_text(a).split()), set(normalise_text(b).split())
    if not ta or not tb:
        return 0.0
    inter = " ".join(sorted(ta & tb))
    a_rest = (inter + " " + " ".join(sorted(ta - tb))).strip()
    b_rest = (inter + " " + " ".join(sorted(tb - ta))).strip()
    ratios = [SequenceMatcher(None, a_rest, b_rest).ratio()]
    if inter:
        ratios.append(SequenceMatcher(None, inter, a_rest).ratio())
        ratios.append(SequenceMatcher(None, inter, b_rest).ratio())
    return max(ratios)
