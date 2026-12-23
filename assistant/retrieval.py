import re

from .config import MAX_RESULTS
from .data import all_listings, search_text
from .matching import canonical_make, canonical_model
from .text import tokens as _tokens


def _norm(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower()) if value else ""


def _resolve(values, known, canonical):
    return {_norm(canonical(value, known) or value) for value in values}


def _same_family(model, wanted):
    return any(_norm(model) == _norm(name) or model.startswith(f"{name} ") for name in wanted)


def _makes_and_models(make_values, model_values, makes, models):
    misfiled = {
        value for value in make_values
        if canonical_make(value, makes) is None and any(_same_family(model, [value.lower()]) for model in models)
    }
    wanted_models = {canonical_model(value, models) or value.lower() for value in [*model_values, *misfiled]}
    return _resolve(set(make_values) - misfiled, makes, canonical_make), wanted_models


def _contains_any(field, wanted):
    return bool(field) and any(value in _norm(field) for value in wanted)


def _filter(listings, query):
    makes = {listing.make for listing in listings}
    models = {listing.model for listing in listings}
    want_make, want_model = _makes_and_models(query.make, query.model, makes, models)
    no_make, no_model = _makes_and_models(query.exclude_make, query.exclude_model, makes, models)
    want_color, no_color = {_norm(c) for c in query.color}, {_norm(c) for c in query.exclude_color}
    want_body, no_body = {_norm(b) for b in query.body_type}, {_norm(b) for b in query.exclude_body_type}

    def keep(listing):
        return (
            (not want_make or _norm(listing.make) in want_make)
            and (not want_model or _same_family(listing.model, want_model))
            and _norm(listing.make) not in no_make
            and not _same_family(listing.model, no_model)
            and (query.year_min is None or listing.year >= query.year_min)
            and (query.year_max is None or listing.year <= query.year_max)
            and (
                query.mileage_max is None
                or (listing.mileage_km is not None and listing.mileage_km <= query.mileage_max)
            )
            and (not want_color or _contains_any(listing.color, want_color))
            and (not want_body or _contains_any(listing.body_type, want_body))
            and not _contains_any(listing.color, no_color)
            and not _contains_any(listing.body_type, no_body)
        )

    return [listing for listing in listings if keep(listing)]


def search(query, limit=MAX_RESULTS):
    candidates = _filter(all_listings(), query)
    wanted = {token for keyword in query.keywords for token in _tokens(keyword)}
    if not wanted:
        return candidates[:limit]

    scored = []
    for listing in candidates:
        counts = search_text(listing.listing_id)
        scored.append((sum(1 + 0.1 * counts[w] for w in wanted if w in counts), listing))
    if not query.has_filter:
        scored = [pair for pair in scored if pair[0] > 0]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [listing for _, listing in scored[:limit]]
