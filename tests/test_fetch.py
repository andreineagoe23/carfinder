from pathlib import Path

import httpx

from carfinder.models import Fuel, Gearbox
from carfinder.sites.autoscout24 import AutoScout24
from carfinder.sites.kleinanzeigen import Kleinanzeigen

FIXTURES = Path(__file__).parent / "fixtures"


def test_autoscout24_parse_page(profile, cache):
    html = (FIXTURES / "autoscout24_page.html").read_text()
    listings, has_more = AutoScout24(None, cache).parse_page(html, profile)
    assert has_more
    assert len(listings) == 3
    car = listings[0]
    assert car.source == "autoscout24"
    assert car.url.startswith("https://www.autoscout24.de/angebote/")
    assert car.price_eur == 13690
    assert car.mileage_km == 76540
    assert (car.year, car.first_registration) == (2016, "04/2016")
    assert car.fuel == Fuel.PETROL and car.gearbox == Gearbox.MANUAL
    assert car.power_hp == 120
    assert car.seller_type == "dealer"
    assert car.distance_km == 86
    assert car.images[0].endswith("/480x360.webp")


def test_kleinanzeigen_parse_page_only_reads_result_table(profile, cache):
    html = (FIXTURES / "kleinanzeigen_page.html").read_text()
    listings, has_more = Kleinanzeigen(None, cache).parse_page(html, profile)
    assert has_more
    assert [x.source_id for x in listings] == ["3546601879", "3538845277", "3556065049"]
    car = listings[0]
    assert (car.price_eur, car.old_price_eur, car.negotiable) == (4499, 4999, True)
    assert (car.mileage_km, car.year, car.first_registration) == (179000, 2014, "10/2014")
    assert (car.zip, car.city, car.distance_km) == ("86399", "Bobingen", 101)
    assert car.fuel == Fuel.PETROL  # single-fuel search implies the fuel
    assert "rule=$_59." in car.images[0]


def test_kleinanzeigen_page_url():
    site = Kleinanzeigen(None, None)
    url = "https://www.kleinanzeigen.de/s-autos/93339/preis:8000:10000/c216l6234r200+autos.marke_s:mazda"
    assert site.page_url(url, 1) == url
    assert site.page_url(url, 3) == (
        "https://www.kleinanzeigen.de/s-autos/93339/preis:8000:10000/seite:3/c216l6234r200+autos.marke_s:mazda"
    )


def test_fetch_follows_pages_and_drops_mismatches(profile, cache, monkeypatch):
    monkeypatch.setattr("carfinder.sites.base.PAGE_DELAY_S", 0)
    html = (FIXTURES / "autoscout24_page.html").read_text()
    pages = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params.get("page"))
        return httpx.Response(200, text=html.replace('"page": "1"', f'"page": "{len(pages)}"'))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    listings = AutoScout24(client, cache).fetch(profile, max_pages=5)
    assert pages == ["1", "2"]  # fixture says 2 pages in total
    # The fixture's cars cost more than the profile's €10,000 cap, so all are filtered out.
    assert listings == []


def test_autovit_parse_page_converts_lei(profile, cache):
    from carfinder.sites.autovit import Autovit
    from tests.conftest import fake_client

    client = fake_client({"/v1/latest": {"rates": {"EUR": 0.2}}})
    html = (FIXTURES / "autovit_page.html").read_text()
    listings, has_more = Autovit(client, cache).parse_page(html, profile)
    assert has_more  # 32 per page, 40 in total
    first, _, lei = listings
    assert (first.country, first.model, first.price_eur, first.year, first.mileage_km) == ("RO", "CX-3", 11990, 2017, 85386)
    assert first.fuel == Fuel.PETROL and first.power_hp == 120 and first.seller_type == "dealer"
    assert first.city == "Bucuresti" and first.url.startswith("https://www.autovit.ro/")
    assert (lei.price_eur, lei.listed_price, lei.listed_currency) == (12000, 60000, "RON")
    assert lei.seller_type == "private"
    # Dealer name, Autovit's price verdict and price drop, gallery and short description.
    assert first.seller_name == "Test Dealer 0" and first.price_label == "below-market"
    assert first.old_price_eur == 12490 and len(first.images) == 2
    assert first.summary == "Garantie 12 luni / primul proprietar"


def test_autovit_keeps_olx_crossposts_only_without_olx(profile, cache):
    from carfinder.sites.autovit import Autovit
    from tests.conftest import fake_client

    site = Autovit(fake_client({"/v1/latest": {"rates": {"EUR": 0.2}}}), cache)
    html = (FIXTURES / "autovit_page.html").read_text()
    assert len(site.parse_page(html, profile)[0]) == 3  # OLX searched too: its own copy is richer
    profile.sites = ["autovit"]
    listings = site.parse_page(html, profile)[0]
    assert len(listings) == 4 and listings[-1].seller_name == "via OLX.ro" and listings[-1].seller_type is None


def test_olx_parse_page(profile, cache):
    from carfinder.sites.olx import Olx
    from tests.conftest import fake_client

    site = Olx(fake_client({"/v1/latest": {"rates": {"EUR": 0.2}}}), cache)
    html = (FIXTURES / "olx_page.html").read_text()
    listings, has_more = site.parse_page(html, profile)
    assert has_more  # page 1 of 2
    # The Autovit mirror and the swap-only ad (no price) are dropped.
    assert [x.source_id for x in listings] == ["1001", "1002"]
    private, dealer = listings
    assert (private.price_eur, private.listed_price, private.listed_currency, private.negotiable) == (9000, 45000, "RON", True)
    assert (private.year, private.mileage_km, private.fuel, private.gearbox, private.power_hp) == (2016, 120000, Fuel.PETROL, Gearbox.MANUAL, 120)
    assert (private.model, private.city, private.vin, private.registered) == ("CX-3", "Cluj-Napoca, Cluj", "JMZTESTVIN0000001", False)
    assert private.seller_type == "private" and private.seller_name is None  # no private names in results
    assert private.images[0].endswith(";s=640x480")
    assert "0722" not in private.summary and private.summary.endswith("…") and len(private.summary) <= 161
    assert (dealer.seller_type, dealer.seller_name, dealer.registered) == ("dealer", "Test Auto SRL", True)

    profile.sites = ["olx_ro"]
    assert len(site.parse_page(html, profile)[0]) == 3  # without Autovit, its mirror is kept


def test_olx_page_url():
    from carfinder.sites.olx import Olx

    site = Olx(None, None)
    assert site.page_url("https://x.test/a/?b=1", 1) == "https://x.test/a/?b=1"
    assert site.page_url("https://x.test/a/?b=1", 3) == "https://x.test/a/?b=1&page=3"


def test_autovit_fetch_url_has_no_price_filter(profile, cache):
    from carfinder.sites.autovit import Autovit

    site = Autovit(None, cache)
    ids = site.resolve(profile, {})
    assert "_price" not in site.fetch_url(profile, ids)  # robots.txt disallows *_price*
    assert "filter_float_price" in site.build_url(profile, ids)[0]


def test_fetch_retries_a_timed_out_page_once(profile, cache, monkeypatch):
    from carfinder.sites.olx import Olx

    monkeypatch.setattr("carfinder.sites.base.PAGE_DELAY_S", 0)
    html = (FIXTURES / "olx_page.html").read_text().replace('\\"totalPages\\": 2', '\\"totalPages\\": 1')
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/latest":
            return httpx.Response(200, json={"rates": {"EUR": 0.2}})
        calls.append(request.url)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, text=html)

    profile.price_eur.max = 20000
    listings = Olx(httpx.Client(transport=httpx.MockTransport(handler)), cache).fetch(profile, max_pages=3)
    assert len(calls) == 2 and [x.source_id for x in listings] == ["1001"]  # 1002 is diesel
