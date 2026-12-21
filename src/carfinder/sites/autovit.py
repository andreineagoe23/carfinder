"""Autovit.ro — Romania's largest car marketplace (OLX group), mostly dealers.

Result pages embed a GraphQL cache (urqlState) inside <script id="__NEXT_DATA__">.
robots.txt disallows URLs containing "_price", so the fetcher leaves the price filter
out and applies it locally; the link you open in the browser keeps it.

Autovit ignores a model slug it doesn't know and shows every car of the make, so slugs come
from the catalog (see carfinder.catalog), never from the model name alone.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from urllib.parse import urlencode

from carfinder.models import Fuel, Gearbox, Listing, SearchProfile
from carfinder.sites.base import Site, slugify, snap_radius

SEARCH_URL = "https://www.autovit.ro/autoturisme"
RADII = (5, 10, 15, 25, 50, 75, 100, 150, 200, 250, 300)
FUELS = {
    Fuel.PETROL: ["petrol"],
    Fuel.DIESEL: ["diesel"],
    Fuel.HYBRID: ["hybrid", "plugin-hybrid"],
    Fuel.ELECTRIC: ["electric"],
    Fuel.LPG: ["petrol-lpg"],
}
FUEL_VALUES = {value: fuel for fuel, values in FUELS.items() for value in values}
GEARBOXES = {Gearbox.MANUAL: "manual", Gearbox.AUTOMATIC: "automatic"}
# Autovit's own verdict on the price, from its market data.
PRICE_LABELS = {"BELOW": "below-market", "IN": "in-market", "ABOVE": "above-market"}
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def urql_data(html: str) -> Iterator[dict]:
    """The GraphQL results cached in a page: the search, the filter tree, SEO data."""
    match = NEXT_DATA.search(html)
    if not match:
        raise LookupError("Autovit page layout changed (no __NEXT_DATA__)")
    state = json.loads(match.group(1))["props"]["pageProps"].get("urqlState") or {}
    for entry in state.values():
        data = entry.get("data")
        data = json.loads(data) if isinstance(data, str) else data
        if isinstance(data, dict):
            yield data


def ro_ids(site: Site, profile: SearchProfile, overrides: dict[str, str]) -> dict[str, str]:
    """Make/model slugs for a Romanian site: overrides, then the catalog, then a guess."""
    from carfinder.catalog import ro_slugs

    if overrides.get("make_slug"):
        return {"make_slug": overrides["make_slug"], "model_slug": overrides.get("model_slug", "")}
    return ro_slugs(profile.make, profile.model, site.key) or {
        "make_slug": slugify(profile.make, "-"),
        "model_slug": slugify(profile.model, "-") if profile.model else "",
    }


class Autovit(Site):
    key = "autovit"
    name = "Autovit"
    country = "RO"
    can_fetch = True

    def resolve(self, profile: SearchProfile, overrides: dict[str, str]) -> dict[str, str]:
        return ro_ids(self, profile, overrides)

    def build_url(self, profile: SearchProfile, ids: dict[str, str]) -> tuple[str, list[str]]:
        notes = []
        if profile.ro_location.city:
            _, note = snap_radius(profile.ro_location.radius_km, RADII)
            notes += [note] if note else []
        return self._url(profile, ids, with_price=True), notes

    def fetch_url(self, profile: SearchProfile, ids: dict[str, str]) -> str:
        return self._url(profile, ids, with_price=False)

    def _url(self, profile: SearchProfile, ids: dict[str, str], with_price: bool) -> str:
        city = profile.ro_location.city
        models = [m for m in ids["model_slug"].split(",") if m]
        # One model goes in the path; several (Audi A4 Limuzina + Avant + ...) go in the query.
        path = "/".join(p for p in (SEARCH_URL, ids["make_slug"], models[0] if len(models) == 1 else "", city) if p)
        params: list[tuple[str, str]] = []
        if len(models) > 1:
            params += [(f"search[filter_enum_model][{i}]", m) for i, m in enumerate(models)]
        if city:
            params.append(("search[dist]", str(snap_radius(profile.ro_location.radius_km, RADII)[0])))
        ranges = [("year", profile.year), ("mileage", profile.mileage_km)]
        if with_price:
            ranges.append(("price", profile.price_eur))
        for name, r in ranges:
            if r.min is not None:
                params.append((f"search[filter_float_{name}:from]", str(r.min)))
            if r.max is not None:
                params.append((f"search[filter_float_{name}:to]", str(r.max)))
        fuels = [value for f in profile.fuel for value in FUELS[f]]
        params += [(f"search[filter_enum_fuel_type][{i}]", v) for i, v in enumerate(fuels)]
        if len(profile.gearbox) == 1:
            params.append(("search[filter_enum_gearbox]", GEARBOXES[profile.gearbox[0]]))
        params.append(("search[filter_enum_damaged]", "0"))  # "Fără avarii": no damaged cars
        return f"{path}?{urlencode(params)}"

    def page_url(self, url: str, page: int) -> str:
        if page == 1:
            return url
        return f"{url}{'&' if '?' in url else '?'}page={page}"

    def parse_page(self, html: str, profile: SearchProfile) -> tuple[list[Listing], bool]:
        search = next((d["advertSearch"] for d in urql_data(html) if "advertSearch" in d), None)
        if search is None:
            raise LookupError("Autovit page layout changed (no advertSearch)")

        gearbox = profile.gearbox[0] if len(profile.gearbox) == 1 else None
        # Autovit also shows some OLX ads; when OLX is searched too, its own copy has more detail.
        skip_olx = profile.sites is None or "olx_ro" in profile.sites
        listings = [self.parse_node(edge["node"], gearbox, skip_olx) for edge in search.get("edges") or []]
        pager = search.get("pageInfo") or {}
        seen = int(pager.get("currentOffset") or 0) + int(pager.get("pageSize") or 0)
        return [x for x in listings if x], seen < int(search.get("totalCount") or 0)

    def parse_node(self, node: dict, gearbox: Gearbox | None, skip_olx: bool = False) -> Listing | None:
        params = {p["key"]: p for p in node.get("parameters") or []}
        value = lambda key: (params.get(key) or {}).get("value")  # noqa: E731
        money = ((node.get("price") or {}).get("amount")) or {}
        amount, currency = money.get("units"), money.get("currencyCode") or "EUR"
        seller = node.get("seller") or {}
        crossposted = seller.get("__typename") == "CrosslistedSeller"
        if not amount or (crossposted and skip_olx):
            return None
        location = node.get("location") or {}
        city = (location.get("city") or {}).get("name")
        region = (location.get("region") or {}).get("name")
        seller_type = {"ProfessionalSeller": "dealer", "PrivateSeller": "private"}.get(seller.get("__typename"))
        seller_name = "via OLX.ro" if crossposted else (node.get("sellerLink") or {}).get("name") or seller.get("name")
        photos = [p["url"] for p in (((node.get("dealer4thPackage") or {}).get("photos") or {}).get("nodes") or [])]
        thumbnail = node.get("thumbnail") or {}
        price_eur = self.to_eur(amount, currency)
        drop = (node.get("priceDrop") or {}).get("percentage")

        return Listing(
            source=self.key,
            source_id=str(node["id"]),
            country=self.country,
            url=node["url"],
            title=node.get("title") or "",
            model=(params.get("model") or {}).get("displayValue"),
            price_eur=price_eur,
            listed_price=amount if currency != "EUR" else None,
            listed_currency=currency if currency != "EUR" else None,
            old_price_eur=round(price_eur / (1 - drop / 100)) if drop and 0 < drop < 90 else None,
            price_label=PRICE_LABELS.get((node.get("priceEvaluation") or {}).get("indicator")),
            mileage_km=int(value("mileage")) if value("mileage") else None,
            year=int(value("year")) if value("year") else None,
            fuel=FUEL_VALUES.get(value("fuel_type") or ""),
            gearbox=gearbox,
            power_hp=int(value("engine_power")) if value("engine_power") else None,  # CP ≈ hp
            city=", ".join(dict.fromkeys(p for p in (city, region) if p)) or None,
            seller_type=seller_type,
            seller_name=seller_name,
            images=photos or [img for img in (thumbnail.get("x2") or thumbnail.get("x1"),) if img],
            summary=(node.get("shortDescription") or "").strip() or None,
        )
