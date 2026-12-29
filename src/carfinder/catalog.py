"""Build the make/model catalog the web UI uses for its dropdowns.

mobile.de's lookup service is the most complete list and also gives the numeric IDs its
search URLs need. Browsers can't call it directly (no CORS), so we bake it into a JSON file.

The Romanian sites name models their own way: BMW "320" is "Seria 3" on Autovit, and its
slug on OLX is "3-as-sorozat". Each make and model in the catalog also carries the slugs
Autovit and OLX use (null when the site doesn't list it), so a search never falls back to a
guessed slug, which those sites silently ignore and answer with every car of the make.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date
from functools import lru_cache
from pathlib import Path

import httpx

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "site" / "data" / "catalog.json"
RO_SITES = {"autovit": "Autovit", "olx_ro": "OLX.ro"}


def build_catalog(client: httpx.Client, delay_s: float = 1.0) -> dict:
    from carfinder.sites.mobile_de import LOOKUP_API

    makes = client.get(f"{LOOKUP_API}/makes/Car").raise_for_status().json()["makes"]
    catalog = []
    for make in sorted(makes, key=lambda m: m["n"].lower()):
        time.sleep(delay_s)
        models = client.get(f"{LOOKUP_API}/models/{make['i']}").raise_for_status().json()["models"]
        models = [m for m in models if m["n"].lower() not in ("andere", "others")]
        if not models:
            continue
        catalog.append(
            {
                "name": make["n"],
                "mobile_de": make["i"],
                "models": [{"name": m["n"], "mobile_de": m["i"]} for m in models],
            }
        )
    return {"generated": date.today().isoformat(), "makes": catalog}


# ---------- Romanian slugs

# make label -> (make slug, {model label: model slug}); models None when they couldn't be read.
Taxonomy = dict[str, tuple[str, dict[str, str] | None]]


def _get(client: httpx.Client, url: str, tries: int = 3) -> str:
    for attempt in range(tries):
        try:
            return client.get(url).raise_for_status().text
        except (httpx.TimeoutException, httpx.HTTPStatusError):
            if attempt == tries - 1:
                raise
            time.sleep(5 * (attempt + 1))
    raise AssertionError("unreachable")


def autovit_taxonomy(client: httpx.Client) -> Taxonomy:
    """Every make and model Autovit knows: one result page carries the whole filter tree."""
    from carfinder.sites.autovit import SEARCH_URL, urql_data

    html = _get(client, SEARCH_URL)
    states = next(d["filters"]["states"] for d in urql_data(html) if "filters" in d)
    values = lambda state: [v for group in state.get("values") or [] for v in group["values"]]  # noqa: E731
    makes = {v["id"]: v["name"] for s in states if s["filterId"] == "filter_enum_make" for v in values(s)}
    models: dict[str, dict[str, str]] = {}
    for state in states:
        if state["filterId"] != "filter_enum_model":
            continue
        for condition in state.get("conditions") or []:
            if condition["filterId"] == "filter_enum_make":
                models[condition["value"]] = {v["name"].strip(): v["id"] for v in values(state)}
    return {label: (slug, models.get(slug, {})) for slug, label in makes.items()}


def olx_taxonomy(client: httpx.Client, delay_s: float = 1.0, only: set[str] | None = None) -> Taxonomy:
    """OLX.ro makes are sub-categories; each make's page lists its models. `only`: make labels to read."""
    from carfinder.sites.olx import SEARCH_URL, prerendered_state

    state = prerendered_state(_get(client, f"{SEARCH_URL}/"))
    categories = state["categories"]["list"]
    cars = next(c for c in categories.values() if c.get("path") == SEARCH_URL.split("olx.ro/")[1])
    taxonomy: Taxonomy = {}
    for child in cars["children"]:
        make = categories.get(str(child))
        if not make or make["normalizedName"] == "diverse" or (only is not None and compact(make["name"]) not in only):
            continue
        time.sleep(delay_s)
        try:
            page = prerendered_state(_get(client, f"{SEARCH_URL}/{make['normalizedName']}/"))
        except (httpx.HTTPError, LookupError):
            taxonomy[make["name"]] = (make["normalizedName"], None)  # models left unmapped: guessed later
            continue
        filters = page["listing"]["listing"]["metaData"]["filters"]
        options = next((f["values"] for f in filters if f["name"] == "filter_enum_model"), [])
        taxonomy[make["name"]] = (make["normalizedName"], {o["label"].strip(): o["value"] for o in options})
    return taxonomy


def words(text: str) -> list[str]:
    from carfinder.sites.base import slugify

    return slugify(text, " ").split()


def match_model(name: str, models: dict[str, str]) -> str | None:
    """The Romanian slug(s) for a mobile.de model name, comma-separated; None if the site lacks it.

    Exact name first ("CX-3", "A 180"), then German series names ("3er Reihe" and "320" are
    "Seria 3"; "C-Klasse" and "C 220" are "C" or "C Class"), then every site model that
    starts with the name (Audi "A4" is "A4 Limuzina", "A4 Avant", ...; Mercedes "A-Klasse"
    is "A 140" ... "A 250"), then the longest site model whose words appear in the name
    ("Passat Variant" -> "Passat", "T5 Multivan" -> "Multivan").
    """
    by_key = {compact(label): slug for label, slug in models.items()}
    clean = re.sub(r"\s*\(alle\)|\s+andere$", "", name, flags=re.IGNORECASE)
    candidates = [clean]
    stem = words(clean)
    if m := re.fullmatch(r"(\d)(?:er\b|\d\d\b).*", clean):
        candidates.append(f"Seria {m[1]}")
    if m := re.fullmatch(r"([A-Z]{1,3})(-Klasse| \d+.*)", clean):
        candidates += [m[1], f"{m[1]} Class", f"Clasa {m[1]}"]
        if m[2] == "-Klasse":
            stem = [m[1].lower()]
    for candidate in candidates:
        if compact(candidate) in by_key:
            return by_key[compact(candidate)]

    family = [slug for label, slug in models.items() if words(label)[: len(stem)] == stem]
    if stem and family:
        return ",".join(dict.fromkeys(family))

    best: tuple[int, int, str] | None = None
    for label, slug in models.items():
        label_words = words(label)
        n = len(label_words)
        if n and any(stem[i : i + n] == label_words for i in range(len(stem) - n + 1)):
            rank = (n, len(compact(label)), slug)
            best = max(best, rank) if best else rank
    return best[2] if best else None


def add_ro_slugs(catalog: dict, taxonomies: dict[str, Taxonomy]) -> dict:
    """Write each site's make and model slugs into the catalog (None where the site lacks them)."""
    for site, taxonomy in taxonomies.items():
        by_make = {compact(label): entry for label, entry in taxonomy.items()}
        for make in catalog["makes"]:
            entry = by_make.get(compact(make["name"]))
            make[site] = entry[0] if entry else None
            for model in make["models"]:
                if entry and entry[1] is None:
                    model.pop(site, None)  # this make's models couldn't be read
                else:
                    model[site] = match_model(model["name"], entry[1]) if entry else None
    return catalog


@lru_cache(maxsize=4)
def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"makes": []}


def find_make(make: str, path: Path | None = None) -> dict | None:
    wanted = compact(make)
    return next((m for m in _load(path or DEFAULT_PATH)["makes"] if compact(m["name"]) == wanted), None)


def model_names(make: str, path: Path | None = None) -> list[str]:
    """Model names for a make from the baked catalog (empty if the file isn't there)."""
    entry = find_make(make, path)
    return [m["name"] for m in entry["models"]] if entry else []


def ro_slugs(make: str, model: str | None, site: str, path: Path | None = None) -> dict[str, str] | None:
    """Autovit/OLX slugs for a search from the catalog.

    None when the catalog has no slugs for this site (an older catalog): the caller guesses.
    Raises LookupError when the site doesn't list the make or model, rather than searching
    with a slug the site would ignore.
    """
    entry = find_make(make, path)
    if entry is None or site not in entry:
        return None
    name = RO_SITES[site]
    if entry[site] is None:
        raise LookupError(f"{make} isn't listed on {name}")
    if not model:
        return {"make_slug": entry[site], "model_slug": ""}
    found = next((m for m in entry["models"] if m["name"] == model), None)
    if found is None or site not in found:
        return None
    if found[site] is None:
        raise LookupError(f"{name} has no {make} {model} filter; search it on the site")
    return {"make_slug": entry[site], "model_slug": found[site]}


# "320", "318 Gran Turismo", "C 220", "E 63 AMG": optional class letters, then the number.
MODEL_NUMBER = re.compile(r"(?:([A-Z]{1,3}) )?(\d{2,3})\b")
# What makes a number in a title something other than a model: "190 CP", "220.000 km", "200k".
NOT_A_MODEL = r"(?![.,\s]?000)(?!\s?(?:cp|hp|ps|kw|cai|nm|km|k|mii|eur|euro|lei|ron)\b)(?!\s?€)"


def names_other_model(title: str, make: str, model: str | None, site: str, path: Path | None = None) -> bool:
    """True when a title names a sibling the site can't tell apart from `model`.

    Autovit and OLX only filter BMW and most Mercedes by series, so a search for "320" also
    brings "318d" ads. A title that names no number ("BMW Seria 3 facelift") gets the benefit
    of the doubt, as does one that names the wanted model among others.
    """
    entry = find_make(make, path)
    wanted = MODEL_NUMBER.match(model or "")
    found = next((m for m in entry["models"] if m["name"] == model), None) if entry else None
    if not wanted or not found or not found.get(site):
        return False
    letters, number = wanted.groups()
    siblings = {
        m[2] for x in entry["models"] if x.get(site) == found[site] and (m := MODEL_NUMBER.match(x["name"]))
    }
    # Glued letters must be the class ("C220"), so chassis codes ("W220") don't count.
    prefix = rf"(?:{letters}[\s-]?)?" if letters else ""
    named = set(re.findall(rf"(?<![a-z0-9])(?<!\d[.,]){prefix}(\d{{3}})(?!\d){NOT_A_MODEL}", title, re.IGNORECASE))
    if letters:  # two digits only next to the class or AMG: "E 63", "63 AMG", not "Euro 55"
        named |= set(re.findall(rf"\b{letters}[\s-]?(\d\d)(?![\d.,])", title, re.IGNORECASE))
        named |= set(re.findall(r"\b(\d\d)\s?AMG\b", title, re.IGNORECASE))
    named &= siblings
    return bool(named) and number not in named


def compact(text: str) -> str:
    """Lowercase letters and digits only: "CX-3" and "cx3" both become "cx3"."""
    return "".join(words(text))


# Short names sellers use for a make in ad titles.
MAKE_ALIASES = {"volkswagen": ["vw"], "mercedes benz": ["mercedes", "mb"], "alfa romeo": ["alfa"]}


def guess_model(title: str, make: str, models: list[str]) -> str | None:
    """Model named right after the make in an ad title, e.g. "Mazda CX3 2.0" -> "CX-3"."""
    title_words = words(title)
    make_key = " ".join(words(make))
    tokens = None
    for variant in [make_key, *MAKE_ALIASES.get(make_key, [])]:
        n = len(variant.split())
        for i in range(len(title_words) - n + 1):
            if title_words[i : i + n] == variant.split():
                tokens = title_words[i + n : i + n + 3]
                break
        if tokens is not None:
            break
    if not tokens:
        return None
    # Longest first, so "CX-30" wins over "CX-3" and "323" over "3".
    for model in sorted(models, key=lambda m: len(compact(m)), reverse=True):
        key = compact(model)
        for k in range(1, len(tokens) + 1):
            joined = "".join(tokens[:k])
            # "cx3exclusive" is CX-3, but "30" is not "3": a digit can't run on.
            if joined == key or (joined.startswith(key) and not joined[len(key)].isdigit()):
                return model
    return None
