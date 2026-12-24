"""Reads a map file once, so searches work without the public map servers.

    pip install -r requirements-map.txt
    python -m app.leads.map_data bangladesh-latest.osm.pbf

The file for Bangladesh is on https://download.geofabrik.de/asia/bangladesh.html
"""

import sys

import osmium
from sqlalchemy import delete, insert

from app.db import MapFile, MapSearch, MapTown, Place, make_session_factory, now
from app.leads.places import KINDS, SIZES, read

TAG_KINDS = {tuple(tag.split("=")): kind for kind, tags in reversed(KINDS.items()) for tag in tags}
KEYS = sorted({key for key, _ in TAG_KINDS})


def kind_of(tags):
    return next((TAG_KINDS[(k, tags[k])] for k in KEYS if (k, tags.get(k)) in TAG_KINDS), None)


def load(path):
    shops, towns, corners = [], [], {}
    for item in osmium.FileProcessor(path).with_filter(osmium.filter.KeyFilter("place", *KEYS)):
        if item.is_relation():
            continue
        tags = dict(item.tags)
        kind = kind_of(tags)
        if kind and "name" in tags:
            element = {"type": "node" if item.is_node() else "way", "id": item.id, "tags": tags}
            if item.is_node():
                element.update(lat=item.location.lat, lon=item.location.lon)
            elif len(item.nodes):
                corners[item.id] = item.nodes[0].ref
            else:
                continue
            shops.append((element, kind))
        if item.is_node() and tags.get("place") in SIZES:
            names = {tags[k].strip().lower() for k in ("name", "name:en", "name:bn") if tags.get(k)}
            towns += [{"name": n[:120], "size": tags["place"], "lat": item.location.lat, "lon": item.location.lon} for n in names]

    # A building is drawn as an outline. Its first corner is close enough for a search.
    where = {}
    wanted = set(corners.values())
    if wanted:
        for node in osmium.FileProcessor(path, osmium.osm.NODE).with_filter(osmium.filter.IdFilter(wanted)):
            where[node.id] = (node.location.lat, node.location.lon)
    places = []
    for element, kind in shops:
        if element["type"] == "way":
            spot = where.get(corners[element["id"]])
            if spot is None:
                continue
            element.update(lat=spot[0], lon=spot[1])
        places.append({**read(element, kind), "found_at": now(), "from_file": True})
    return places, towns


def save(sessions, path, places, towns):
    with sessions() as db:
        for table in (Place, MapTown, MapSearch, MapFile):
            db.execute(delete(table))
        for table, rows in ((Place, places), (MapTown, towns)):
            for start in range(0, len(rows), 1000):
                db.execute(insert(table), rows[start:start + 1000])
        db.add(MapFile(id=1, name=path[-200:], places=len(places)))
        db.commit()


def main(arguments):
    if len(arguments) != 1:
        print(__doc__)
        return 1
    path = arguments[0]
    print("Reading the map. This can take several minutes.")
    try:
        places, towns = load(path)
    except RuntimeError as e:
        print(f"Could not read {path}: {e}")
        return 1
    if not places:
        print("No businesses found in this file. Nothing was changed.")
        return 1
    save(make_session_factory(), path, places, towns)
    reachable = sum(bool(p["phone"]) for p in places)
    without = sum(not p["website"] for p in places)
    print(f"Saved {len(places)} businesses. {reachable} have a phone number and {without} show no website.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
