from urllib.parse import parse_qsl, urlsplit

import pytest

from carfinder.sites import build_links
from carfinder.sites.autoscout24 import AutoScout24
from carfinder.sites.base import slugify, snap_radius
from carfinder.sites.kleinanzeigen import Kleinanzeigen
from carfinder.sites.mobile_de import MobileDe
from tests.conftest import fake_client

MOBILE_ROUTES = {
    "/svc/r/makes/Car": {"makes": [{"i": 3500, "n": "BMW"}, {"i": 16800, "n": "Mazda"}]},
    "/svc/r/models/16800": {"models": [{"i": 34, "n": "CX-3"}, {"i": 42, "n": "CX-30"}]},
    "/de/93339": {"places": [{"place name": "Riedenburg", "longitude": "11.6833", "latitude": "48.9667", "state": "Bayern"}]},
}
KLEIN_ROUTES = {"/s-ort-empfehlungen.json": {"_0": "Deutschland", "_6234": "93339 Riedenburg"}}


def query(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query)


def test_slugify():
    assert slugify("CX-3", "-") == "cx-3"
    assert slugify("Mercedes-Benz", "_") == "mercedes_benz"
    assert slugify("Škoda", "-") == "skoda"


def test_snap_radius_rounds_up():
    assert snap_radius(200, (50, 100, 200)) == (200, None)
    assert snap_radius(120, (50, 100, 200))[0] == 200
    assert snap_radius(300, (50, 100, 200))[0] == 200


def test_mobile_de_resolves_ids_and_builds_url(profile, cache):
    site = MobileDe(fake_client(MOBILE_ROUTES), cache)
    link = site.link(profile)
    q = query(link.url)
    assert ("ms", "16800;34;;") in q
    assert ("fr", "2015:2017") in q
    assert ("ml", ":160000") in q
    assert ("p", "8000:10000") in q
    assert ("ft", "PETROL") in q
    # Current mobile.de location format (copied from a real search URL): coordinates + radius.
    assert ("ll", "48.9667,11.6833") in q and ("rd", "200") in q and ("gn", "Riedenburg, Bayern") in q
    assert ("cn", "DE") in q
    assert not any(k in ("zip", "zipr") for k, _ in q)
    assert link.notes == []


def test_mobile_de_without_coordinates_still_links(profile, cache):
    routes = {k: v for k, v in MOBILE_ROUTES.items() if k != "/de/93339"}
    link = MobileDe(fake_client(routes), cache).link(profile)
    assert not any(k == "ll" for k, _ in query(link.url))
    assert any("set the location" in n for n in link.notes)


def test_mobile_de_ignores_mixed_up_coordinates(profile, cache):
    # What the lookup service really answers for 50667 Köln.
    bad = {"places": [{"place name": "Köln", "longitude": "50.9384", "latitude": "05315"}]}
    link = MobileDe(fake_client({**MOBILE_ROUTES, "/de/93339": bad}), cache).link(profile)
    assert not any(k == "ll" for k, _ in query(link.url))
    assert any("set the location" in n for n in link.notes)


def test_mobile_de_caches_lookups(profile, cache):
    MobileDe(fake_client(MOBILE_ROUTES), cache).link(profile)
    offline = MobileDe(fake_client({}), cache)
    assert ("ms", "16800;34;;") in query(offline.link(profile).url)


def test_mobile_de_unknown_model(profile, cache):
    profile.model = "CX-99"
    with pytest.raises(LookupError, match="CX-99"):
        MobileDe(fake_client(MOBILE_ROUTES), cache).link(profile)


def test_autoscout24_url(profile, cache):
    profile.gearbox = ["manual", "automatic"]
    link = AutoScout24(fake_client({}), cache).link(profile)
    assert urlsplit(link.url).path == "/lst/mazda/cx-3"
    q = dict(query(link.url))
    assert q["fregfrom"] == "2015" and q["fregto"] == "2017"
    assert q["kmto"] == "160000" and "kmfrom" not in q
    assert q["pricefrom"] == "8000" and q["priceto"] == "10000"
    assert q["fuel"] == "B"
    assert q["gear"] == "M,A"
    assert q["cy"] == "D" and q["zip"] == "93339" and q["zipr"] == "200"


def test_kleinanzeigen_url(profile, cache):
    link = Kleinanzeigen(fake_client(KLEIN_ROUTES), cache).link(profile)
    assert link.url == (
        "https://www.kleinanzeigen.de/s-autos/93339/preis:8000:10000/c216l6234r200"
        "+autos.ez_i:2015%2C2017+autos.fuel_s:benzin+autos.km_i:%2C160000"
        "+autos.marke_s:mazda+autos.model_s:cx_3"
    )


def test_kleinanzeigen_multiple_fuels_unfiltered(profile, cache):
    profile.fuel = ["petrol", "hybrid"]
    link = Kleinanzeigen(fake_client(KLEIN_ROUTES), cache).link(profile)
    assert "fuel_s" not in link.url
    assert any("fuel" in n for n in link.notes)


def test_build_links_reports_site_errors_without_failing_others(profile, cache):
    links = build_links(profile, fake_client({}), cache)
    by_site = {link.site: link for link in links}
    assert by_site["mobile_de"].error and by_site["kleinanzeigen"].error
    assert by_site["autoscout24"].url


def test_build_links_rejects_unknown_site(profile, cache):
    with pytest.raises(ValueError, match="nope"):
        build_links(profile, fake_client({}), cache, only=["nope"])


def test_any_model_links(profile, cache):
    from carfinder.sites.autovit import Autovit
    from carfinder.sites.olx import Olx
    from carfinder.sites.romania_links import AutoUncleRo, Publi24

    profile.model = None
    assert ("ms", "16800;;;") in query(MobileDe(fake_client(MOBILE_ROUTES), cache).link(profile).url)
    assert urlsplit(AutoScout24(None, cache).link(profile).url).path == "/lst/mazda"
    ka = Kleinanzeigen(fake_client(KLEIN_ROUTES), cache).link(profile).url
    assert "autos.marke_s:mazda" in ka and "model_s" not in ka
    assert urlsplit(Autovit(None, cache).link(profile).url).path == "/autoturisme/mazda"
    assert urlsplit(Olx(None, cache).link(profile).url).path == "/auto-masini-moto-ambarcatiuni/autoturisme/mazda/"
    assert Publi24(None, cache).link(profile).url.startswith(
        "https://www.publi24.ro/anunturi/auto-moto/masini-second-hand/mazda/?carfueltype=benzina"
    )
    assert AutoUncleRo(None, cache).link(profile).url == "https://www.autouncle.ro/ro/masini-second-hand/Mazda"


def test_autovit_url(profile, cache):
    from carfinder.sites.autovit import Autovit

    profile.fuel = ["petrol", "hybrid"]
    profile.gearbox = ["automatic"]
    link = Autovit(None, cache).link(profile)
    assert urlsplit(link.url).path == "/autoturisme/mazda"
    assert query(link.url) == [
        ("search[filter_enum_model][0]", "cx-3"),
        ("search[filter_float_year:from]", "2015"),
        ("search[filter_float_year:to]", "2017"),
        ("search[filter_float_mileage:to]", "160000"),
        ("search[filter_float_price:from]", "8000"),
        ("search[filter_float_price:to]", "10000"),
        ("search[filter_enum_fuel_type][0]", "petrol"),
        ("search[filter_enum_fuel_type][1]", "hybrid"),
        ("search[filter_enum_fuel_type][2]", "plugin-hybrid"),
        ("search[filter_enum_gearbox]", "automatic"),
        ("search[filter_enum_damaged]", "0"),
    ]


def test_blank_model_means_all_models():
    from carfinder.models import SearchProfile

    p = SearchProfile(make="Mazda", model="  ", location={"zip": "93339"})
    assert p.model is None and p.title == "Mazda (all models)"


def test_autovit_city_and_radius(profile, cache):
    from carfinder.sites.autovit import Autovit

    from carfinder.models import RoLocation

    profile.ro_location = RoLocation(city="cluj-napoca", radius_km=60)
    site = Autovit(None, cache)
    link = site.link(profile)
    assert urlsplit(link.url).path == "/autoturisme/mazda/cluj-napoca"
    assert ("search[dist]", "75") in query(link.url)  # rounded up to the nearest radius Autovit offers
    assert link.notes == ["radius 60 km not offered, using 75 km"]


def test_autovit_models_go_in_the_query(profile, cache):
    from carfinder.sites.autovit import Autovit

    profile.make, profile.model = "Audi", "A4"
    profile.overrides = {"autovit": {"make_slug": "audi", "model_slug": "a4,a4-avant"}}
    url = Autovit(None, cache).link(profile).url
    assert urlsplit(url).path == "/autoturisme/audi"
    assert query(url)[:2] == [("search[filter_enum_model][0]", "a4"), ("search[filter_enum_model][1]", "a4-avant")]


def test_olx_url_has_every_filter(profile, cache):
    from carfinder.models import RoLocation
    from carfinder.sites.olx import Olx

    profile.fuel = ["petrol", "hybrid"]
    profile.gearbox = ["automatic"]
    profile.ro_location = RoLocation(city="cluj-napoca", radius_km=60)
    link = Olx(None, cache).link(profile)
    assert urlsplit(link.url).path == "/auto-masini-moto-ambarcatiuni/autoturisme/mazda/cluj-napoca/"
    assert query(link.url) == [
        ("search[filter_enum_model][0]", "cx-3"),
        ("search[dist]", "60"),  # OLX takes any radius
        ("search[filter_float_year:from]", "2015"),
        ("search[filter_float_year:to]", "2017"),
        ("search[filter_float_price:from]", "8000"),
        ("search[filter_float_price:to]", "10000"),
        ("search[filter_float_rulaj_pana:to]", "160000"),
        ("currency", "EUR"),
        ("search[filter_enum_petrol][0]", "petrol"),
        ("search[filter_enum_petrol][1]", "hybrid"),
        ("search[filter_enum_petrol][2]", "plugin-hybrid"),
        ("search[filter_enum_gearbox][0]", "automatic"),
    ]
    assert link.notes == []


def test_romanian_sites_use_catalog_slugs(profile, cache, tmp_path, monkeypatch):
    import json

    from carfinder import catalog
    from carfinder.sites.autovit import Autovit
    from carfinder.sites.olx import Olx

    path = tmp_path / "catalog.json"
    path.write_text(json.dumps({"makes": [{
        "name": "BMW", "mobile_de": 3500, "autovit": "bmw", "olx_ro": "bmw",
        "models": [
            {"name": "320", "mobile_de": 1, "autovit": "seria-3", "olx_ro": "3-as-sorozat"},
            {"name": "ActiveHybrid 3", "mobile_de": 2, "autovit": None, "olx_ro": None},
        ],
    }]}))
    monkeypatch.setattr(catalog, "DEFAULT_PATH", path)
    profile.make, profile.model = "BMW", "320"
    assert ("search[filter_enum_model][0]", "seria-3") in query(Autovit(None, cache).link(profile).url)
    assert ("search[filter_enum_model][0]", "3-as-sorozat") in query(Olx(None, cache).link(profile).url)

    # A model the site doesn't list is an error, not a silent search of every BMW.
    profile.model = "ActiveHybrid 3"
    links = {link.site: link for link in build_links(profile, fake_client({}), cache, only=["autovit", "olx_ro"])}
    assert "no BMW ActiveHybrid 3" in links["autovit"].error and links["olx_ro"].url is None


def test_romania_only_search_needs_no_zip(cache):
    from carfinder.models import SearchProfile

    p = SearchProfile(make="Mazda", model="CX-3", sites=["autovit", "olx_ro", "autoscout24"])
    links = {link.site: link for link in build_links(p, fake_client({}), cache)}
    assert links["autovit"].url and links["olx_ro"].url
    assert "German zip" in links["autoscout24"].error
