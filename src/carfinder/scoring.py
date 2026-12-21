"""Rank listings 0–100 and flag things worth a second look.

The "market" is the result set itself: each car is compared with cars of a similar age
found in the same search. Rough, but it needs no outside price data.
"""

from __future__ import annotations

import re
from datetime import date
from statistics import median

from carfinder.catalog import compact
from carfinder.models import Listing

PRICE_LABEL_POINTS = {
    # AutoScout24
    "top-price": 15,
    "good-price": 10,
    "fair-price": 5,
    "somewhat-expensive": 0,
    "expensive": -5,
    # Autovit
    "below-market": 10,
    "in-market": 5,
    "above-market": -5,
}
MIN_COMPARABLES = 3
COUNTRY_NAMES = {"DE": "Germany", "RO": "Romania"}
# Words in ad titles and descriptions that mean damage, defects or "for export / parts".
DAMAGE_WORDS = re.compile(
    # German ("unfallfrei" and "schadenfrei" mean the opposite)
    r"unfall(?!frei)|schaden(?!frei)|defekt|bastler|export|ohne tüv|motorproblem|getriebeproblem|reparatur"
    # Romanian ("neaccidentat", "nelovit" mean the opposite: \b keeps them out)
    r"|\b(?:avariat|accident|lovit|defect|dezmembr|grindin|inundat)\w*"
    r"|\b(?:pentru|pt\.?) piese|\bf[aă]r[aă] acte|\bnu porne[sș]te",
    re.IGNORECASE,
)
# "nu a fost accidentată", "fără defecte", "kein Unfall": a damage word right after a negation.
NEGATED = re.compile(r"\b(?:nu|f[aă]r[aă]|nici|niciodat[aă]|kein\w*|ohne|nicht)\b[^.!?;,]{0,12}$", re.IGNORECASE)


def damage_word(text: str) -> str | None:
    for match in DAMAGE_WORDS.finditer(text):
        if not NEGATED.search(text[max(0, match.start() - 25) : match.start()]):
            return match.group(0)
    return None


def market_price(listing: Listing, all_listings: list[Listing]) -> float | None:
    """Median price of other cars of the same model, within a year of this one, in the same country.

    Cars cost differently in Germany and Romania (import, registration), so the two markets
    aren't mixed.
    """
    if listing.year is None or listing.model is None:
        return None
    comparables = [
        other.price_eur
        for other in all_listings
        if other is not listing
        and other.country == listing.country
        and other.year is not None
        and abs(other.year - listing.year) <= 1
        and other.model is not None
        and compact(other.model) == compact(listing.model)
    ]
    return median(comparables) if len(comparables) >= MIN_COMPARABLES else None


def km_per_year(listing: Listing, today: date) -> float | None:
    if listing.mileage_km is None or listing.year is None:
        return None
    age = max(today.year - listing.year, 1)
    return listing.mileage_km / age


def score(listings: list[Listing], today: date | None = None) -> list[Listing]:
    today = today or date.today()
    for listing in listings:
        points = 40.0
        parts: list[str] = []
        flags = list(listing.flags)

        def add(delta: float, reason: str) -> None:
            nonlocal points
            points += delta
            if round(delta):
                parts.append(f"{reason} ({round(delta):+d})")

        market = market_price(listing, listings)
        if market:
            gap = (market - listing.price_eur) / market  # +0.2 = 20 % below market
            diff = abs(market - listing.price_eur)
            where = "below" if gap >= 0 else "above"
            place = COUNTRY_NAMES.get(listing.country, listing.country)
            add(
                max(-20, min(25, gap * 100)),
                f"€{diff:,.0f} {where} similar {listing.model} cars in {place} (median €{market:,.0f})",
            )
            if gap >= 0.30:
                flags.append(f"{gap:.0%} below similar cars — check for damage or scam")
        else:
            parts.append("Too few similar cars in this search (same country) to compare the price")

        per_year = km_per_year(listing, today)
        if per_year is not None and per_year < 500 and today.year - (listing.year or today.year) >= 3:
            # "250 km" on a ten-year-old car is a typo for 250,000 (or a lie): no bonus for it.
            parts.append(f"Mileage of {listing.mileage_km:,} km not believable for its age; ignored")
            flags.append(f"Mileage says {listing.mileage_km:,} km — probably a typo, ask the seller")
        elif per_year is not None:
            add(max(-10, min(15, (20_000 - per_year) / 1000)), f"~{per_year:,.0f} km per year")
            if per_year > 25_000:
                flags.append(f"High mileage: ~{per_year:,.0f} km/year")

        if listing.price_label in PRICE_LABEL_POINTS:
            add(PRICE_LABEL_POINTS[listing.price_label], f"Site rates it “{listing.price_label.replace('-', ' ')}”")
        if listing.seller_type == "dealer":
            add(5, "Dealer: 12 months' warranty in Germany" if listing.country == "DE" else "Dealer: sold with a legal warranty")
        elif listing.seller_type == "private":
            flags.append("Private seller: usually sold without warranty")
        if damage := damage_word(listing.title):
            add(-20, f"Title mentions “{damage}”")
            flags.append(f"Title mentions “{damage}” — likely damage or defect")
        elif damage := damage_word(listing.summary or ""):
            add(-10, f"Description mentions “{damage}”")
            flags.append(f"Description mentions “{damage}” — ask about damage")
        if listing.registered is False:
            flags.append("Not registered in Romania yet: budget for the RAR check and registration")
        if not listing.images:
            add(-10, "No photos")
            flags.append("No photos")
        if listing.old_price_eur:
            flags.append(f"Price reduced from €{listing.old_price_eur:,}")
        if len(listing.price_history) > 1 and listing.price_history[-1].price_eur < listing.price_history[0].price_eur:
            flags.append(f"Price dropped since first seen (€{listing.price_history[0].price_eur:,})")

        listing.score = round(max(0, min(100, points)))
        listing.score_parts = parts
        listing.flags = list(dict.fromkeys(flags))
    return sorted(listings, key=lambda x: x.score or 0, reverse=True)
