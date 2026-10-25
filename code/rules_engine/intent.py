"""Deterministic request-intent classification; no model calls."""
from __future__ import annotations

import re
from common.dataset import Request
from common.observations import IntentClassifier

# Strong negative phrasing wins over a deletion word in the same request.
_NEGATIVE = re.compile(
    r"\b(do not|don't|dont|not|never)\s+(delete|erase|remove|close)\b|"
    r"\b(no|ne pas|n['’]effacez pas|nicht|no eliminar|não excluir)\b.*\b(delete|erase|remove|close|supprim|elimin|excluir|löschen)\b|"
    r"\b(login|password|reset|sign[ -]?in|connexion|acceso|acesso|invoice|facture|receipt|correction|correct|update my name|marketing|unsubscribe|opt.?out|access|copy of my data|export)\b",
    re.IGNORECASE,
)
_DELETE = re.compile(
    r"\b(delet\w*|eras\w*|remov\w*|clos\w*|permanent(?:ly)?\s+(?:delet\w*|remov\w*)|"
    r"supprim\w*|elimin\w*|exclu\w*|apag\w*|effac\w*|"
    r"löschen|konto.*(?:schließ|löschen)|削除|消去|アカウント.*削除|계정.*삭제|삭제)\b",
    re.IGNORECASE,
)


def keyword_intent(request: Request) -> bool:
    """Return whether a request unambiguously authorizes account/data deletion."""
    text = request.request_text.strip()
    return bool(_DELETE.search(text)) and not bool(_NEGATIVE.search(text))


__all__ = ["IntentClassifier", "keyword_intent"]
