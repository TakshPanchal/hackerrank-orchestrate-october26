"""Deterministic request-intent classification; no model calls."""
from __future__ import annotations

import re
from common.dataset import Request
from common.observations import IntentClassifier

# Only an explicit instruction not to delete can override an otherwise clear
# deletion request. Generic access/export/confirmation vocabulary often occurs
# in a valid request's scope and must not negate it.
_NEGATED_DELETE = re.compile(
    r"\b(do not|don't|dont|never)\s+(?:delete|erase|remove|close)\b|"
    r"\b(ne pas|n['’]effacez pas|no eliminar|não excluir|nicht)\b.*\b"
    r"(?:supprim|elimin|excluir|löschen)\w*",
    re.IGNORECASE,
)
_NON_DELETION = re.compile(
    r"\b(not asking for deletion|marketing lists? only|promotional emails|"
    r"leave (?:the |my )?(?:account|profile|purchase history)|keep (?:the |my )?account|"
    r"still (?:need|use|want) (?:the |my )?account|account active|"
    r"information request|what personal information|download .*portable|"
    r"copy of .*information|copy of .*invoices?|replace (?:it|the .*number)|"
    r"correct .*without remov|surname .*misspelled|change the email .*continue using|"
    r"password|login|sign[ -]?in|reset|correction|opt.?out)\b",
    re.IGNORECASE,
)
_DELETE = re.compile(
    r"\b(delet\w*|eras\w*|remov\w*|clos\w*|permanent(?:ly)?\s+(?:delet\w*|remov\w*)|"
    r"supprim\w*|elimin\w*|exclu\w*|apag\w*|effac\w*|"
    r"löschen|konto.*(?:schließ|löschen)|削除|消去|アカウント.*削除|계정.*삭제|삭제)\b",
    re.IGNORECASE,
)

_CJK_DELETE = re.compile(r"削除|消去|계정.*삭제|삭제")

_NON_ENGLISH_DELETE = re.compile(r"suppression|eliminación|exclusão", re.IGNORECASE)

_REMOVAL_CONFIRMATION = re.compile(
    r"\b(?:confirm|verify|check|audit|finish|complete)\b.*\b"
    r"(?:profile|account|records?|data).{0,40}\b"
    r"(?:gone|removed|fully removed|deleted|cannot identify)\b",
    re.IGNORECASE,
)




def keyword_intent(request: Request) -> bool:
    """Return whether a request unambiguously authorizes account/data deletion."""
    text = request.request_text.strip()
    if _NEGATED_DELETE.search(text) or _NON_DELETION.search(text):
        return False
    if _DELETE.search(text) or _CJK_DELETE.search(text) or _NON_ENGLISH_DELETE.search(text) or _REMOVAL_CONFIRMATION.search(text):
        return True
    return False


__all__ = ["IntentClassifier", "keyword_intent"]
