import json

import pytest

from carfinder.catalog import add_ro_slugs, match_model, ro_slugs

AUTOVIT_BMW = {"Seria 3": "seria-3", "M3": "bmw-m3", "X5": "x5", "X5 M": "bmw-x5m"}
MERCEDES = {"A 180": "a-180", "A 200": "a-200", "B 180": "b-180", "C": "c", "E Class": "e-class", "CLA 200": "cla-200"}
AUDI = {"A4 Limuzina": "a4", "A4 Avant": "a4-avant", "A4 Allroad": "a4-allroad", "A40": "a40"}
VW = {"Golf": "golf", "Golf Plus": "golf-plus", "Passat": "passat", "Multivan": "multivan"}


@pytest.mark.parametrize(
    ("name", "models", "slug"),
    [
        ("CX-3", {"CX-3": "cx-3", "CX-30": "cx-30"}, "cx-3"),
        ("3er Reihe", AUTOVIT_BMW, "seria-3"),
        ("320", AUTOVIT_BMW, "seria-3"),
        ("318 Gran Turismo", AUTOVIT_BMW, "seria-3"),
        ("M3", AUTOVIT_BMW, "bmw-m3"),
        ("X5 M", AUTOVIT_BMW, "bmw-x5m"),
        ("C-Klasse", MERCEDES, "c"),
        ("C 220", MERCEDES, "c"),
        ("E 220", MERCEDES, "e-class"),
        ("CLA 200", MERCEDES, "cla-200"),
        ("A-Klasse", MERCEDES, "a-180,a-200"),  # no plain "A": every A model
        ("A4", AUDI, "a4,a4-avant,a4-allroad"),  # every A4 body, not the A40
        ("Golf Plus", VW, "golf-plus"),
        ("Passat Variant", VW, "passat"),
        ("T5 Multivan", VW, "multivan"),
        ("TT (alle)", {"TT": "tt"}, "tt"),
        ("ActiveHybrid 3", AUTOVIT_BMW, None),
    ],
)
def test_match_model(name, models, slug):
    assert match_model(name, models) == slug


def test_add_ro_slugs_and_lookup(tmp_path):
    catalog = {"makes": [
        {"name": "BMW", "models": [{"name": "320"}, {"name": "ActiveHybrid 3"}]},
        {"name": "Trabant", "models": [{"name": "601"}]},
    ]}
    add_ro_slugs(catalog, {"autovit": {"BMW": ("bmw", AUTOVIT_BMW)}})
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog))

    assert ro_slugs("BMW", "320", "autovit", path) == {"make_slug": "bmw", "model_slug": "seria-3"}
    assert ro_slugs("BMW", None, "autovit", path) == {"make_slug": "bmw", "model_slug": ""}
    with pytest.raises(LookupError, match="no BMW ActiveHybrid 3"):
        ro_slugs("BMW", "ActiveHybrid 3", "autovit", path)
    with pytest.raises(LookupError, match="Trabant isn't listed"):
        ro_slugs("Trabant", "601", "autovit", path)
    assert ro_slugs("BMW", "320", "olx_ro", path) is None  # no OLX slugs yet: caller guesses
