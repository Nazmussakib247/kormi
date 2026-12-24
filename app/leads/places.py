"""Finds real businesses on OpenStreetMap. No key is needed."""

import logging
import math
import re
import threading
import time
from datetime import timedelta

import httpx
import phonenumbers
from sqlalchemy import select

from app import config, settings
from app.db import MapFile, MapSearch, MapTown, Place, now
from app.leads import world
from app.leads.towns import OTHER_NAMES, TOWNS

log = logging.getLogger("kormi.places")

KINDS = {
    "dentist": ['amenity=dentist', 'healthcare=dentist'],
    "clinic": ['amenity=clinic', 'amenity=doctors', 'healthcare=clinic'],
    "hospital": ['amenity=hospital'],
    "pharmacy": ['amenity=pharmacy'],
    "diagnostic centre": ['healthcare=laboratory'],
    "restaurant": ['amenity=restaurant', 'amenity=fast_food'],
    "cafe": ['amenity=cafe'],
    "bakery": ['shop=bakery', 'shop=pastry', 'shop=confectionery'],
    "hotel": ['tourism=hotel', 'tourism=guest_house'],
    "school": ['amenity=school', 'amenity=kindergarten'],
    "college": ['amenity=college', 'amenity=university'],
    "coaching centre": ['amenity=prep_school', 'amenity=language_school', 'office=educational_institution'],
    "clothes shop": ['shop=clothes', 'shop=boutique', 'shop=fashion', 'shop=tailor'],
    "shoe shop": ['shop=shoes'],
    "jewellery shop": ['shop=jewelry'],
    "furniture shop": ['shop=furniture'],
    "electronics shop": ['shop=electronics', 'shop=computer', 'shop=mobile_phone'],
    "supermarket": ['shop=supermarket', 'shop=department_store'],
    "beauty salon": ['shop=beauty', 'shop=hairdresser'],
    "gym": ['leisure=fitness_centre'],
    "travel agency": ['shop=travel_agency', 'office=travel_agent'],
    "real estate": ['office=estate_agent'],
    "lawyer": ['office=lawyer'],
    "car repair": ['shop=car_repair', 'shop=motorcycle_repair'],
    "community hall": ['amenity=events_venue', 'amenity=community_centre'],
}
SIZES = ["city", "municipality", "town", "borough", "suburb", "quarter", "neighbourhood", "village", "hamlet"]
KEEP_DAYS = 14
LIMIT = 60

ask_lock = threading.Lock()


class PlacesError(Exception):
    pass


def own_server(db):
    """A map server with the owner's own key. Its address holds the key, so it never goes into a log or a message."""
    return settings.get(db, "map_server")


def ask(query, own=""):
    """Send one query at a time, and try the next server when one is busy."""
    with ask_lock:
        for server in [*filter(None, [own]), *config.MAP_SERVERS]:
            try:
                response = httpx.post(
                    server, data={"data": query}, timeout=40,
                    headers={"User-Agent": f"{config.APP_NAME}/1.0 ({config.MAP_CONTACT or 'small business tool'})"},
                )
                response.raise_for_status()
                data = response.json()
                if data.get("remark", "").startswith("runtime error"):
                    raise ValueError(data["remark"])
                return data["elements"]
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.warning("Map server %s failed: %s", httpx.URL(server).host, type(e).__name__)
                time.sleep(1)
    raise PlacesError("The public map servers are busy right now. Try again later, add a map server of your own on the Leads page, or load the map file.")


def find_city(db, text):
    """Turn "Khulna", "Paris, France" or a small town from the map file into a city, and say how far around it to look."""
    parts = [p.strip() for p in text.split(",") if p.strip()]
    country = world.country_code(parts[-1]) if len(parts) > 1 else None
    if country:
        parts.pop()
    for name in parts:
        key = name.lower()
        home = TOWNS.get(OTHER_NAMES.get(key, key))
        if home and country in (None, "BD"):
            return world.City(name, "BD", *home, 1_000_000)
        order = {size: i for i, size in enumerate(SIZES)}
        near = [] if country else db.scalars(select(MapTown).where(MapTown.name == key)).all()
        if near:
            best = min(near, key=lambda t: order.get(t.size, len(SIZES)))
            return world.City(name, "", best.lat, best.lon, {"city": 1_000_000, "municipality": 100_000, "town": 50_000, "borough": 30_000}.get(best.size, 0))
        city = world.find(name, country)
        if city:
            return city
    raise PlacesError(f"I do not know where {text!r} is. Write a city with its country, such as Leeds, United Kingdom, or the nearest bigger city.")


def radius_of(city):
    return next(metres for people, metres in ((300_000, 8000), (100_000, 6000), (40_000, 5000), (20_000, 4000), (0, 2500)) if city.people >= people)


def distance(lat1, lon1, lat2, lon2):
    """Metres between two points. Flat ground is close enough for one town."""
    x = math.radians(lon2 - lon1) * math.cos(math.radians((lat1 + lat2) / 2))
    return 6371000 * math.hypot(x, math.radians(lat2 - lat1))


def read(element, kind):
    tags = element["tags"]
    address = [tags.get("addr:housenumber"), tags.get("addr:street"), tags.get("addr:suburb"), tags.get("addr:city")]
    where = element.get("center", element)
    first = lambda *keys: next((tags[k].split(";")[0].strip() for k in keys if tags.get(k)), "")
    return {
        "id": f"{element['type']}/{element['id']}",
        "kind": kind,
        "name": (tags.get("name:en") or tags["name"])[:160],
        "phone": first("contact:mobile", "contact:phone", "phone", "mobile", "contact:whatsapp")[:60],
        "email": first("contact:email", "email")[:200],
        "website": first("website", "contact:website", "url", "contact:facebook")[:300],
        "address": (tags.get("addr:full") or ", ".join(a for a in address if a))[:300],
        "lat": where["lat"],
        "lon": where["lon"],
    }


def search(db, kind, place, send=None):
    """Return the businesses of one kind in and around a city."""
    kind, place = kind.strip().lower(), " ".join(place.split())
    if kind not in KINDS:
        raise PlacesError(f"Unknown kind {kind!r}. Use one of: {', '.join(KINDS)}")
    if not place:
        raise PlacesError("Name a city or area.")
    return search_around(db, kind, find_city(db, place), send)


def search_around(db, kind, city, send=None, reachable=False, radius=None):
    """With reachable, the map server only sends businesses that have a phone or email and show no website."""
    centre, radius = (city.lat, city.lon), radius or radius_of(city)
    if covered(db, centre):
        found = [p for p in search_file(db, kind, centre, radius) if not reachable or ((p.phone or p.email) and not p.website)]
    else:
        found = search_servers(db, kind, centre, radius, send or (lambda query: ask(query, own_server(db))), reachable)
    for p in found:
        p.country = p.country or city.country
    db.commit()
    # Shops we can reach and that show no website come first.
    return sorted(found, key=lambda p: (bool(p.website), not (p.phone or p.email), p.name))[:LIMIT]


def covered(db, centre):
    """Whether the loaded map file has this part of the world."""
    if not db.get(MapFile, 1):
        return False
    lat, lon = centre
    near = select(Place.id).where(Place.from_file, Place.lat.between(lat - 0.5, lat + 0.5), Place.lon.between(lon - 0.5, lon + 0.5)).limit(1)
    return db.scalar(near) is not None


def search_file(db, kind, centre, radius):
    lat, lon = centre
    edge = radius / 111000
    side = edge / math.cos(math.radians(lat))
    near = select(Place).where(Place.kind == kind, Place.lat.between(lat - edge, lat + edge), Place.lon.between(lon - side, lon + side))
    return [p for p in db.scalars(near) if distance(lat, lon, p.lat, p.lon) <= radius]


CONTACT = '[~"^(contact:)?(phone|mobile|whatsapp|email)$"~"."][!"website"][!"contact:website"][!"url"]'


def search_servers(db, kind, centre, radius, send, reachable=False):
    """Ask the public map servers. Answers are kept for two weeks."""
    lat, lon = centre
    key = f"{kind}|{lat},{lon}|{radius}" + ("|reachable" if reachable else "")
    kept = db.scalar(select(MapSearch).where(MapSearch.key == key))
    if kept and now() - kept.created_at < timedelta(days=KEEP_DAYS):
        ids = kept.place_ids
    else:
        only = CONTACT if reachable else ""
        lines = "".join('nwr["{}"="{}"][name]{}(around:{},{},{});'.format(*tag.split("="), only, radius, lat, lon) for tag in KINDS[kind])
        ids = []
        for element in send(f"[out:json][timeout:25];({lines});out center tags {LIMIT};"):
            values = read(element, kind)
            if values["id"] not in ids:
                db.merge(Place(**values, found_at=now()))
                ids.append(values["id"])
        if kept:
            kept.place_ids, kept.created_at = ids, now()
        else:
            db.add(MapSearch(key=key, place_ids=ids))
        db.commit()
    return db.scalars(select(Place).where(Place.id.in_(ids))).all() if ids else []


def read_number(phone, country=""):
    text = "".join(str(int(c)) if c.isdecimal() else c for c in phone)
    digits = re.sub(r"\D", "", text)
    # Many people leave out the plus: 8801700000000.
    for attempt in (text, f"+{digits}"):
        try:
            number = phonenumbers.parse(attempt, country or config.HOME_COUNTRY)
        except phonenumbers.NumberParseException:
            continue
        if phonenumbers.is_valid_number(number):
            return number
    return None


def same_phone(phone, country=""):
    """One way to write a number, so the same shop is not added twice."""
    number = read_number(phone, country) if phone else None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164) if number else re.sub(r"\D", "", phone)


def whatsapp_number(phone, country=""):
    """The form WhatsApp links need, for a mobile number of any country. Landlines give an empty string."""
    number = read_number(phone, country) if phone else None
    kinds = (phonenumbers.PhoneNumberType.MOBILE, phonenumbers.PhoneNumberType.FIXED_LINE_OR_MOBILE)
    return f"{number.country_code}{phonenumbers.national_significant_number(number)}" if number and phonenumbers.number_type(number) in kinds else ""
