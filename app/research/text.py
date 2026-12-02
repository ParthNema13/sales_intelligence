"""Small, dependency-free text helpers for deterministic matching."""
import re

_GENERIC = {
    "data", "system", "platform", "management", "team", "business", "company", "across",
    "based", "using", "into", "their", "with", "from", "that", "this", "for", "and", "the",
    "are", "our", "its", "your", "use", "new", "all", "can", "has", "have", "more", "than",
    "over", "per", "done", "manual",
}


def norm(value: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).split())


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    if len(word) > 5 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 5 and word.endswith("ed"):
        word = word[:-2]
    return word


def tokens(value: str | None, drop_generic: bool = True) -> set[str]:
    out: set[str] = set()
    for w in norm(value).split():
        w = _stem(w)
        if len(w) < 3 or (drop_generic and w in _GENERIC):
            continue
        out.add(w)
    return out
