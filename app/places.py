"""Finds real businesses on OpenStreetMap. No key is needed."""

import logging
import math
import re
import threading
import time
from datetime import timedelta

import httpx
from sqlalchemy import select

from app import config
from app.db import MapFile, MapSearch, MapTown, Place, now
from app.towns import OTHER_NAMES, TOWNS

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
RADIUS = {"city": 8000, "municipality": 6000, "town": 5000, "borough": 4000}
KEEP_DAYS = 14
LIMIT = 60

ask_lock = threading.Lock()


class PlacesError(Exception):
    pass


def ask(query):
    """Send one query at a time, and try the next server when one is busy."""
    with ask_lock:
        for server in config.MAP_SERVERS:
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
                log.warning("Map server %s failed: %s", server, e)
                time.sleep(1)
    raise PlacesError("The public map servers are busy right now. Try again later, or load the map file so you do not need them.")


def find_centre(db, name):
    """Where a town is, and how far around it to look."""
    key = name.lower()
    town = TOWNS.get(OTHER_NAMES.get(key, key))
    if town:
        return town, RADIUS["city"]
    order = {size: i for i, size in enumerate(SIZES)}
    found = db.scalars(select(MapTown).where(MapTown.name == key)).all()
    if found:
        best = min(found, key=lambda t: order.get(t.size, len(SIZES)))
        return (best.lat, best.lon), RADIUS.get(best.size, 2500)
    if db.get(MapFile, 1):
        raise PlacesError(f"The map has no place called {name!r}. Try the name of the nearest town.")
    raise PlacesError(f"I do not know where {name!r} is. Use a district name such as Khulna, or load the map file to search smaller places.")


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


def search(db, kind, place, send=ask):
    """Return the businesses of one kind in and around a town."""
    kind, place = kind.strip().lower(), " ".join(place.split())
    if kind not in KINDS:
        raise PlacesError(f"Unknown kind {kind!r}. Use one of: {', '.join(KINDS)}")
    if not place:
        raise PlacesError("Name a town or area.")
    centre, radius = find_centre(db, place)
    if db.get(MapFile, 1):
        places = search_file(db, kind, centre, radius)
    else:
        places = search_servers(db, kind, centre, radius, send)
    # Shops we can reach and that show no website come first.
    return sorted(places, key=lambda p: (bool(p.website), not (p.phone or p.email), p.name))[:LIMIT]


def search_file(db, kind, centre, radius):
    lat, lon = centre
    edge = radius / 111000
    side = edge / math.cos(math.radians(lat))
    near = select(Place).where(Place.kind == kind, Place.lat.between(lat - edge, lat + edge), Place.lon.between(lon - side, lon + side))
    return [p for p in db.scalars(near) if distance(lat, lon, p.lat, p.lon) <= radius]


def search_servers(db, kind, centre, radius, send):
    """Ask the public map servers. Answers are kept for two weeks."""
    lat, lon = centre
    key = f"{kind}|{lat},{lon}|{radius}"
    kept = db.scalar(select(MapSearch).where(MapSearch.key == key))
    if kept and now() - kept.created_at < timedelta(days=KEEP_DAYS):
        ids = kept.place_ids
    else:
        lines = "".join('nwr["{}"="{}"][name](around:{},{},{});'.format(*tag.split("="), radius, lat, lon) for tag in KINDS[kind])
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


def whatsapp_number(phone):
    """Turn a Bangladeshi mobile number into the form WhatsApp links need. Landlines give an empty string."""
    digits = re.sub(r"\D", "", "".join(str(int(c)) if c.isdecimal() else c for c in phone))
    digits = re.sub(r"^(00)?(880)?0?", "", digits)
    return f"880{digits}" if re.fullmatch(r"1[3-9]\d{8}", digits) else ""
