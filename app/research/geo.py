"""Tiny country -> region lookup so ICP regions ("Europe") can match customer countries."""
from app.research.text import norm

_REGIONS = {
    "north america": ["united states", "usa", "us", "canada", "mexico"],
    "europe": ["united kingdom", "uk", "germany", "france", "spain", "italy", "netherlands",
               "sweden", "norway", "denmark", "finland", "ireland", "poland", "switzerland",
               "belgium", "austria", "portugal"],
    "asia pacific": ["india", "china", "japan", "singapore", "australia", "new zealand",
                     "south korea", "indonesia", "malaysia", "thailand", "vietnam", "philippines"],
    "latin america": ["brazil", "argentina", "chile", "colombia", "peru"],
    "middle east": ["united arab emirates", "uae", "saudi arabia", "israel", "turkey", "qatar"],
    "africa": ["south africa", "nigeria", "kenya", "egypt"],
}
_COUNTRY_TO_REGION = {c: r for r, cs in _REGIONS.items() for c in cs}
_GLOBAL = {"global", "worldwide", "international"}


def place_terms(place: str) -> set[str]:
    """A place plus its region, e.g. 'Germany' -> {'germany', 'europe'}. Handles 'City, Country'."""
    terms: set[str] = set()
    for part in place.split(","):
        n = norm(part)
        if not n:
            continue
        terms.add(n)
        if n in _COUNTRY_TO_REGION:
            terms.add(_COUNTRY_TO_REGION[n])
    return terms


def is_global(places: list[str]) -> bool:
    return any(norm(p) in _GLOBAL for p in places)
