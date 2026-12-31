"""One rule for when an evaluator may be named: only when they agreed to it.

Typing a name into The Unjournal's hosted evaluation form is agreement. A name
found anywhere else (a Coda row, an email, a file) is not. Callers record
agreement as ``is_public=True``; anything else, including truthy strings such as
"yes" or "False", leaves the evaluator as "Evaluator N".
"""

import html
import re
from typing import Dict, Iterable, List, Optional

IDENTITY_FIELDS = ("name", "affiliation", "orcid", "verified_orcid")
_LABEL = re.compile(r"(?i)^\s*(anonym\w*|evaluator|reviewer|referee)\b")


class EvaluatorNameError(ValueError):
    """Text would reveal an evaluator who has not agreed to be named."""


def _norm(value: Optional[str]) -> str:
    return " ".join((value or "").split()).casefold()


def _plain(value: Optional[str]) -> str:
    """Text only, lower case, punctuation as spaces, so slugs and HTML match."""
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value or "")))
    return " ".join(re.sub(r"[\W_]+", " ", text).split()).casefold()


def is_signed(evaluator_name: Optional[str], signed_evaluators: Optional[Iterable[str]]) -> bool:
    """True only if the editor listed this evaluator as having agreed to be named."""
    name = _norm(evaluator_name)
    return bool(name) and name in {_norm(n) for n in (signed_evaluators or [])}


def may_be_named(name: Optional[str], is_public: object) -> bool:
    """Fail closed: a real name plus is_public exactly True."""
    return is_public is True and bool(_norm(name)) and not _LABEL.match(name)


def public_evaluation(evaluation: Dict, number: int) -> Dict:
    """Copy an evaluation, removing identity details unless the evaluator agreed."""
    result = dict(evaluation)
    if may_be_named(result.get("name"), result.get("is_public")):
        return result
    for field in IDENTITY_FIELDS:
        result.pop(field, None)
    result.update(name=f"Evaluator {number}", is_public=False)
    return result


def public_evaluations(evaluations: Iterable[Dict]) -> List[Dict]:
    return [public_evaluation(e, i) for i, e in enumerate(evaluations, 1)]


def assert_not_revealed(number: int, identifiers: Iterable[Optional[str]], texts: Iterable[Optional[str]]) -> None:
    """Stop if a withheld full name or code appears in text about to be used.

    The message gives only the evaluator's number, so logs stay anonymous.
    Surnames alone and indirect clues are not detected; an editor must check.
    """
    haystacks = [f" {_plain(t)} " for t in texts if t]
    for identifier in identifiers:
        needle = _plain(identifier)
        if not needle or _LABEL.match(needle) or (" " not in needle and len(needle) < 6):
            continue
        if any(f" {needle} " in text for text in haystacks):
            raise EvaluatorNameError(
                f"Evaluator {number} has not agreed to be named, but their name or code "
                "appears in the text. Nothing was created. Remove it, or record their agreement."
            )
