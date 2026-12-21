"""OLX.ro — Romania's biggest classifieds site; many private sellers.

Result pages embed the search as JSON in `window.__PRERENDERED_STATE__`. robots.txt allows
category pages with filters (only /api/ and ?q= are off limits). Every filter works in the
URL: make (path), city (path) + radius, model, years, price (€), km, fuel and gearbox.

Model slugs are OLX's own (BMW "Seria 3" is "3-as-sorozat"), so they come from the catalog.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlencode

from carfinder.models import Fuel, Gearbox, Listing, SearchProfile
from carfinder.sites.autovit import ro_ids
from carfinder.sites.base import Site

SEARCH_URL = "https://www.olx.ro/auto-masini-moto-ambarcatiuni/autoturisme"
FUELS = {
    Fuel.PETROL: ["petrol"],
    Fuel.DIESEL: ["diesel"],
    Fuel.HYBRID: ["hybrid", "plugin-hybrid"],
    Fuel.ELECTRIC: ["electric"],
    Fuel.LPG: ["lpg"],
}
FUEL_VALUES = {value: fuel for fuel, values in FUELS.items() for value in values}
GEARBOX_VALUES = {"manual": Gearbox.MANUAL, "automatic": Gearbox.AUTOMATIC}
STATE = re.compile(r"window\.__PRERENDERED_STATE__\s*=\s*(\".*?\");\s*\n", re.S)
PHOTO_SIZE = re.compile(r";s=\d+x\d+$")
TAGS = re.compile(r"<[^>]+>")
# Romanian mobile numbers in descriptions: not ours to republish.
PHONE = re.compile(r"(?:\+?40|0)\s?7\d{2}[\s.-]?\d{3}[\s.-]?\d{3}")
SUMMARY_CHARS = 160


def prerendered_state(html: str) -> dict:
    match = STATE.search(html)
    if not match:
        raise LookupError("OLX page layout changed (no __PRERENDERED_STATE__)")
    return json.loads(json.loads(match.group(1)))


def short_text(html: str | None) -> str | None:
    """First line or two of a description, without tags or phone numbers."""
    text = PHONE.sub("…", re.sub(r"\s+", " ", TAGS.sub(" ", html or ""))).strip()
    if len(text) > SUMMARY_CHARS:
        text = text[:SUMMARY_CHARS].rsplit(" ", 1)[0] + "…"
    return text or None


class Olx(Site):
    key = "olx_ro"
    name = "OLX.ro"
    country = "RO"
    can_fetch = True

    def resolve(self, profile: SearchProfile, overrides: dict[str, str]) -> dict[str, str]:
        return ro_ids(self, profile, overrides)

    def build_url(self, profile: SearchProfile, ids: dict[str, str]) -> tuple[str, list[str]]:
        city = profile.ro_location.city
        path = "/".join(p for p in (SEARCH_URL, ids["make_slug"], city) if p) + "/"
        params: list[tuple[str, str]] = []
        models = [m for m in ids["model_slug"].split(",") if m]
        params += [(f"search[filter_enum_model][{i}]", m) for i, m in enumerate(models)]
        if city:
            params.append(("search[dist]", str(profile.ro_location.radius_km)))
        for name, r in (("year", profile.year), ("price", profile.price_eur), ("rulaj_pana", profile.mileage_km)):
            if r.min is not None:
                params.append((f"search[filter_float_{name}:from]", str(r.min)))
            if r.max is not None:
                params.append((f"search[filter_float_{name}:to]", str(r.max)))
        if profile.price_eur.min is not None or profile.price_eur.max is not None:
            params.append(("currency", "EUR"))
        fuels = [value for f in profile.fuel for value in FUELS[f]]
        params += [(f"search[filter_enum_petrol][{i}]", v) for i, v in enumerate(fuels)]
        if len(profile.gearbox) == 1:
            params.append(("search[filter_enum_gearbox][0]", str(profile.gearbox[0])))
        return (f"{path}?{urlencode(params)}" if params else path), []

    def page_url(self, url: str, page: int) -> str:
        if page == 1:
            return url
        return f"{url}{'&' if '?' in url else '?'}page={page}"

    def parse_page(self, html: str, profile: SearchProfile) -> tuple[list[Listing], bool]:
        listing = prerendered_state(html)["listing"]["listing"]
        # Dealers mirror their Autovit stock here; when Autovit is searched too, keep its copy.
        skip_autovit = profile.sites is None or "autovit" in profile.sites
        ads = [self.parse_ad(ad, skip_autovit) for ad in listing.get("ads") or []]
        has_more = int(listing.get("pageNumber") or 0) + 1 < int(listing.get("totalPages") or 0)
        return [x for x in ads if x], has_more

    def parse_ad(self, ad: dict, skip_autovit: bool = False) -> Listing | None:
        if skip_autovit and (ad.get("partner") or {}).get("code") == "autovit":
            return None
        params = {p["key"]: p for p in ad.get("params") or []}
        value = lambda key: (params.get(key) or {}).get("normalizedValue")  # noqa: E731
        number = lambda key: int(float(value(key))) if value(key) else None  # noqa: E731
        price = (ad.get("price") or {}).get("regularPrice") or {}
        amount, currency = price.get("value"), price.get("currencyCode") or "EUR"
        if not amount:
            return None
        location = ad.get("location") or {}
        user = ad.get("user") or {}
        business = bool(ad.get("isBusiness"))
        registration = value("registration_state")

        return Listing(
            source=self.key,
            source_id=str(ad["id"]),
            country=self.country,
            url=ad["url"],
            title=ad.get("title") or "",
            model=(params.get("model") or {}).get("value"),
            price_eur=self.to_eur(amount, currency),
            listed_price=round(amount) if currency != "EUR" else None,
            listed_currency=currency if currency != "EUR" else None,
            negotiable=bool(price.get("negotiable")),
            mileage_km=number("rulaj_pana"),
            year=number("year"),
            fuel=FUEL_VALUES.get(value("petrol") or ""),
            gearbox=GEARBOX_VALUES.get(value("gearbox") or ""),
            power_hp=number("engine_power"),
            city=", ".join(dict.fromkeys(p for p in (location.get("cityName"), location.get("regionName")) if p)) or None,
            seller_type="dealer" if business else "private",
            # A private seller's name stays on OLX; results may live in a public repo.
            seller_name=(user.get("company_name") or user.get("name")) if business else None,
            images=[PHOTO_SIZE.sub(";s=640x480", url) for url in ad.get("photos") or []][:10],
            summary=short_text(ad.get("description")),
            vin=value("vin") or None,
            registered={"registered": True, "unregistered": False}.get(registration or ""),
        )
