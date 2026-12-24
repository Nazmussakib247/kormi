"""Where the cities of the world are. The list comes from GeoNames (CC BY 4.0) and has every city above 15,000 people."""

import gzip
import math
import unicodedata
from collections import namedtuple
from functools import lru_cache
from itertools import zip_longest
from pathlib import Path

DATA = Path(__file__).parent / "data"
SHORT = {"usa": "US", "america": "US", "uk": "GB", "england": "GB", "uae": "AE", "ksa": "SA", "korea": "KR", "বাংলাদেশ": "BD", "ভারত": "IN"}
City = namedtuple("City", "name country lat lon people")


def plain(text):
    """Without accents and capitals, so Sao Paulo finds São Paulo. Bangla signs stay."""
    text = unicodedata.normalize("NFC", text).strip().casefold()
    if not any("\u0300" <= c <= "\u036f" for c in unicodedata.normalize("NFD", text)):
        return text
    return unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", text) if not "\u0300" <= c <= "\u036f"))


@lru_cache
def countries():
    lines = (DATA / "countries.tsv").read_text(encoding="utf-8").split("\n")
    return dict(line.split("\t") for line in lines if line)


@lru_cache
def load():
    """All cities, biggest first, and the cities of every name."""
    cities, names = [], {}
    with gzip.open(DATA / "cities.tsv.gz", "rt", encoding="utf-8") as f:
        for line in f:
            name, country, lat, lon, people, others = line.rstrip("\n").split("\t")
            city = City(name, country, float(lat), float(lon), int(people))
            cities.append(city)
            for key in {plain(n) for n in [name, *others.split("|")] if n}:
                names.setdefault(key, []).append(city)
    return cities, names


def country_code(text):
    key = plain(text)
    if key.upper() in countries():
        return key.upper()
    return SHORT.get(key) or next((code for code, name in countries().items() if plain(name) == key), None)


def find(name, country=None):
    """The biggest city with this name. A city whose own name it is comes before one that is only also called so."""
    found = [c for c in load()[1].get(plain(name), []) if country in (None, c.country)]
    return max(found, key=lambda c: (plain(c.name) == plain(name), c.people), default=None)


def nearest(lat, lon):
    """The city closest to a point."""
    side = math.cos(math.radians(lat))
    return min(load()[0], key=lambda c: (c.lat - lat) ** 2 + (((c.lon - lon + 180) % 360 - 180) * side) ** 2)


@lru_cache(maxsize=8)
def tour(chosen=()):
    """The cities to visit, biggest first, taking turns between the countries so no country fills the list."""
    groups = {}
    for city in load()[0]:
        if not chosen or city.country in chosen:
            groups.setdefault(city.country, []).append(city)
    order = sorted(groups.values(), key=lambda g: -sum(c.people for c in g))
    return [city for turn in zip_longest(*order) for city in turn if city]
